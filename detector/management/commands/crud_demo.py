"""Demonstrates CRUD with the Django ORM:  python manage.py crud_demo"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db.models import Avg, Count, Q

from detector.models import Analysis
from detector.scoring import FAKE_THRESHOLD


class Command(BaseCommand):
    help = 'Runs Create / Read / Update / Delete on the Analysis model and prints each step.'

    def handle(self, *args, **opts):
        out = self.stdout.write
        user, _ = get_user_model().objects.get_or_create(username='crud_demo_user')

        out('--- CREATE ---')
        a = Analysis.objects.create(user=user, username='user83920174', bio='DM for crypto',
                                    followers=0, following=400, posts=0)
        Analysis.objects.bulk_create([
            Analysis(user=user, username='jane_doe', bio='Photographer', followers=850,
                     following=420, posts=96, score=0),
            Analysis(user=user, username='promo_bot_9981', bio='', followers=3, following=900,
                     posts=1, score=0),
        ])
        out(f'created {a!r}; total rows for demo user: {user.analyses.count()}')

        out('--- READ ---')
        out(f'get(pk): {Analysis.objects.get(pk=a.pk)}')
        out(f'filter(score>={FAKE_THRESHOLD}): {list(user.analyses.filter(score__gte=FAKE_THRESHOLD))}')
        out(f'search "jane": {list(user.analyses.filter(Q(username__icontains="jane") | Q(bio__icontains="jane")))}')
        out(f'order_by(-score)[:2]: {list(user.analyses.order_by("-score")[:2])}')
        out(f'aggregate: {user.analyses.aggregate(n=Count("id"), avg=Avg("score"))}')

        out('--- UPDATE ---')
        a.followers, a.posts = 5000, 120
        a.save()                                  # score is recalculated in save()
        a.refresh_from_db()
        out(f'after editing one row -> score {a.score}')
        n = user.analyses.filter(posts__lt=5).update(notes='needs review')   # queryset UPDATE
        out(f'queryset update() touched {n} row(s)')
        rows = list(user.analyses.all())
        for r in rows:
            r.rescore()
        Analysis.objects.bulk_update(rows, ['score', 'reasons'])
        out(f'bulk_update re-scored {len(rows)} row(s)')

        out('--- DELETE ---')
        a.delete()
        out(f'deleted one row; {user.analyses.count()} left')
        deleted, _ = user.analyses.all().delete()
        out(f'queryset delete() removed {deleted} row(s); {user.analyses.count()} left')
        user.delete()
        self.stdout.write(self.style.SUCCESS('CRUD demo finished (demo user removed).'))
