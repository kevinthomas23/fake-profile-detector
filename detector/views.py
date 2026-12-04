import csv
import io
import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.contrib import messages
from django.core.cache import cache
from django.core.paginator import Paginator
from django.utils.http import urlencode
from django.db.models import Avg, Count, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from .ai import GeminiError, ask_gemini
from .forms import AnalysisForm
from .models import Analysis
from .photo_check import total_points, verify_upload
from .scoring import FAKE_THRESHOLD, score_profile, verdict_for
from .validators import make_stored_copy


def index(request):
    return render(request, 'detector/index.html')


def _clean_photo_error(exc):
    return exc.messages[0] if getattr(exc, 'messages', None) else 'Invalid image.'


@require_POST
def analyze(request):
    """Score a profile. With preview=true nothing is saved (used for live scoring).

    Accepts JSON, or multipart form data with an optional `photo` file that is verified too.
    """
    photo = None
    try:
        if (request.content_type or '').startswith('multipart/'):
            data, photo = request.POST, request.FILES.get('photo')
            preview = str(data.get('preview', '')).lower() in ('1', 'true')
        else:
            data = json.loads(request.body)
            preview = bool(data.get('preview', False))
        username = str(data['username']).strip()
        bio = str(data.get('bio', ''))
        followers = int(data['followers'])
        following = int(data['following'])
        posts = int(data['posts'])
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse({'error': 'Invalid input'}, status=400)

    if min(followers, following, posts) < 0 or len(username) < 3:
        return JsonResponse({'error': 'Invalid values'}, status=400)

    score, reasons, factors = score_profile(username, bio, followers, following, posts)

    result = findings = None
    if photo:
        try:
            result = verify_upload(photo, username, request.user)
        except ValidationError as e:
            return JsonResponse({'error': _clean_photo_error(e), 'field': 'photo'}, status=400)
        findings = result['findings']
        for f in findings:
            if f['points']:
                factors.append({'label': 'Photo: ' + f['label'], 'points': f['points']})
            if f['points'] > 0:
                reasons.append('Photo: ' + f['label'])
        score = max(0, min(100, score + total_points(findings)))

    saved, url = False, None
    if not preview and request.user.is_authenticated:
        obj = Analysis(user=request.user, username=username, bio=bio,
                       followers=followers, following=following, posts=posts)
        if result:
            obj.photo = make_stored_copy(result['rgb'])
            obj.photo_hash = result['hash']
            obj.set_photo_findings(findings)
        obj.save()                       # save() computes the same score (base rules + photo points)
        saved, url = True, reverse('analysis_detail', args=[obj.pk])

    out = {'score': score, 'reasons': reasons, 'factors': factors, 'saved': saved, 'url': url}
    if result:
        out['photo'] = {'points': total_points(findings), 'findings': findings}
    return JsonResponse(out)


@require_POST
def verify_photo(request):
    """Check one photo (nothing is stored). Used by the home page as soon as a photo is chosen."""
    who = request.user.pk if request.user.is_authenticated else request.META.get('REMOTE_ADDR', 'anon')
    key = f'photo-checks:{who}'
    cache.add(key, 0, 3600)
    if cache.incr(key) > settings.PHOTO_CHECKS_PER_HOUR:
        return JsonResponse({'error': 'Hourly photo check limit reached. Try again later.'}, status=429)
    upload = request.FILES.get('photo')
    if not upload:
        return JsonResponse({'error': 'Please choose an image.'}, status=400)
    try:
        result = verify_upload(upload, request.POST.get('username', '').strip(), request.user)
    except ValidationError as e:
        return JsonResponse({'error': _clean_photo_error(e)}, status=400)
    return JsonResponse({'points': total_points(result['findings']), 'findings': result['findings'],
                         'hash': result['hash']})


# ---------------------------------------------------------------- Pagination
# Records are never loaded all at once: Django's Paginator runs one COUNT query plus one
# "SELECT ... LIMIT <page size> OFFSET <n>" query per page, so a page costs the same whether the
# user has 50 or 50,000 saved analyses.
PER_PAGE_CHOICES = (10, 25, 50, 100)
DEFAULT_PER_PAGE = 10
SORTS = {                                   # whitelist: never trust a column name from the URL
    'newest': ('Newest first', ('-created_at', '-pk')),
    'oldest': ('Oldest first', ('created_at', 'pk')),
    'score_high': ('Highest score', ('-score', '-pk')),
    'score_low': ('Lowest score', ('score', 'pk')),
    'name': ('Username A-Z', ('username', 'pk')),
}                                           # the extra 'pk' keeps the order stable between pages
LIST_DEFER = ('bio', 'notes', 'photo_findings')   # long text the table never shows: don't fetch it


def _int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@require_GET
@login_required
def history_api(request):
    """JSON, paginated: /api/history/?page=2&per_page=20"""
    per_page = max(1, min(_int(request.GET.get('per_page'), 20), 100))
    paginator = Paginator(request.user.analyses.defer(*LIST_DEFER), per_page)
    page = paginator.get_page(max(1, _int(request.GET.get('page'), 1)))
    return JsonResponse({
        'count': paginator.count, 'page': page.number, 'num_pages': paginator.num_pages,
        'per_page': per_page, 'has_next': page.has_next(), 'has_previous': page.has_previous(),
        'results': [
            {'username': a.username, 'score': a.score, 'reasons': a.reason_list,
             'created_at': a.created_at.isoformat()} for a in page.object_list
        ]})


@login_required
def history_page(request):
    qs = request.user.analyses.all()
    stats = qs.aggregate(
        total=Count('id'),
        fake=Count('id', filter=Q(score__gte=FAKE_THRESHOLD)),
        avg=Avg('score'),
    )
    total = stats['total']
    chart = list(reversed(list(qs[:15])))  # oldest -> newest

    # READ with filtering: ?q=text searches username / bio / notes, ?verdict=fake|real
    q = request.GET.get('q', '').strip()
    verdict = request.GET.get('verdict', '')
    table = qs
    if q:
        table = table.filter(Q(username__icontains=q) | Q(bio__icontains=q) | Q(notes__icontains=q))
    if verdict == 'fake':
        table = table.filter(score__gte=FAKE_THRESHOLD)
    elif verdict == 'real':
        table = table.filter(score__lt=FAKE_THRESHOLD)

    # PAGINATION: page size + sort order come from the URL (validated), the page itself from ?page=
    per_page = _int(request.GET.get('per_page'), DEFAULT_PER_PAGE)
    if per_page not in PER_PAGE_CHOICES:
        per_page = DEFAULT_PER_PAGE
    sort = request.GET.get('sort', 'newest')
    if sort not in SORTS:
        sort = 'newest'
    paginator = Paginator(table.order_by(*SORTS[sort][1]).defer(*LIST_DEFER), per_page)
    number = max(1, _int(request.GET.get('page'), 1))        # junk or negative -> page 1
    page = paginator.get_page(number)                        # too big -> last page
    page_numbers = list(paginator.get_elided_page_range(page.number, on_each_side=2, on_ends=1))

    # Query string that keeps filters/sort/size on every page link (page=N is appended by the template)
    keep = {'q': q, 'verdict': verdict if verdict in ('fake', 'real') else '',
            'per_page': per_page if per_page != DEFAULT_PER_PAGE else '', 'sort': sort if sort != 'newest' else ''}
    qs_keep = urlencode({k: v for k, v in keep.items() if v})

    return render(request, 'detector/history.html', {
        'page': page, 'analyses': page.object_list, 'chart': chart, 'q': q, 'verdict': verdict,
        'paginator': paginator, 'page_numbers': page_numbers, 'ellipsis': Paginator.ELLIPSIS,
        'per_page': per_page, 'per_page_choices': PER_PAGE_CHOICES, 'sort': sort,
        'sorts': [(k, v[0]) for k, v in SORTS.items()], 'qs': qs_keep + '&' if qs_keep else '',
        'total': total, 'fake': stats['fake'], 'real': total - stats['fake'],
        'avg': round(stats['avg'] or 0),
    })


# ---------------------------------------------------------------- CRUD on Analysis (Django ORM)
def _own(request, pk):
    """Fetch one analysis, but only if it belongs to the signed-in user (else 404)."""
    return get_object_or_404(request.user.analyses, pk=pk)


@login_required
def analysis_create(request):
    """CREATE: form -> Analysis.objects.create (via ModelForm.save)."""
    form = AnalysisForm(request.POST or None, request.FILES or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.user = request.user
        obj.save()                       # save() computes the score
        messages.success(request, f'Saved @{obj.username} with score {obj.score}/100.')
        return redirect('analysis_detail', pk=obj.pk)
    return render(request, 'detector/analysis_form.html', {'form': form, 'mode': 'create'})


@login_required
def analysis_detail(request, pk):
    """READ one record."""
    return render(request, 'detector/analysis_detail.html', {'a': _own(request, pk)})


@login_required
def analysis_photo(request, pk):
    """Serve the stored photo, only to the user who owns the analysis (files are not publicly linked)."""
    obj = _own(request, pk)
    if not obj.photo:
        raise Http404('No photo')
    resp = FileResponse(obj.photo.open('rb'), content_type='image/jpeg')
    resp['Cache-Control'] = 'private, max-age=300'
    return resp


@login_required
def analysis_update(request, pk):
    """UPDATE: edit fields; the score and reasons are recalculated automatically."""
    obj = _own(request, pk)
    form = AnalysisForm(request.POST or None, request.FILES or None, instance=obj, user=request.user)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, f'Updated @{obj.username}. New score: {obj.score}/100.')
        return redirect('analysis_detail', pk=obj.pk)
    return render(request, 'detector/analysis_form.html', {'form': form, 'mode': 'edit', 'a': obj})


@login_required
def analysis_delete(request, pk):
    """DELETE one record (GET shows a confirmation page, POST deletes)."""
    obj = _own(request, pk)
    if request.method == 'POST':
        name = obj.username
        obj.delete()
        messages.success(request, f'Deleted @{name}.')
        return redirect('history')
    return render(request, 'detector/analysis_confirm_delete.html', {'a': obj})


@require_POST
@login_required
def analysis_bulk_action(request):
    """Bulk DELETE the ticked rows, delete everything, or re-score all (bulk UPDATE)."""
    action = request.POST.get('action')
    qs = request.user.analyses.all()
    if action == 'delete_selected':
        ids = [int(i) for i in request.POST.getlist('ids') if i.isdigit()]
        deleted, _ = qs.filter(pk__in=ids).delete()
        messages.success(request, f'Deleted {deleted} analysis record(s).')
    elif action == 'delete_all':
        deleted, _ = qs.delete()
        messages.success(request, f'Deleted all {deleted} analysis record(s).')
    elif action == 'rescore_all':
        rows = list(qs)
        for a in rows:
            a.rescore()
        Analysis.objects.bulk_update(rows, ['score', 'reasons'])
        messages.success(request, f'Re-scored {len(rows)} analysis record(s) with the current rules.')
    else:
        messages.error(request, 'Unknown action.')
    return redirect('history')


def signup(request):
    if request.user.is_authenticated:
        return redirect('index')
    form = UserCreationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        login(request, form.save())
        return redirect('index')
    return render(request, 'detector/signup.html', {'form': form})


def _safe_cell(value):
    """Stop spreadsheet formula injection when exporting user text to CSV."""
    value = str(value)
    return "'" + value if value[:1] in ('=', '+', '-', '@') else value


def bulk_page(request):
    return render(request, 'detector/bulk.html')


@require_POST
def bulk_api(request):
    """Analyze up to 500 profiles from an uploaded CSV."""
    f = request.FILES.get('file')
    if not f:
        return JsonResponse({'error': 'Please choose a CSV file.'}, status=400)
    if f.size > 1_000_000:
        return JsonResponse({'error': 'File too large (max 1 MB).'}, status=400)
    try:
        text = f.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        return JsonResponse({'error': 'File must be a UTF-8 CSV.'}, status=400)

    reader = csv.DictReader(io.StringIO(text))
    fields = {(n or '').strip().lower(): n for n in (reader.fieldnames or [])}
    missing = {'username', 'followers', 'following', 'posts'} - fields.keys()
    if missing:
        return JsonResponse({'error': 'Missing column(s): ' + ', '.join(sorted(missing))}, status=400)

    results, skipped, truncated, to_save = [], 0, False, []
    for i, row in enumerate(reader):
        if i >= 500:
            truncated = True
            break
        try:
            username = (row[fields['username']] or '').strip()
            bio = (row[fields['bio']] or '') if 'bio' in fields else ''
            followers = int(row[fields['followers']])
            following = int(row[fields['following']])
            posts = int(row[fields['posts']])
        except (ValueError, TypeError, KeyError):
            skipped += 1
            continue
        if len(username) < 3 or min(followers, following, posts) < 0:
            skipped += 1
            continue
        score, reasons, _ = score_profile(username, bio, followers, following, posts)
        results.append({'username': username, 'score': score,
                        'verdict': verdict_for(score),
                        'reasons': reasons})
        if request.user.is_authenticated:
            to_save.append(Analysis(
                user=request.user, username=username, bio=bio, followers=followers,
                following=following, posts=posts, score=score, reasons=json.dumps(reasons)))

    if to_save:
        Analysis.objects.bulk_create(to_save)
    return JsonResponse({'results': results, 'skipped': skipped,
                         'truncated': truncated, 'saved': len(to_save)})


@login_required
def history_export(request):
    resp = HttpResponse(content_type='text/csv')
    resp['Content-Disposition'] = 'attachment; filename="my_analyses.csv"'
    w = csv.writer(resp)
    w.writerow(['username', 'score', 'verdict', 'followers', 'following', 'posts', 'reasons', 'analyzed_at'])
    for a in request.user.analyses.all():
        w.writerow([_safe_cell(a.username), a.score, verdict_for(a.score),
                    a.followers, a.following, a.posts, _safe_cell('; '.join(a.reason_list)),
                    a.created_at.strftime('%Y-%m-%d %H:%M')])
    return resp


@require_POST
def ai_check(request):
    """Ask Gemini for a second opinion on one profile. The API key never leaves the server."""
    try:
        data = json.loads(request.body)
        username = str(data['username']).strip()
        bio = str(data.get('bio', ''))
        followers = int(data['followers'])
        following = int(data['following'])
        posts = int(data['posts'])
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse({'error': 'Invalid input'}, status=400)
    if min(followers, following, posts) < 0 or len(username) < 3:
        return JsonResponse({'error': 'Invalid values'}, status=400)

    # Protect your Gemini quota: limit checks per user / IP per hour.
    who = request.user.pk if request.user.is_authenticated else request.META.get('REMOTE_ADDR', 'anon')
    key = f'ai-checks:{who}'
    cache.add(key, 0, 3600)
    if cache.incr(key) > settings.AI_CHECKS_PER_HOUR:
        return JsonResponse({'error': 'Hourly AI check limit reached. Try again later.', 'code': 'limit'}, status=429)

    score, reasons, _ = score_profile(username, bio, followers, following, posts)
    try:
        result = ask_gemini(username, bio, followers, following, posts, score, reasons)
    except GeminiError as e:
        return JsonResponse({'error': e.message, 'code': e.code}, status=e.status)
    return JsonResponse(result)
