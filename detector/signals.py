from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Analysis


@receiver(post_delete, sender=Analysis)
def remove_photo_file(sender, instance, **kwargs):
    """Deleting an analysis (one, selected, all, or via its user) must not leave photo files on disk."""
    if instance.photo:
        instance.photo.delete(save=False)
