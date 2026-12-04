# Fake Profile Detector (Django)

## Run
Double-click `run.bat` (Windows), or in a terminal inside this folder:
```bash
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```
Open http://127.0.0.1:8000/

## Gemini AI second opinion (optional)
1. Get a free key: https://aistudio.google.com/apikey
2. Copy `.env.example` to `.env` (same folder as manage.py) and paste your key:
   `GEMINI_API_KEY=your_key_here`
3. Restart `python manage.py runserver`
4. Analyze a profile, then click **Ask Gemini AI for a second opinion**.

The key stays on the server (never sent to the browser). Limit: 20 AI checks per hour per user/IP
(`AI_CHECKS_PER_HOUR` in settings.py). Model defaults to `gemini-3.5-flash`; set `GEMINI_MODEL` in `.env` to change it.
Never share or upload your `.env` file.

## Features
- Gemini AI second-opinion button (verdict, confidence, red/green flags)
- Live score while typing (nothing saved)
- Sign up / sign in / sign out
- "Analyze Profile" saves the result to your own history (logged-in users)
- /history/ shows stats, a score chart and a table of your analyses
- Photo verification: upload a profile photo with an analysis and get fake-photo checks (see below)
- /admin/ (run `python manage.py createsuperuser` first)

## CRUD (Django ORM)
Signed-in users manage their own analyses (`Analysis` model):

| Operation | URL | ORM used |
|---|---|---|
| Create | `/analyses/new/` (also "Analyze Profile" on the home page, and bulk CSV) | `ModelForm.save()`, `objects.create()`, `bulk_create()` |
| Read | `/history/` (search `?q=`, filter `?verdict=fake\|real`, paging) and `/analyses/<id>/` | `filter()`, `Q`, `aggregate()`, `get_object_or_404()` |
| Update | `/analyses/<id>/edit/`, and **Re-score all** button | `save()`, `bulk_update()` (score is recalculated automatically) |
| Delete | `/analyses/<id>/delete/`, **Delete selected**, **Delete all** | `delete()`, `queryset.delete()` |

Users can only see or change their own records (other users' ids return 404).
Run `python manage.py crud_demo` to watch each ORM operation run in the terminal.

## Photo verification
Add a profile photo on the **home page** (the *Profile photo* box under Username) or on any analysis
(**+ Add** / **Edit** on the history page). The photo is checked for signs of being fake as soon as you
choose it, the result is added to the live suspicion score, and (when signed in) it is saved with the
analysis and shown on the analysis page. Signed-out users get the checks too, but nothing is stored and
the duplicate check is skipped (so nobody can probe what others have analysed).
Needs Pillow: `python -m pip install -r requirements.txt`, then `python manage.py migrate`.

| Check | Effect on score |
|---|---|
| Same photo already analysed under a different username (perceptual hash, survives resizing/recompression) | +30 |
| Metadata names an AI image generator (Stable Diffusion/Midjourney/DALL-E tags, "AI generated" IPTC tag) | +25 |
| Metadata names a stock-photo site (Shutterstock, Getty, iStock, Adobe Stock, Unsplash, ...) | +25 |
| No camera make/model in the file (screenshots, downloaded or re-shared images) | +8 |
| Square size typical of AI generators (512/768/1024/1536/2048) | +10 |
| Very low resolution (< 300 px) | +5 |
| Original camera make/model present | -10 |

The total photo effect is limited to between -10 and +40. All numbers are at the top of
`detector/photo_check.py`. **These are signals, not proof:** a clean photo can still be stolen, and
social sites strip metadata from real photos. Real stock/AI detection needs reverse-image search or
a vision model.

**Upload validation** (`detector/validators.py`, also checked in the browser for instant feedback):
file must not be empty; max 10 MB (`PHOTO_MAX_BYTES`); `.jpg/.jpeg/.png/.webp` only; the bytes must
really open as an image (renamed `.exe`/`.php`/text, truncated or corrupt files are rejected); real
format must be JPEG/PNG/WEBP (a GIF renamed `.png` is rejected); 32x32 px minimum, 8000x8000 px maximum.

**Privacy:** the stored copy is shrunk to max 1024 px and re-saved as JPEG with all metadata removed,
under a random name in `media/analysis_photos/`. Photos are only served through a login-protected page
(`/analyses/<id>/photo/`, owner only), so `media/` is never exposed. Replacing/removing a photo or
deleting the analysis deletes the file. Duplicate matches show only a count for other users' records;
names are listed only from your own history.

## Pagination (many records, shown efficiently)
The **My history** page never loads every record at once. It uses Django's `Paginator`, which runs one
`COUNT` query plus one `SELECT ... LIMIT <page size> OFFSET <n>` per page, so a page costs the same
with 50 or 50,000 saved analyses. Long text columns the table doesn't show (`bio`, `notes`,
`photo_findings`) are skipped with `.defer()`.

- Choose **10 / 25 / 50 / 100** rows per page and sort by newest, oldest, score or username (both are
  whitelisted, so nothing from the URL reaches the database unchecked). Sorting always adds the primary
  key as a tie-breaker so pages never overlap or skip rows.
- Search and the likely-fake / looks-authentic filter work together with paging; page links keep them.
- Numbered links with `...` for long lists (`1 2 ... 12 [13] 14 ... 26`), first / previous / next / last,
  and a "Showing 11-20 of 134 results" line. A bad page number (`abc`, `-3`) shows page 1; a too-big
  one shows the last page.
- The JSON API is paginated too: `/api/history/?page=2&per_page=20` returns
  `count, page, num_pages, has_next, has_previous, results`.

Run `python manage.py pagination_demo` to see it in the terminal: it creates 53 records, prints each
page with the SQL `LIMIT / OFFSET` used, the page links, and how bad page numbers are handled.

## Troubleshooting
Run `python manage.py check_setup`. It prints PASS / FAIL for the database migrations, the photo
columns, whether the home and history pages are the new versions, the media folder, the photo-check
pipeline and pagination, and says what to do about each FAIL.

## Production settings
Set `DJANGO_DEBUG=0`, `DJANGO_SECRET_KEY` and `DJANGO_ALLOWED_HOSTS` in the environment or `.env`
(see `.env.example`). The app refuses to start with debug off and no secret key.

## Endpoints
- `POST /api/analyze/`  {username, bio, followers, following, posts, preview?} -> {score, reasons, saved}
  (send multipart form data with a `photo` file to include photo verification)
- `POST /api/verify-photo/`  multipart {photo, username?} -> {points, findings} (nothing stored; `PHOTO_CHECKS_PER_HOUR` limit)
- `GET  /api/history/`  your last 20 analyses (login required)

## Tune it
- Scoring rules and all thresholds (including the 60 "fake" cut-off): top of `detector/scoring.py`
- Time zone: `TIME_ZONE` in `config/settings.py`
- Tests: `python manage.py test`
