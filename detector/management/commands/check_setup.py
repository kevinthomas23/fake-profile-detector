"""Self-check:  python manage.py check_setup   (prints PASS / FAIL for each part of the app)"""
import io
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.template.loader import get_template
from django.urls import NoReverseMatch, reverse


class Command(BaseCommand):
    help = 'Checks that photo verification, pagination and the database are set up correctly.'

    def handle(self, *args, **opts):
        results = []

        def check(name, fn):
            try:
                detail = fn()
                results.append((True, name, detail or ''))
            except Exception as exc:                                  # report, never crash
                results.append((False, name, f'{type(exc).__name__}: {exc}'))

        def versions():
            import PIL
            import django
            return f'Python {sys.version.split()[0]}, Django {django.get_version()}, Pillow {PIL.__version__}'

        def migrations():
            ex = MigrationExecutor(connection)
            todo = ex.migration_plan(ex.loader.graph.leaf_nodes())
            if todo:
                raise RuntimeError('not applied: ' + ', '.join(str(m[0]) for m in todo) + '  -> run: python manage.py migrate')
            return 'all applied'

        def columns():
            from detector.models import Analysis
            cols = {c.name for c in connection.introspection.get_table_description(connection.cursor(), Analysis._meta.db_table)}
            missing = {'photo', 'photo_hash', 'photo_findings', 'photo_points'} - cols
            if missing:
                raise RuntimeError(f'database is missing {sorted(missing)} -> run: python manage.py migrate')
            return 'photo columns present'

        def home_template():
            src = Path(get_template('detector/index.html').origin.name).read_text(encoding='utf-8')
            if 'photoFile' not in src:
                raise RuntimeError('home page is the OLD version (no photo box). Copy the newest project files over this folder.')
            return f'{get_template("detector/index.html").origin.name}'

        def history_template():
            src = Path(get_template('detector/history.html').origin.name).read_text(encoding='utf-8')
            if 'class="pagination"' not in src:
                raise RuntimeError('history page is the OLD version (no pagination).')
            return 'pagination present'

        def urls():
            for n in ('verify_photo', 'history', 'analysis_create'):
                reverse(n)
            reverse('analysis_photo', args=[1])
            return 'photo + history URLs found'

        def media():
            root = Path(settings.MEDIA_ROOT)
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=root):
                pass
            return f'writable: {root}'

        def pipeline():
            from django.core.files.uploadedfile import SimpleUploadedFile
            from PIL import Image
            from detector.photo_check import inspect_photo
            from detector.validators import make_stored_copy, validate_image_file
            buf = io.BytesIO()
            Image.new('RGB', (300, 200), (10, 120, 200)).save(buf, 'PNG')
            up = SimpleUploadedFile('t.png', buf.getvalue(), content_type='image/png')
            validate_image_file(up)
            res = inspect_photo(up)
            make_stored_copy(res['rgb'])
            return f'{len(res["findings"])} findings, hash {res["hash"]}'

        def paginator():
            from django.core.paginator import Paginator
            p = Paginator(range(53), 10)
            assert p.num_pages == 6 and len(p.page(6).object_list) == 3
            return '53 records -> 6 pages'

        check('Versions', versions)
        check('Migrations', migrations)
        check('Database columns', columns)
        check('Home page template', home_template)
        check('History template', history_template)
        check('URLs', urls)
        check('Media folder', media)
        check('Photo check pipeline', pipeline)
        check('Pagination', paginator)

        for ok, name, detail in results:
            self.stdout.write(f'{"PASS" if ok else "FAIL"}  {name:<22} {detail}')
        bad = sum(1 for ok, *_ in results if not ok)
        self.stdout.write('\nEverything looks good.' if not bad else f'\n{bad} problem(s) found - see FAIL lines above.')
