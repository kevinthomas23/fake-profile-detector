import json
from django.contrib.auth.models import User
from django.test import TestCase, Client

FAKE = dict(username='user83920174', bio='DM for crypto', followers=0, following=400, posts=0)
REAL = dict(username='jane_doe', bio='Photographer', followers=850, following=420, posts=96)


class Base(TestCase):
    def setUp(self):
        self.c = Client(enforce_csrf_checks=True)
        self.c.get('/')

    def form(self, url, data):
        return self.c.post(url, data, HTTP_X_CSRFTOKEN=self.c.cookies['csrftoken'].value)

    def post(self, data):
        return self.c.post('/api/analyze/', json.dumps(data), content_type='application/json',
                           HTTP_X_CSRFTOKEN=self.c.cookies['csrftoken'].value)


class AnalyzeTests(Base):
    def test_page_loads(self):
        self.assertContains(self.c.get('/'), 'Fake Profile Detector')

    def test_scores(self):
        self.assertGreaterEqual(self.post(FAKE).json()['score'], 60)
        self.assertLess(self.post(REAL).json()['score'], 60)

    def test_validation(self):
        self.assertEqual(self.post(dict(FAKE, username='ab')).status_code, 400)

    def test_anonymous_not_saved(self):
        self.assertFalse(self.post(FAKE).json()['saved'])


class AuthTests(Base):
    def test_signup_login_and_history(self):
        r = self.form('/signup/', {'username': 'kevin', 'password1': 'Str0ng-pass-99',
                                     'password2': 'Str0ng-pass-99'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(self.post(FAKE).json()['saved'])
        self.assertFalse(self.post(dict(REAL, preview=True)).json()['saved'])
        page = self.c.get('/history/')
        self.assertContains(page, 'user83920174')
        self.assertNotContains(page, 'jane_doe')

    def test_history_requires_login(self):
        self.assertEqual(self.c.get('/history/').status_code, 302)

    def test_users_see_only_own_history(self):
        User.objects.create_user('a', password='x12345678!')
        self.form('/signup/', {'username': 'b', 'password1': 'Str0ng-pass-99',
                                 'password2': 'Str0ng-pass-99'})
        self.post(FAKE)
        other = Client(); other.login(username='a', password='x12345678!')
        self.assertNotContains(other.get('/history/'), 'user83920174')

    def test_login_and_logout(self):
        User.objects.create_user('z', password='Str0ng-pass-99')
        self.assertEqual(self.form('/login/', {'username': 'z', 'password': 'Str0ng-pass-99'}).status_code, 302)
        self.assertEqual(self.form('/logout/', {}).status_code, 302)
        self.assertEqual(self.c.get('/history/').status_code, 302)


class BulkAndExportTests(Base):
    def upload(self, text):
        from django.core.files.uploadedfile import SimpleUploadedFile
        f = SimpleUploadedFile('p.csv', text.encode(), content_type='text/csv')
        return self.c.post('/api/bulk/', {'file': f}, HTTP_X_CSRFTOKEN=self.c.cookies['csrftoken'].value)

    CSV = ('username,bio,followers,following,posts\n'
           'user83920174,DM for crypto,0,400,0\n'
           'jane_doe,Photographer,850,420,96\n'
           'ab,short,1,1,1\n'
           'bad_row,x,notanumber,1,1\n')

    def test_bulk_scores_and_skips(self):
        d = self.upload(self.CSV).json()
        self.assertEqual(len(d['results']), 2)
        self.assertEqual(d['skipped'], 2)
        self.assertGreaterEqual(d['results'][0]['score'], 60)
        self.assertEqual(d['saved'], 0)

    def test_bulk_missing_columns(self):
        self.assertEqual(self.upload('name,age\nx,1\n').status_code, 400)

    def test_bulk_saves_for_logged_in_and_export(self):
        self.form('/signup/', {'username': 'kev', 'password1': 'Str0ng-pass-99', 'password2': 'Str0ng-pass-99'})
        self.assertEqual(self.upload(self.CSV).json()['saved'], 2)
        r = self.c.get('/history/export/')
        self.assertEqual(r['Content-Type'], 'text/csv')
        self.assertIn('user83920174', r.content.decode())

    def test_export_requires_login(self):
        self.assertEqual(self.c.get('/history/export/').status_code, 302)

    def test_factors_returned(self):
        d = self.post(FAKE).json()
        self.assertTrue(d['factors'])
        self.assertEqual(sum(f['points'] for f in d['factors']) >= d['score'], True)

    def test_new_pages_load(self):
        self.assertContains(self.c.get('/bulk/'), 'Bulk analyze')


from unittest import mock
from django.core.cache import cache
from django.test import override_settings
from detector import ai


class FakeResp:
    def __init__(self, payload): self._b = json.dumps(payload).encode()
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False


def gemini_reply(obj):
    return {'candidates': [{'content': {'parts': [{'text': json.dumps(obj)}]}}]}


GOOD = {'verdict': 'fake', 'confidence': 91, 'summary': 'Looks like a spam bot.',
        'red_flags': ['No posts'], 'green_flags': []}


class GeminiTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()

    def ask(self, data=FAKE):
        return self.c.post('/api/ai-check/', json.dumps(data), content_type='application/json',
                           HTTP_X_CSRFTOKEN=self.c.cookies['csrftoken'].value)

    @override_settings(GEMINI_API_KEY='')
    def test_not_configured(self):
        r = self.ask()
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()['code'], 'not_configured')

    @override_settings(GEMINI_API_KEY='k')
    def test_success_and_key_sent_in_header_only(self):
        with mock.patch('urllib.request.urlopen', return_value=FakeResp(gemini_reply(GOOD))) as m:
            r = self.ask()
        self.assertEqual(r.json()['verdict'], 'fake')
        req = m.call_args[0][0]
        self.assertEqual(req.get_header('X-goog-api-key'), 'k')
        self.assertNotIn('k', req.full_url.split('?')[-1] if '?' in req.full_url else '')
        self.assertNotIn('"k"', r.content.decode())

    @override_settings(GEMINI_API_KEY='k', GEMINI_MODEL='gemini-3.5-flash')
    def test_falls_back_when_model_404(self):
        import urllib.error
        err = urllib.error.HTTPError('u', 404, 'nf', {}, None)
        with mock.patch('urllib.request.urlopen', side_effect=[err, FakeResp(gemini_reply(GOOD))]) as m:
            r = self.ask()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(m.call_count, 2)

    @override_settings(GEMINI_API_KEY='k')
    def test_bad_key_message(self):
        import urllib.error
        err = urllib.error.HTTPError('u', 400, 'bad', {}, None)
        with mock.patch('urllib.request.urlopen', side_effect=err):
            r = self.ask()
        self.assertEqual(r.json()['code'], 'bad_key')

    @override_settings(GEMINI_API_KEY='k', AI_CHECKS_PER_HOUR=2)
    def test_rate_limit(self):
        with mock.patch('urllib.request.urlopen', side_effect=lambda *a, **k: FakeResp(gemini_reply(GOOD))):
            self.assertEqual(self.ask().status_code, 200)
            self.assertEqual(self.ask().status_code, 200)
            self.assertEqual(self.ask().status_code, 429)

    def test_normalize_handles_junk_and_fences(self):
        out = ai.normalize({'verdict': 'WEIRD', 'confidence': 'abc', 'red_flags': 'x'})
        self.assertEqual((out['verdict'], out['confidence'], out['red_flags']), ('suspicious', 50, []))
        self.assertEqual(ai._extract_json('```json\n{"a": 1}\n```'), {'a': 1})

    @override_settings(GEMINI_API_KEY='k')
    def test_validation(self):
        self.assertEqual(self.ask(dict(FAKE, username='ab')).status_code, 400)


class CrudTests(Base):
    """CREATE / READ / UPDATE / DELETE of Analysis records through the ORM-backed views."""

    def setUp(self):
        super().setUp()
        self.form('/signup/', {'username': 'kev', 'password1': 'Str0ng-pass-99', 'password2': 'Str0ng-pass-99'})
        self.data = dict(username='user83920174', bio='DM for crypto', followers=0, following=400,
                         posts=0, notes='first')

    def make(self):
        from detector.models import Analysis
        return Analysis.objects.get(user__username='kev', username=self.data['username'])

    def test_create_scores_and_links_user(self):
        r = self.form('/analyses/new/', self.data)
        self.assertEqual(r.status_code, 302)
        a = self.make()
        self.assertGreaterEqual(a.score, 60)
        self.assertEqual(a.notes, 'first')

    def test_create_validation(self):
        r = self.form('/analyses/new/', dict(self.data, username='ab'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'at least 3 characters')

    def test_read_detail_and_search(self):
        self.form('/analyses/new/', self.data)
        a = self.make()
        self.assertContains(self.c.get(f'/analyses/{a.pk}/'), 'user83920174')
        self.assertContains(self.c.get('/history/?q=crypto'), 'user83920174')
        self.assertContains(self.c.get('/history/?q=nomatch'), 'No matches')
        self.assertContains(self.c.get('/history/?verdict=real'), 'No matches')

    def test_update_recomputes_score(self):
        self.form('/analyses/new/', self.data)
        a = self.make()
        before = a.score
        self.form(f'/analyses/{a.pk}/edit/', dict(self.data, bio='Photographer', followers=900,
                                                   following=400, posts=80, username='jane_doe'))
        a.refresh_from_db()
        self.assertLess(a.score, before)
        self.assertEqual(a.username, 'jane_doe')

    def test_delete_single_and_confirm_page(self):
        self.form('/analyses/new/', self.data)
        a = self.make()
        self.assertContains(self.c.get(f'/analyses/{a.pk}/delete/'), 'Delete this analysis?')
        self.form(f'/analyses/{a.pk}/delete/', {})
        from detector.models import Analysis
        self.assertFalse(Analysis.objects.filter(pk=a.pk).exists())

    def test_bulk_actions(self):
        from detector.models import Analysis
        self.form('/analyses/new/', self.data)
        self.form('/analyses/new/', dict(self.data, username='jane_doe', bio='Photographer',
                                          followers=850, following=420, posts=96))
        ids = list(Analysis.objects.values_list('pk', flat=True))
        Analysis.objects.filter(pk=ids[0]).update(score=1)            # make stale
        self.form('/analyses/bulk-action/', {'action': 'rescore_all'})
        self.assertNotEqual(Analysis.objects.get(pk=ids[0]).score, 1)
        self.form('/analyses/bulk-action/', {'action': 'delete_selected', 'ids': [ids[0]]})
        self.assertEqual(Analysis.objects.count(), 1)
        self.form('/analyses/bulk-action/', {'action': 'delete_all'})
        self.assertEqual(Analysis.objects.count(), 0)

    def test_cannot_touch_other_users_records(self):
        from detector.models import Analysis
        other = User.objects.create_user('other', password='x12345678!')
        a = Analysis.objects.create(user=other, username='someone', followers=1, following=1, posts=1)
        self.assertEqual(self.c.get(f'/analyses/{a.pk}/').status_code, 404)
        self.assertEqual(self.form(f'/analyses/{a.pk}/delete/', {}).status_code, 404)
        self.assertTrue(Analysis.objects.filter(pk=a.pk).exists())

    def test_crud_requires_login(self):
        anon = Client()
        for url in ('/analyses/new/', '/analyses/1/', '/analyses/1/edit/', '/analyses/1/delete/'):
            self.assertEqual(anon.get(url).status_code, 302)

    def test_crud_demo_command_runs(self):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command('crud_demo', stdout=out)
        self.assertIn('CRUD demo finished', out.getvalue())


class SettingsTests(TestCase):
    def test_single_time_zone_definition(self):
        from pathlib import Path
        from django.conf import settings
        text = (Path(settings.BASE_DIR) / 'config' / 'settings.py').read_text(encoding='utf-8')
        self.assertEqual(text.count('\nTIME_ZONE ='), 1)



# ---------------------------------------------------------------- Photo verification
import io
import os
import random
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image, PngImagePlugin

from .models import Analysis
from .scoring import score_profile

_TMP_MEDIA = tempfile.mkdtemp(prefix='fpd_media_')
BASE = dict(username='jane_doe', bio='Photographer', followers=850, following=420, posts=96)
BASE_SCORE = score_profile(*BASE.values())[0]


def pattern(seed, size=(400, 300)):
    """A distinct, non-flat picture per seed (flat images would all hash the same)."""
    rnd = random.Random(seed)
    small = Image.new('RGB', (16, 12))
    small.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(16 * 12)])
    return small.resize(size, Image.NEAREST)


def upload(img=None, fmt='PNG', name=None, exif=None, pnginfo=None, seed=1, size=(400, 300)):
    img = img or pattern(seed, size)
    buf = io.BytesIO()
    kw = {}
    if exif is not None:
        kw['exif'] = exif
    if pnginfo is not None:
        kw['pnginfo'] = pnginfo
    img.save(buf, format=fmt, **kw)
    ext = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp', 'GIF': 'gif'}[fmt]
    return SimpleUploadedFile(name or f'p.{ext}', buf.getvalue(), content_type=f'image/{ext}')


@override_settings(MEDIA_ROOT=_TMP_MEDIA)
class PhotoVerificationTests(Base):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_TMP_MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.form('/signup/', {'username': 'kev', 'password1': 'Str0ng-pass-99', 'password2': 'Str0ng-pass-99'})

    def tok(self, c=None):
        return (c or self.c).cookies['csrftoken'].value

    def add(self, photo=None, c=None, **over):
        c = c or self.c
        data = dict(BASE, notes='', **over)
        if photo is not None:
            data['photo'] = photo
        return c.post('/analyses/new/', data, HTTP_X_CSRFTOKEN=self.tok(c))

    def edit(self, pk, photo=None, **over):
        data = dict(BASE, notes='', **over)
        if photo is not None:
            data['photo'] = photo
        return self.c.post(f'/analyses/{pk}/edit/', data, HTTP_X_CSRFTOKEN=self.tok())

    def last(self):
        return Analysis.objects.latest('pk')

    def labels(self, a):
        return [f['label'] for f in a.photo_finding_list]

    # ---- scoring
    def test_no_photo_changes_nothing(self):
        self.assertEqual(self.add().status_code, 302)
        a = self.last()
        self.assertEqual((a.photo_points, a.score), (0, BASE_SCORE))
        self.assertFalse(a.photo)

    def test_plain_photo_without_metadata_adds_points_and_is_saved_small(self):
        self.assertEqual(self.add(upload(size=(2400, 1800))).status_code, 302)
        a = self.last()
        self.assertEqual(a.photo_points, 8)
        self.assertEqual(a.score, BASE_SCORE + 8)
        with Image.open(a.photo.path) as saved:
            self.assertEqual(saved.format, 'JPEG')
            self.assertLessEqual(max(saved.size), 1024)
        self.assertEqual(len(a.photo_hash), 16)

    def test_camera_metadata_lowers_score(self):
        exif = Image.Exif(); exif[0x010F] = 'Canon'; exif[0x0110] = 'EOS R6'
        self.add(upload(fmt='JPEG', exif=exif), username='cam_user99')
        a = self.last()
        self.assertEqual(a.photo_points, -10)
        self.assertIn('Original camera data found', self.labels(a))
        self.assertGreaterEqual(a.score, 0)

    def test_ai_generator_marker_flagged(self):
        info = PngImagePlugin.PngInfo(); info.add_text('parameters', 'Steps: 20, Sampler: Euler a')
        self.add(upload(pnginfo=info))
        a = self.last()
        self.assertIn('Metadata points to an AI image generator', self.labels(a))
        self.assertEqual(a.photo_points, 25 + 8)
        self.assertIn('Photo: Metadata points to an AI image generator', a.reason_list)

    def test_stock_marker_flagged(self):
        info = PngImagePlugin.PngInfo(); info.add_text('Copyright', 'Shutterstock, Inc.')
        self.add(upload(pnginfo=info))
        self.assertIn('Metadata mentions a stock-photo site', self.labels(self.last()))

    def test_ai_typical_square_size_and_low_res(self):
        self.add(upload(size=(1024, 1024)))
        self.assertIn('Size is typical of AI generators', self.labels(self.last()))
        self.add(upload(size=(100, 100), seed=2), username='tiny_pic_user')
        self.assertIn('Very low resolution', self.labels(self.last()))

    def test_photo_effect_is_capped(self):
        info = PngImagePlugin.PngInfo(); info.add_text('parameters', 'x'); info.add_text('Copyright', 'Getty Images')
        self.add(upload(size=(512, 512), pnginfo=info))
        self.assertLessEqual(self.last().photo_points, 40)

    # ---- duplicates
    def test_same_photo_under_different_username_is_flagged(self):
        self.add(upload(seed=7), username='original_owner')
        self.add(upload(seed=7), username='copycat_account')
        b = self.last()
        self.assertIn('Photo is re-used by other profiles', self.labels(b))
        self.assertGreaterEqual(b.photo_points, 30)
        self.assertIn('@original_owner', b.photo_findings)         # own history is named

    def test_same_photo_same_username_not_a_duplicate(self):
        self.add(upload(seed=7), username='same_person')
        self.add(upload(seed=7), username='same_person')
        self.assertNotIn('Photo is re-used by other profiles', self.labels(self.last()))

    def test_different_photos_not_duplicates(self):
        self.add(upload(seed=1), username='first_user')
        self.add(upload(seed=2), username='second_user')
        self.assertNotIn('Photo is re-used by other profiles', self.labels(self.last()))

    def test_duplicate_across_users_shows_count_but_not_names(self):
        User.objects.create_user('other', password='Str0ng-pass-99')
        o = Client(); o.login(username='other', password='Str0ng-pass-99'); o.get('/')
        self.add(upload(seed=9), c=o, username='secret_name')
        self.add(upload(seed=9), username='my_copy')
        b = self.last()
        self.assertIn('1 other analyzed profile', b.photo_findings)
        self.assertNotIn('secret_name', b.photo_findings)

    # ---- validation
    def assertRejected(self, resp, text):
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, text)
        self.assertEqual(Analysis.objects.count(), 0)

    def test_rejects_non_image_with_image_extension(self):
        self.assertRejected(self.add(SimpleUploadedFile('evil.jpg', b'<?php echo 1; ?>', content_type='image/jpeg')),
                            'not a valid image')

    def test_rejects_wrong_extension_and_gif(self):
        self.assertRejected(self.add(upload(name='pic.exe')), 'Unsupported file type')
        self.assertRejected(self.add(upload(fmt='GIF', name='anim.png')), 'Unsupported image format')

    def test_rejects_too_small_and_huge_dimensions(self):
        self.assertRejected(self.add(upload(size=(20, 20))), 'too small')
        self.assertRejected(self.add(upload(img=Image.new('RGB', (8001, 40)))), 'too large')

    @override_settings(PHOTO_MAX_BYTES=1000)
    def test_rejects_too_many_bytes(self):
        noisy = Image.effect_noise((400, 400), 80).convert('RGB')
        self.assertRejected(self.add(upload(img=noisy)), 'too large')

    def test_rejects_truncated_and_empty(self):
        good = upload().read()
        self.assertRejected(self.add(SimpleUploadedFile('cut.png', good[:len(good) // 2], content_type='image/png')),
                            'not a valid image')
        self.assertEqual(self.add(SimpleUploadedFile('e.png', b'', content_type='image/png')).status_code, 200)
        self.assertEqual(Analysis.objects.count(), 0)

    # ---- manage: replace / remove / delete / access
    def test_replace_rechecks_and_deletes_old_file(self):
        self.add(upload(seed=1))
        a = self.last(); first = a.photo.path
        self.edit(a.pk, upload(seed=2, fmt='JPEG'))
        a.refresh_from_db()
        self.assertNotEqual(a.photo.path, first)
        self.assertFalse(os.path.exists(first))
        self.assertTrue(os.path.exists(a.photo.path))

    def test_edit_without_new_photo_keeps_photo(self):
        self.add(upload())
        a = self.last(); path = a.photo.path; pts = a.photo_points
        self.edit(a.pk, bio='Updated bio')
        a.refresh_from_db()
        self.assertEqual((a.photo.path, a.photo_points, a.bio), (path, pts, 'Updated bio'))

    def test_failed_replace_keeps_existing_photo(self):
        self.add(upload())
        a = self.last(); path = a.photo.path
        r = self.edit(a.pk, SimpleUploadedFile('bad.png', b'nope', content_type='image/png'))
        self.assertEqual(r.status_code, 200)
        a.refresh_from_db()
        self.assertEqual(a.photo.path, path)
        self.assertTrue(os.path.exists(path))

    def test_remove_photo_resets_score_and_deletes_file(self):
        self.add(upload())
        a = self.last(); path = a.photo.path
        self.edit(a.pk, remove_photo='on')
        a.refresh_from_db()
        self.assertFalse(a.photo)
        self.assertEqual((a.photo_points, a.photo_hash, a.score), (0, '', BASE_SCORE))
        self.assertFalse(os.path.exists(path))

    def test_deleting_analysis_removes_file(self):
        self.add(upload())
        path = self.last().photo.path
        self.c.post(f'/analyses/{self.last().pk}/delete/', {}, HTTP_X_CSRFTOKEN=self.tok())
        self.assertFalse(os.path.exists(path))

    def test_delete_all_removes_files(self):
        self.add(upload(seed=1), username='one_user'); self.add(upload(seed=2), username='two_user')
        paths = [a.photo.path for a in Analysis.objects.all()]
        self.form('/analyses/bulk-action/', {'action': 'delete_all'})
        self.assertFalse(any(os.path.exists(p) for p in paths))

    def test_rescore_all_keeps_photo_points(self):
        self.add(upload())
        before = self.last().score
        self.form('/analyses/bulk-action/', {'action': 'rescore_all'})
        self.assertEqual(self.last().score, before)

    def test_photo_view_is_private(self):
        self.add(upload())
        a = self.last()
        self.assertEqual(self.c.get(f'/analyses/{a.pk}/photo/')['Content-Type'], 'image/jpeg')
        self.assertEqual(Client().get(f'/analyses/{a.pk}/photo/').status_code, 302)
        User.objects.create_user('other', password='Str0ng-pass-99')
        o = Client(); o.login(username='other', password='Str0ng-pass-99')
        self.assertEqual(o.get(f'/analyses/{a.pk}/photo/').status_code, 404)

    def test_detail_page_shows_findings(self):
        self.add(upload())
        page = self.c.get(f'/analyses/{self.last().pk}/')
        self.assertContains(page, 'Photo verification')
        self.assertContains(page, 'No camera data in the file')
        self.assertContains(page, f'/analyses/{self.last().pk}/photo/')

    def test_detail_page_without_photo_invites_upload(self):
        self.add()
        self.assertContains(self.c.get(f'/analyses/{self.last().pk}/'), 'No photo uploaded')


# ---------------------------------------------------------------- Photo verification on the home page (API)
@override_settings(MEDIA_ROOT=_TMP_MEDIA)
class HomePagePhotoApiTests(Base):
    FIELDS = dict(username='fake_acct_123456', bio='DM for crypto', followers=0, following=400, posts=0)

    def tok(self, c=None):
        return (c or self.c).cookies['csrftoken'].value

    def verify(self, photo=None, c=None, **extra):
        c = c or self.c
        data = dict(extra)
        if photo is not None:
            data['photo'] = photo
        return c.post('/api/verify-photo/', data, HTTP_X_CSRFTOKEN=self.tok(c))

    def analyze(self, photo=None, c=None, **over):
        c = c or self.c
        data = dict(self.FIELDS, **over)
        if photo is not None:
            data['photo'] = photo
        return c.post('/api/analyze/', data, HTTP_X_CSRFTOKEN=self.tok(c))

    def signup(self, name='kev'):
        self.form('/signup/', {'username': name, 'password1': 'Str0ng-pass-99', 'password2': 'Str0ng-pass-99'})

    def test_home_page_has_photo_field(self):
        page = self.c.get('/').content.decode()
        self.assertIn('id="photoFile"', page)
        self.assertIn('/api/verify-photo/', page)

    def test_verify_returns_findings_for_anonymous_without_duplicate_lookup(self):
        d = self.verify(upload(), username='someone').json()
        self.assertEqual(d['points'], 8)
        labels = [f['label'] for f in d['findings']]
        self.assertIn('No camera data in the file', labels)
        self.assertIn('Duplicate check skipped', labels)

    def test_anonymous_cannot_probe_for_saved_photos(self):
        self.signup()
        self.analyze(upload(seed=5))                              # signed in: saved with its photo
        anon = Client(); anon.get('/')
        d = self.verify(upload(seed=5), c=anon, username='probe_user').json()
        self.assertNotIn('Photo is re-used by other profiles', [f['label'] for f in d['findings']])

    def test_verify_flags_duplicate_for_signed_in_user(self):
        self.signup()
        self.analyze(upload(seed=5), username='first_owner')
        d = self.verify(upload(seed=5), username='copycat_one').json()
        self.assertIn('Photo is re-used by other profiles', [f['label'] for f in d['findings']])
        self.assertGreaterEqual(d['points'], 30)

    def test_verify_rejects_bad_files_with_message(self):
        for f, msg in [(SimpleUploadedFile('x.jpg', b'junk', content_type='image/jpeg'), 'not a valid image'),
                       (upload(name='x.exe'), 'Unsupported file type'),
                       (upload(size=(20, 20)), 'too small')]:
            r = self.verify(f)
            self.assertEqual(r.status_code, 400)
            self.assertIn(msg, r.json()['error'])
        self.assertEqual(self.verify().status_code, 400)          # no file at all

    def test_verify_requires_post_and_csrf(self):
        self.assertEqual(self.c.get('/api/verify-photo/').status_code, 405)
        self.assertEqual(Client(enforce_csrf_checks=True).post('/api/verify-photo/', {}).status_code, 403)

    @override_settings(PHOTO_CHECKS_PER_HOUR=2)
    def test_verify_is_rate_limited(self):
        from django.core.cache import cache
        cache.clear()
        self.assertEqual(self.verify(upload()).status_code, 200)
        self.assertEqual(self.verify(upload()).status_code, 200)
        self.assertEqual(self.verify(upload()).status_code, 429)
        cache.clear()

    def test_analyze_with_photo_adds_points_and_saves_for_signed_in_user(self):
        base = self.post(self.FIELDS).json()['score']             # plain JSON still works
        self.signup()
        d = self.analyze(upload(size=(1024, 1024))).json()
        self.assertEqual(d['photo']['points'], 8 + 10)
        self.assertEqual(d['score'], min(100, base + 18))
        self.assertTrue(d['saved'])
        a = Analysis.objects.get()
        self.assertEqual((a.score, a.photo_points), (d['score'], 18))
        self.assertTrue(os.path.exists(a.photo.path))
        self.assertEqual(d['url'], f'/analyses/{a.pk}/')
        self.assertTrue(any(f['label'].startswith('Photo:') for f in d['factors']))

    def test_analyze_with_photo_preview_and_anonymous_save_nothing(self):
        d = self.analyze(upload(), preview='true').json()
        self.assertFalse(d['saved'])
        self.assertFalse(self.analyze(upload()).json()['saved'])
        self.assertEqual(Analysis.objects.count(), 0)

    def test_analyze_with_bad_photo_is_rejected_and_nothing_saved(self):
        self.signup()
        r = self.analyze(SimpleUploadedFile('bad.png', b'nope', content_type='image/png'))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['field'], 'photo')
        self.assertEqual(Analysis.objects.count(), 0)

    def test_analyze_without_photo_has_no_photo_block(self):
        self.assertNotIn('photo', self.post(self.FIELDS).json())


# ---------------------------------------------------------------- Pagination
from django.db import connection
from django.test.utils import CaptureQueriesContext


class PaginationTests(Base):
    """53 records -> 6 pages of 10 (the last has 3)."""

    def setUp(self):
        super().setUp()
        self.form('/signup/', {'username': 'kev', 'password1': 'Str0ng-pass-99', 'password2': 'Str0ng-pass-99'})
        self.user = User.objects.get(username='kev')
        self.make(53)

    def make(self, n, start=1):
        Analysis.objects.bulk_create([
            Analysis(user=self.user, username=f'person_{i:03d}', bio='bio text', followers=i, following=i,
                     posts=i, score=(i * 37) % 101) for i in range(start, start + n)])

    def rows(self, resp):
        """usernames in the table, in order"""
        import re
        return re.findall(r'>@(person_\d{3,})<', resp.content.decode())

    def test_first_page_shows_ten_newest(self):
        r = self.c.get('/history/')
        self.assertEqual(len(self.rows(r)), 10)
        self.assertContains(r, 'Showing <strong>1&ndash;10</strong> of <strong>53</strong>')
        self.assertContains(r, 'page 1 of 6')

    def test_last_page_has_remainder(self):
        r = self.c.get('/history/?page=6')
        self.assertEqual(len(self.rows(r)), 3)
        self.assertContains(r, '51&ndash;53')

    def test_pages_do_not_overlap_and_cover_everything(self):
        seen = []
        for n in range(1, 7):
            seen += self.rows(self.c.get(f'/history/?page={n}'))
        self.assertEqual(len(seen), 53)
        self.assertEqual(len(set(seen)), 53)

    def test_bad_page_numbers_do_not_crash(self):
        self.assertContains(self.c.get('/history/?page=abc'), 'page 1 of 6')
        self.assertContains(self.c.get('/history/?page=999'), 'page 6 of 6')
        self.assertContains(self.c.get('/history/?page=-3'), 'page 1 of 6')

    def test_per_page_choices_and_whitelist(self):
        self.assertEqual(len(self.rows(self.c.get('/history/?per_page=25'))), 25)
        self.assertEqual(len(self.rows(self.c.get('/history/?per_page=100'))), 53)
        self.assertEqual(len(self.rows(self.c.get('/history/?per_page=7'))), 10)       # not allowed -> default
        self.assertEqual(len(self.rows(self.c.get('/history/?per_page=abc'))), 10)

    def test_sorting_and_stable_order_across_pages(self):
        r = self.c.get('/history/?sort=name')
        self.assertEqual(self.rows(r), [f'person_{i:03d}' for i in range(1, 11)])
        r2 = self.c.get('/history/?sort=name&page=2')
        self.assertEqual(self.rows(r2)[0], 'person_011')
        top = self.c.get('/history/?sort=score_high')
        scores = [int(x) for x in __import__('re').findall(r'pill pill-\w+">(\d+)/100', top.content.decode())]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_unknown_sort_falls_back_instead_of_erroring(self):
        self.assertEqual(self.c.get('/history/?sort=password;drop').status_code, 200)

    def test_links_keep_filters_sort_and_size(self):
        r = self.c.get('/history/?q=person&verdict=fake&sort=name&per_page=10')
        html = r.content.decode()
        self.assertIn('q=person&amp;verdict=fake&amp;sort=name&amp;page=2', html)          # default size is omitted
        html = self.c.get('/history/?q=person&per_page=25&sort=score_low').content.decode()
        self.assertIn('q=person&amp;per_page=25&amp;sort=score_low&amp;page=2', html)

    def test_filter_then_paginate_counts_only_matches(self):
        r = self.c.get('/history/?q=person_05')                  # person_050 .. person_053
        self.assertEqual(len(self.rows(r)), 4)
        self.assertContains(r, 'of <strong>4</strong>')
        self.assertNotContains(r, 'class="pagination"')          # one page -> no page links

    def test_page_links_are_elided_for_many_pages(self):
        self.make(200, start=100)                                # 253 records -> 26 pages
        html = self.c.get('/history/?page=13').content.decode()
        self.assertIn('class="gap"', html)
        self.assertIn('class="current" aria-current="page">13<', html)
        self.assertNotIn('>7<', html.split('class="pagination"')[1])  # far-away pages are hidden behind "..."

    def test_no_results_message(self):
        r = self.c.get('/history/?q=zzzz-no-match')
        self.assertContains(r, 'No matches')
        self.assertContains(r, 'No results')

    def test_cost_does_not_grow_with_table_size(self):
        with CaptureQueriesContext(connection) as small:
            self.c.get('/history/?page=2')
        self.make(500, start=1000)
        with CaptureQueriesContext(connection) as big:
            self.c.get('/history/?page=2')
        self.assertEqual(len(small), len(big))                    # same number of queries
        self.assertEqual(len(self.rows(self.c.get('/history/?page=2'))), 10)   # and only one page of rows

    def test_table_query_skips_long_text_columns(self):
        with CaptureQueriesContext(connection) as ctx:
            self.c.get('/history/')
        table_sql = [q['sql'] for q in ctx.captured_queries if 'LIMIT 10' in q['sql'] and 'ORDER BY' in q['sql']][-1]
        self.assertNotIn('"bio"', table_sql.split(' FROM ')[0])
        self.assertNotIn('"notes"', table_sql.split(' FROM ')[0])

    def test_only_own_records_are_paginated(self):
        User.objects.create_user('other', password='Str0ng-pass-99')
        Analysis.objects.bulk_create([Analysis(user=User.objects.get(username='other'), username=f'person_9{i:02d}',
                                               followers=1, following=1, posts=1, score=5) for i in range(30)])
        self.assertContains(self.c.get('/history/'), 'of <strong>53</strong>')

    def test_page_requires_login(self):
        self.assertEqual(Client().get('/history/?page=2').status_code, 302)

    # ---- JSON API
    def test_api_is_paginated(self):
        d = self.c.get('/api/history/?page=2&per_page=20').json()
        self.assertEqual((d['count'], d['page'], d['num_pages'], d['per_page']), (53, 2, 3, 20))
        self.assertEqual(len(d['results']), 20)
        self.assertTrue(d['has_next'] and d['has_previous'])
        last = self.c.get('/api/history/?page=3&per_page=20').json()
        self.assertEqual((len(last['results']), last['has_next']), (13, False))

    def test_api_limits_and_bad_input(self):
        self.assertEqual(self.c.get('/api/history/?per_page=100000').json()['per_page'], 100)
        self.assertEqual(self.c.get('/api/history/?per_page=0').json()['per_page'], 1)
        self.assertEqual(self.c.get('/api/history/?page=zzz&per_page=abc').json()['page'], 1)
