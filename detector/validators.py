"""Validation + safe re-encoding for uploaded profile photos.

Never trust the file name or the browser-supplied content type: we check the extension AND open
the bytes with Pillow to confirm it really is an image, then re-encode it (which also strips
EXIF data such as GPS location from the stored copy).
"""
import io
import os
import uuid
import warnings

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_EXTENSIONS = ('jpg', 'jpeg', 'png', 'webp')
ALLOWED_FORMATS = ('JPEG', 'PNG', 'WEBP')       # real format detected by Pillow
MIN_SIDE = 32                                    # px; tiny images are allowed but get flagged
MAX_SIDE = 8000                                  # px
STORED_MAX_SIDE = 1024                           # stored copy is shrunk so its longest side fits this


def max_bytes():
    return getattr(settings, 'PHOTO_MAX_BYTES', 10 * 1024 * 1024)


def photo_upload_to(instance, filename):
    """Random file name per upload: no path tricks, no name clashes."""
    return f'analysis_photos/{instance.user_id or 0}/{uuid.uuid4().hex}.jpg'


def validate_image_file(upload):
    """Raise ValidationError unless `upload` is a safe, reasonably sized image. Returns the real format."""
    if upload.size == 0:
        raise ValidationError('The file is empty.')
    if upload.size > max_bytes():
        raise ValidationError(f'Image is too large ({upload.size / 1024 / 1024:.1f} MB). '
                              f'Maximum is {max_bytes() // 1024 // 1024} MB.')

    ext = os.path.splitext(upload.name)[1].lower().lstrip('.')
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError('Unsupported file type. Upload a JPG, PNG or WEBP image.')

    upload.seek(0)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)   # treat bombs as errors
            with Image.open(upload) as img:
                fmt = img.format
                width, height = img.size
                img.verify()                       # detects truncated / corrupt files
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning,
            OSError, SyntaxError, ValueError):
        raise ValidationError('This file is not a valid image (it may be corrupt or not a real image).')
    finally:
        upload.seek(0)

    if fmt not in ALLOWED_FORMATS:
        raise ValidationError('Unsupported image format. Upload a JPG, PNG or WEBP image.')
    if width < MIN_SIDE or height < MIN_SIDE:
        raise ValidationError(f'Image is too small ({width}x{height}px). Minimum is {MIN_SIDE}x{MIN_SIDE}px.')
    if width > MAX_SIDE or height > MAX_SIDE:
        raise ValidationError(f'Image is too large ({width}x{height}px). Maximum is {MAX_SIDE}x{MAX_SIDE}px.')
    return fmt


def to_rgb(img):
    """Fix rotation and flatten transparency onto white."""
    img = ImageOps.exif_transpose(img)
    if img.mode in ('RGBA', 'LA', 'P'):
        img = img.convert('RGBA')
        background = Image.new('RGB', img.size, (255, 255, 255))
        background.paste(img, mask=img.getchannel('A'))
        return background
    return img.convert('RGB')


def make_stored_copy(img_rgb):
    """Shrink (keeping aspect ratio) and save as a JPEG without any metadata."""
    img = img_rgb.copy()
    img.thumbnail((STORED_MAX_SIDE, STORED_MAX_SIDE), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=85, optimize=True)
    return ContentFile(buf.getvalue(), name='photo.jpg')


def avatar_upload_to(instance, filename):
    """Legacy: only referenced by old migration 0004 (the profile-avatar feature was replaced)."""
    return f'avatars/{instance.user_id}/{uuid.uuid4().hex}.jpg'
