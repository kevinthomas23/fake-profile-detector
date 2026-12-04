import json

from django.conf import settings
from django.db import models

from .scoring import FAKE_THRESHOLD, score_profile
from .photo_check import total_points
from .validators import photo_upload_to


class Analysis(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.CASCADE, related_name='analyses',
    )
    username = models.CharField(max_length=150)
    bio = models.TextField(blank=True)
    followers = models.PositiveIntegerField()
    following = models.PositiveIntegerField()
    posts = models.PositiveIntegerField()
    score = models.PositiveSmallIntegerField()
    reasons = models.TextField(default='[]')
    notes = models.TextField(blank=True)
    # Photo verification (optional): the stored copy, its perceptual hash, and what the checks found.
    photo = models.ImageField(upload_to=photo_upload_to, blank=True)
    photo_hash = models.CharField(max_length=16, blank=True, db_index=True)
    photo_findings = models.TextField(default='[]')
    photo_points = models.SmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'analyses'

    @property
    def is_fake(self):
        return self.score >= FAKE_THRESHOLD

    @property
    def reason_list(self):
        try:
            return json.loads(self.reasons)
        except ValueError:
            return []

    @property
    def photo_finding_list(self):
        try:
            return json.loads(self.photo_findings)
        except ValueError:
            return []

    def set_photo_findings(self, findings):
        self.photo_findings = json.dumps(findings)
        self.photo_points = total_points(findings)

    def clear_photo(self):
        """Forget the photo and its findings (the file itself is deleted by the caller)."""
        self.photo = None
        self.photo_hash = ''
        self.photo_findings = '[]'
        self.photo_points = 0

    def rescore(self):
        """Recompute score + reasons from the current field values and photo findings (does not save)."""
        base, reasons, _ = score_profile(
            self.username, self.bio, self.followers, self.following, self.posts)
        reasons += ['Photo: ' + f['label'] for f in self.photo_finding_list if f['points'] > 0]
        self.score = max(0, min(100, base + self.photo_points))
        self.reasons = json.dumps(reasons)

    def save(self, *args, **kwargs):
        # CREATE and UPDATE both go through here, so the score always matches the data.
        if kwargs.get('update_fields') is None:
            self.rescore()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.username} ({self.score}/100)'

