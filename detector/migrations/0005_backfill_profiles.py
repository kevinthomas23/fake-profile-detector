from django.conf import settings
from django.db import migrations


def create_missing_profiles(apps, schema_editor):
    """Give every existing user a profile row (new users get one from a signal)."""
    User = apps.get_model(*settings.AUTH_USER_MODEL.split('.'))
    UserProfile = apps.get_model('detector', 'UserProfile')
    UserProfile.objects.bulk_create(
        [UserProfile(user_id=pk) for pk in User.objects.filter(profile__isnull=True).values_list('pk', flat=True)])


class Migration(migrations.Migration):
    dependencies = [('detector', '0004_userprofile')]
    operations = [migrations.RunPython(create_missing_profiles, migrations.RunPython.noop)]
