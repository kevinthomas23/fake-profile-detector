"""Demonstrates pagination with the Django ORM:  python manage.py pagination_demo [--total 53] [--per-page 10]

Creates demo records, shows them one page at a time with django.core.paginator.Paginator, prints the
SQL (LIMIT / OFFSET) behind each page, then removes the demo data.
"""
import re

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db import connection
from django.test.utils import CaptureQueriesContext

from detector.models import Analysis


class Command(BaseCommand):
    help = 'Shows many records page by page (Paginator) and the LIMIT/OFFSET queries it runs.'

    def add_arguments(self, parser):
        parser.add_argument('--total', type=int, default=53, help='how many demo records to create')
        parser.add_argument('--per-page', type=int, default=10, help='records per page')

    def handle(self, *args, **opts):
        out = self.stdout.write
        total, size = opts['total'], opts['per_page']
        user, _ = get_user_model().objects.get_or_create(username='pagination_demo_user')

        out(f'--- SETUP: creating {total} demo records ---')
        Analysis.objects.bulk_create([
            Analysis(user=user, username=f'demo_user_{i:03d}', bio='demo', followers=i * 7,
                     following=i, posts=i % 40, score=(i * 37) % 101)
            for i in range(1, total + 1)])

        # 1. The paginator: nothing is fetched yet, it is only told what to slice and how big a page is.
        records = user.analyses.order_by('id')          # a stable order is required for stable pages
        paginator = Paginator(records, size)
        out(f'\n--- PAGINATOR: {paginator.count} records, {size} per page -> {paginator.num_pages} pages ---')

        # 2. Walk through every page. Each page is ONE query with LIMIT/OFFSET (plus one COUNT, once).
        for number in paginator.page_range:
            with CaptureQueriesContext(connection) as q:
                page = paginator.page(number)
                names = [a.username for a in page.object_list]     # the query runs here
            limit = re.search(r'LIMIT \d+(?: OFFSET \d+)?', q.captured_queries[-1]['sql'])
            out(f'page {number}/{paginator.num_pages}: rows {page.start_index()}-{page.end_index()} '
                f'| {names[0]} .. {names[-1]} ({len(names)} rows) '
                f'| prev={page.has_previous()} next={page.has_next()} | {limit.group(0) if limit else "?"}')

        # 3. Page links with "..." for long lists (what the History page shows under the table)
        out('\n--- PAGE LINKS (elided range, current page in []) ---')
        for current in (1, paginator.num_pages // 2 or 1, paginator.num_pages):
            parts = [f'[{n}]' if n == current else str(n)
                     for n in paginator.get_elided_page_range(current, on_each_side=1, on_ends=1)]
            out(f'on page {current}: ' + ' '.join(parts))

        # 4. Bad input: get_page() never crashes, page() raises exceptions you can handle
        out('\n--- BAD PAGE NUMBERS ---')
        out(f"get_page('abc') -> page {paginator.get_page('abc').number} (not a number: first page)")
        out(f'get_page(999)   -> page {paginator.get_page(999).number} (too big: last page)')
        for bad in ('abc', 999):
            try:
                paginator.page(bad)
            except (PageNotAnInteger, EmptyPage) as exc:
                out(f'page({bad!r}) raises {type(exc).__name__}: {exc}')

        # 5. Why it is efficient: the page cost does not grow with the table
        with CaptureQueriesContext(connection) as q:
            list(Paginator(user.analyses.order_by('id'), size).page(paginator.num_pages).object_list)
        out(f'\n--- EFFICIENCY: showing the last page ran {len(q)} queries (COUNT + one LIMIT/OFFSET SELECT), '
            f'fetching {paginator.page(paginator.num_pages).end_index() - paginator.page(paginator.num_pages).start_index() + 1} '
            f'of {total} rows ---')

        user.delete()
        out('Pagination demo finished (demo data removed).')
