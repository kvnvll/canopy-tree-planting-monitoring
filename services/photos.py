from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from models import FieldPhoto, db
from services.rules import RuleError

PHOTO_LIMIT = 5 * 1024**2
PHOTO_COLUMNS = {"sites": FieldPhoto.site_id, "batches": FieldPhoto.batch_id, "visits": FieldPhoto.visit_id}


def get_photo(resource, key):
    return db.session.scalar(db.select(FieldPhoto).where(PHOTO_COLUMNS[resource] == key))


def optimize(upload):
    if upload is None or not upload.filename:
        raise RuleError("Choose a JPEG, PNG or WebP photo.")
    raw = upload.stream.read(PHOTO_LIMIT + 1)
    if len(raw) > PHOTO_LIMIT:
        raise RuleError("Photo exceeds the 5 MB limit.", 413)
    try:
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 24_000_000 or getattr(image, "is_animated", False):
                raise RuleError("Choose a still photo of 24 megapixels or less.")
            image.verify()
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as image:
            normalized = ImageOps.exif_transpose(image).convert("RGB")
            normalized.thumbnail((1600, 1600))
            result = BytesIO()
            normalized.save(result, "WEBP", quality=83)
    except RuleError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
        raise RuleError("That file could not be opened as a JPEG, PNG or WebP photo.") from exc
    return result.getvalue()

