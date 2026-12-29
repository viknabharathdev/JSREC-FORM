"""Private, versioned signature images for authorized reviewers."""
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
from struct import error as StructError
from uuid import uuid4
import warnings

from flask import current_app
from PIL import Image, ImageOps
from sqlalchemy import select

from .extensions import db
from .models import Faculty, SignatureVersion


MAX_UPLOAD_BYTES = 1024 * 1024
MAX_NORMALIZED_BYTES = 9 * 1024 * 1024
MAX_WIDTH = 2000
MAX_HEIGHT = 1000
FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
STORAGE_KEY = re.compile(r"[a-f0-9]{32}")


class SignatureError(ValueError):
    pass


def normalize_signature(upload):
    if upload is None or not upload.filename:
        raise SignatureError("Choose a signature image.")
    contents = upload.stream.read(MAX_UPLOAD_BYTES + 1)
    if not contents or len(contents) > MAX_UPLOAD_BYTES:
        raise SignatureError("Choose a nonempty signature image up to 1 MiB.")
    expected = FORMATS.get(Path(upload.filename).suffix.lower())
    if expected is None:
        raise SignatureError("Choose a PNG, JPEG, or WebP image.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            original = Image.open(BytesIO(contents), formats=["PNG", "JPEG", "WEBP"])
        with original:
            if original.format != expected or getattr(original, "n_frames", 1) != 1:
                raise SignatureError("Use a single image frame and an extension matching its format.")
            # Check dimensions before decoding, including EXIF-rotated dimensions.
            if (max(original.size) > MAX_WIDTH
                    or original.width * original.height > MAX_WIDTH * MAX_HEIGHT):
                raise SignatureError("Signature dimensions must fit within 2000 × 1000 pixels.")
            original.verify()
        with Image.open(BytesIO(contents), formats=[expected]) as original:
            oriented = ImageOps.exif_transpose(original)
            if oriented.width > MAX_WIDTH or oriented.height > MAX_HEIGHT:
                raise SignatureError("Signature dimensions must fit within 2000 × 1000 pixels.")
            rgba = oriented.convert("RGBA")
            cleaned = Image.frombytes("RGBA", rgba.size, rgba.tobytes())
            output = BytesIO()
            cleaned.save(output, format="PNG")
            return output.getvalue()
    except (OSError, EOFError, StructError, SyntaxError, ValueError,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        if isinstance(error, SignatureError):
            raise
        raise SignatureError("The signature file could not be decoded as a valid image.") from None


def active_signature(reviewer_id, *, lock_owner=False):
    if lock_owner:
        db.session.execute(select(Faculty.id).where(Faculty.id == reviewer_id).with_for_update()).scalar_one()
    return db.session.scalar(select(SignatureVersion).where(
        SignatureVersion.reviewer_id == reviewer_id, SignatureVersion.active_slot == 1
    ))


def private_path(key):
    if not STORAGE_KEY.fullmatch(key):
        raise SignatureError("Signature image unavailable.")
    root = Path(current_app.config.get("SIGNATURE_DIRECTORY", Path(current_app.instance_path) / "signatures"))
    return root / f"{key}.png"


def read_signature(version):
    try:
        path = private_path(version.storage_key)
        if path.is_symlink():
            raise OSError("Unexpected signature link")
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                             | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(descriptor, "rb") as stored:
            data = stored.read(MAX_NORMALIZED_BYTES + 1)
    except OSError:
        raise SignatureError("Signature image unavailable.") from None
    if len(data) > MAX_NORMALIZED_BYTES or sha256(data).hexdigest() != version.sha256:
        raise SignatureError("Signature image unavailable.")
    return data


def replace_signature(reviewer_id, data):
    """Activate a normalized PNG and retain any previously active version."""
    existing = active_signature(reviewer_id, lock_owner=True)
    if existing:
        existing.active_slot = None
        db.session.flush()
    key = uuid4().hex
    path = private_path(key)
    created = False
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        created = True
        with os.fdopen(descriptor, "wb") as image_file:
            image_file.write(data)
        now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        db.session.add(SignatureVersion(
            reviewer_id=reviewer_id, storage_key=key, sha256=sha256(data).hexdigest(),
            created_at=now, activated_at=now, active_slot=1,
        ))
        db.session.commit()
    except Exception:
        db.session.rollback()
        if created:
            path.unlink(missing_ok=True)
        raise
