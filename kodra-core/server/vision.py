"""Real image understanding for Ask/Build attachments (PR #91).

Bug fixed: Isaac attached a screenshot in Ask and Kodra ignored the
image, inspecting its own codebase instead, because attachments were
only a filename note appended to the prompt. Now image bytes travel
(base64, request-scoped only) to a vision-capable provider:
Gemini `inline_data` parts, or an OpenAI-compatible model whose name
indicates vision. Non-vision brains are skipped by the provider
chain; if none can read the image the user gets an honest
"couldn't read the image" error - never a codebase answer.

Privacy: images are validated in memory, passed to the provider for
this request only, never stored server-side and never logged
(base64 must not appear in any log line or error message).
"""
import base64
import binascii
from typing import Any, Dict, List

MAX_IMAGES = 3
MAX_IMAGE_BYTES = 4 * 1024 * 1024  # 4 MB decoded, per image
ALLOWED_MIME_TYPES = ("image/png", "image/jpeg", "image/webp")

# Magic bytes per type: the declared mime must match the real bytes,
# so a renamed binary cannot ride in as a "png".
_MAGIC = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/webp": (b"RIFF",),  # + "WEBP" at offset 8, checked below
}

IMAGE_READ_ERROR = (
    "Kodra couldn't read the attached image this time. "
    "Try again in a minute, or attach a clearer PNG/JPG/WebP "
    "screenshot under 4 MB."
)

_ASK_SYSTEM = (
    "You are Kodra, an AI coding partner. The user attached image(s) "
    "and asked a question about them. Answer ONLY from what is "
    "actually visible in the attached image(s): describe the visible "
    "UI, text, layout and any problems you can see. Do NOT inspect, "
    "guess about, or describe any codebase, workspace, files or "
    "repository - you have no access to them in this request. If "
    "part of the image is unreadable, say so plainly instead of "
    "inventing details. Reply in the user's language."
)

_DESCRIBE_SYSTEM = (
    "You are Kodra's design-reference reader. Describe the attached "
    "image(s) for a website/app builder: layout structure, sections, "
    "navigation, colors, typography feel, visible text/headings, "
    "components and spacing. Only report what is actually visible; "
    "say what is unreadable instead of inventing it. Be concise and "
    "structured. Do not copy logos or branding verbatim."
)


class ImageValidationError(ValueError):
    """Friendly, user-safe validation failure (no base64 inside)."""


def _normalize_mime(raw: Any) -> str:
    mime = str(raw or "").strip().lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    return mime


def validate_images(raw: Any) -> List[Dict[str, str]]:
    """Validate client-sent image attachments.

    raw: list of {name, mime_type, data(base64)} or None.
    Returns [{name, mime_type, data}] with normalized mime types.
    Raises ImageValidationError with a friendly message.
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ImageValidationError("Attached images were malformed.")
    if len(raw) > MAX_IMAGES:
        raise ImageValidationError(
            f"Attach at most {MAX_IMAGES} images per message.")
    images: List[Dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ImageValidationError("Attached images were malformed.")
        name = str(item.get("name") or "image")[:120]
        mime = _normalize_mime(item.get("mime_type") or item.get("type"))
        if mime not in ALLOWED_MIME_TYPES:
            raise ImageValidationError(
                f"{name}: only PNG, JPG or WebP images can be read.")
        data = item.get("data")
        if not isinstance(data, str) or not data:
            raise ImageValidationError(f"{name}: image data is missing.")
        # Accept a data: URL prefix defensively, store raw base64 only.
        if data.startswith("data:"):
            _, _, data = data.partition(",")
        # Cheap size gate before decoding (base64 expands ~4/3).
        if len(data) > (MAX_IMAGE_BYTES * 4 // 3) + 1024:
            raise ImageValidationError(
                f"{name} is larger than 4 MB - attach a smaller image.")
        try:
            decoded = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            raise ImageValidationError(
                f"{name}: image data is not valid base64.")
        if not decoded or len(decoded) > MAX_IMAGE_BYTES:
            raise ImageValidationError(
                f"{name} is larger than 4 MB - attach a smaller image.")
        if not any(decoded.startswith(m) for m in _MAGIC[mime]) or (
                mime == "image/webp" and decoded[8:12] != b"WEBP"):
            raise ImageValidationError(
                f"{name}: file contents do not match a "
                f"{mime.split('/')[1].upper()} image.")
        images.append({"name": name, "mime_type": mime, "data": data})
    return images


def _vision_messages(prompt: str,
                     images: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    return [{
        "role": "user",
        "content": prompt,
        "images": [{"mime_type": img["mime_type"], "data": img["data"]}
                   for img in images],
    }]


def answer_image_question(provider: Any, task: str,
                          images: List[Dict[str, str]]) -> str:
    """Ask-mode vision answer. No tools, no codebase access.

    Raises the provider's ProviderError unchanged on failure so the
    caller can refund credits and show IMAGE_READ_ERROR - it must
    never fall back to inspecting the workspace.
    """
    prompt = (task or "").strip() or "Describe this image."
    names = ", ".join(img["name"] for img in images)
    text = provider.complete(
        _ASK_SYSTEM,
        _vision_messages(
            f"Attached image(s): {names}\n\nUser question: {prompt}",
            images))
    return str(text or "").strip()


def describe_images_for_build(provider: Any,
                             images: List[Dict[str, str]]) -> str:
    """Vision description step for Build design references.

    The description (not the image bytes) is appended to the build
    prompt, so the generation call itself stays text-only and can
    use any brain in the chain.
    """
    text = provider.complete(
        _DESCRIBE_SYSTEM,
        _vision_messages(
            "Describe this design reference for rebuilding a similar "
            "layout (structure and style, not copied branding).",
            images))
    return str(text or "").strip()
