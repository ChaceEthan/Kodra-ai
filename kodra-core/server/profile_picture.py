"""Profile picture validation + optimization (PR #107).

Storage: the optimized 512x512 JPEG (base64) lives on the user record
itself (Postgres in production via DATABASE_URL, JSON fallback locally),
so it survives refresh, logout/login, server restart, redeploy and other
devices with NO external object-storage credentials. It is never stored
in browser localStorage or a temp directory as the source of truth.

Server-side: magic-byte format check (JPG/PNG/WebP only), 10 MB cap,
dimension bounds, full decode with Pillow (rejects corrupted/polyglot
files), EXIF orientation applied then ALL metadata stripped by
re-encoding a fresh 512x512 JPEG.
"""
import base64
import binascii
import io
from typing import Any, Dict, Tuple

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_DIMENSION = 8000
MIN_DIMENSION = 32
AVATAR_SIZE = 512

_FORMATS = {  # magic prefix -> format name
    b"\xff\xd8\xff": "jpeg",
    b"\x89PNG\r\n\x1a\n": "png",
}


def detect_format(data: bytes) -> str:
    for magic, name in _FORMATS.items():
        if data.startswith(magic):
            return name
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return ""


class ProfilePictureError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def decode_upload(payload: Any) -> bytes:
    """Accept {image_base64} or a data: URI; enforce the 10 MB cap."""
    raw = ""
    if isinstance(payload, dict):
        raw = payload.get("image_base64") or payload.get("image") or ""
    if not isinstance(raw, str) or not raw.strip():
        raise ProfilePictureError("Choose an image first.")
    raw = raw.strip()
    if raw.startswith("data:"):
        head, _, raw = raw.partition(",")
        if ";base64" not in head:
            raise ProfilePictureError("That image format is not supported. Use JPG, PNG or WebP.")
    # Reject oversized payloads before allocating the decoded bytes.
    if len(raw) > (MAX_UPLOAD_BYTES * 4 // 3) + 1024:
        raise ProfilePictureError("That image is larger than 10 MB. Choose a smaller photo.", 413)
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise ProfilePictureError("That file could not be read as an image.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ProfilePictureError("That image is larger than 10 MB. Choose a smaller photo.", 413)
    if not data:
        raise ProfilePictureError("Choose an image first.")
    return data


def optimize_avatar(data: bytes) -> Tuple[bytes, Dict[str, Any]]:
    """Validate + return (jpeg_bytes_512, meta). Raises ProfilePictureError."""
    fmt = detect_format(data)
    if not fmt:
        raise ProfilePictureError("That file is not a JPG, PNG or WebP image.")
    try:
        from PIL import Image, ImageOps
    except ImportError:  # pragma: no cover - Pillow is in requirements
        raise ProfilePictureError(
            "Image processing is unavailable on the server right now.", 503)
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()  # structural check; reopen for actual pixels
        with Image.open(io.BytesIO(data)) as img:
            if (img.format or "").lower() not in ("jpeg", "png", "webp"):
                raise ProfilePictureError("That file is not a JPG, PNG or WebP image.")
            width, height = img.size
            if width < MIN_DIMENSION or height < MIN_DIMENSION:
                raise ProfilePictureError("That image is too small. Use at least 32×32 pixels.")
            if width > MAX_DIMENSION or height > MAX_DIMENSION:
                raise ProfilePictureError("That image is too large. Use at most 8000×8000 pixels.")
            img = ImageOps.exif_transpose(img)  # bake orientation, drop EXIF
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                background = Image.new("RGB", img.size, (255, 255, 255))
                background.paste(img, mask=img.split()[-1])
                img = background
            else:
                img = img.convert("RGB")
            img = ImageOps.fit(img, (AVATAR_SIZE, AVATAR_SIZE),
                               method=Image.LANCZOS)  # center-crop square
            out = io.BytesIO()
            # Fresh encode: no EXIF/metadata survives.
            img.save(out, format="JPEG", quality=85, optimize=True)
            jpeg = out.getvalue()
    except ProfilePictureError:
        raise
    except Exception:
        raise ProfilePictureError("That image appears corrupted. Choose another photo.")
    return jpeg, {"format": fmt, "width": AVATAR_SIZE, "height": AVATAR_SIZE,
                  "bytes": len(jpeg)}


def avatar_fields(jpeg: bytes, updated_at: str) -> Dict[str, Any]:
    return {
        "avatar_data": base64.b64encode(jpeg).decode("ascii"),
        "avatar_content_type": "image/jpeg",
        "avatar_updated_at": updated_at,
    }


def public_avatar(user: Dict[str, Any]) -> Dict[str, Any]:
    """What other account payloads may see: presence + version only.
    The image bytes are served owner-only, never in public payloads."""
    return {
        "has_avatar": bool((user or {}).get("avatar_data")),
        "avatar_updated_at": (user or {}).get("avatar_updated_at"),
    }
