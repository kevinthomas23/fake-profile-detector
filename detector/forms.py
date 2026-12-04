from django import forms

from .models import Analysis
from .photo_check import find_duplicate, inspect_photo
from .validators import make_stored_copy, validate_image_file


class AnalysisForm(forms.ModelForm):
    """Create / edit an analysis. The score is recomputed on save, including the photo checks."""

    photo = forms.ImageField(
        label='Profile photo for verification (optional)', required=False,
        widget=forms.FileInput(attrs={'accept': 'image/jpeg,image/png,image/webp', 'id': 'photoInput'}),
        help_text='JPG, PNG or WEBP, up to 10 MB. Upload the photo used by the profile you are checking.',
        error_messages={'invalid_image': 'This file is not a valid image.'},
    )
    remove_photo = forms.BooleanField(required=False, label='Remove the current photo')

    field_order = ['username', 'photo', 'remove_photo', 'bio', 'followers', 'following', 'posts', 'notes']

    class Meta:
        model = Analysis
        fields = ['username', 'bio', 'followers', 'following', 'posts', 'notes']
        widgets = {
            'bio': forms.Textarea(attrs={'rows': 3}),
            'notes': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Optional private notes'}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self._photo = None
        self._old_photo = self.instance.photo.name if self.instance.photo else ''
        if not self._old_photo:
            del self.fields['remove_photo']

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if len(username) < 3:
            raise forms.ValidationError('Username must be at least 3 characters.')
        return username

    def clean_photo(self):
        upload = self.cleaned_data.get('photo')
        if upload:
            validate_image_file(upload)
            self._photo = inspect_photo(upload)       # hash + metadata findings
        return upload

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self._photo:                                # new / replacement photo
            findings = list(self._photo['findings'])
            dup = find_duplicate(self._photo['hash'], obj.username, self.user or obj.user, obj.pk)
            if dup:
                findings.append(dup)
            obj.photo = make_stored_copy(self._photo['rgb'])
            obj.photo_hash = self._photo['hash']
            obj.set_photo_findings(findings)
        elif self.cleaned_data.get('remove_photo'):
            obj.clear_photo()
        if commit:
            obj.save()
            if self._old_photo and self._old_photo != (obj.photo.name if obj.photo else ''):
                obj.photo.storage.delete(self._old_photo)   # don't leave replaced/removed files behind
        return obj
