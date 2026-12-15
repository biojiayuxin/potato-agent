"""Load model-ready images without auxiliary inference or changing source files."""

from __future__ import annotations

import base64
import io
import json
import tempfile
import warnings
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

from tools.registry import registry
from tools.vision_tools import _download_image, _validate_image_url_async

if TYPE_CHECKING:
    from PIL import Image

MAX_IMAGE_BYTES = 50 * 1024 * 1024
SUPPORTED_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}
IMAGE_FORMAT_HELP = "PNG/JPEG/WebP/GIF, MPO, HEIC/HEIF or AVIF"


def open_attachment_image(stream: BinaryIO) -> Image.Image:
    """Identify an image by content for both attachment metadata and model input."""
    from PIL import Image

    if stream.read(8)[4:] == b"ftyp":
        # Importing this plugin registers the HEIF decoder once, even for a .jpg path.
        from pillow_heif import HeifImagePlugin  # noqa: F401

    stream.seek(0)
    return Image.open(stream)


def _encode_photo(img: Image.Image) -> tuple[bytes, str]:
    """Decode just the primary image and discard camera metadata and auxiliary layers."""
    from PIL import ImageOps

    # Pillow opens MPO on the base JPEG. HEIF can declare a different primary
    # frame, and libheif has already applied its container rotation.
    ImageOps.exif_transpose(img, in_place=True)
    profile = img.info.get("icc_profile")
    img.info.clear()
    output = io.BytesIO()
    if img.has_transparency_data:
        img.save(output, format="PNG", icc_profile=profile)
        mime = "image/png"
    else:
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.save(output, format="JPEG", quality=92, icc_profile=profile)
        mime = "image/jpeg"
    if output.tell() > MAX_IMAGE_BYTES:
        raise ValueError("Converted image exceeds the 50 MiB limit")
    return output.getvalue(), mime


def load_image(path: Path) -> dict:
    """Preserve native images byte-for-byte and normalize phone photos in memory."""
    from agent.file_safety import raise_if_read_blocked
    from PIL import Image

    try:
        path = path.resolve()
        raise_if_read_blocked(str(path))
        with path.open("rb") as stream:
            raw = stream.read(MAX_IMAGE_BYTES + 1)
        if not raw or len(raw) > MAX_IMAGE_BYTES:
            raise ValueError("Image is empty or exceeds the 50 MiB input limit")
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with open_attachment_image(io.BytesIO(raw)) as img:
                # Pillow reports some Ultra HDR gain-map files as JPEG with an MP index.
                if img.format in {"MPO", "HEIF", "AVIF"} or (img.format == "JPEG" and "mp" in img.info):
                    raw, mime = _encode_photo(img)
                elif img.format in SUPPORTED_FORMATS:
                    mime = SUPPORTED_FORMATS[img.format]
                    img.verify()
                else:
                    raise ValueError(f"Unsupported image format. Use {IMAGE_FORMAT_HELP}")
                width, height = img.size
        return {"url": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}",
                "size_bytes": len(raw), "width": width, "height": height, "mime": mime}
    except ValueError:
        raise
    except Exception:
        raise ValueError("Image could not be read or validated; check the file or upload it again") from None


def image_result(source: str, loaded: dict, question: str = "") -> dict:
    note = f"Image source: {source}\nUse read_image to reload this source if the image is no longer in context."
    if question:
        note += f"\nQuestion: {question}"
    return {"_multimodal": True,
            "content": [{"type": "text", "text": note},
                        {"type": "image_url", "image_url": {"url": loaded["url"]}}],
            "text_summary": note,
            "meta": {"image_url": source, "native_vision": True,
                     **{key: loaded[key] for key in ("size_bytes", "width", "height")}}}


async def read_image(image_url: str, question: str = ""):
    from potato_hermes_lite.attachments import resolve_attachment_path
    from tools.interrupt import is_interrupted

    try:
        if is_interrupted():
            raise ValueError("Image loading interrupted")
        if not isinstance(image_url, str) or not image_url.strip():
            raise ValueError("image_url must be a local path or HTTP(S) URL")
        source = image_url.strip()
        if source.startswith(("http://", "https://")):
            if not await _validate_image_url_async(source):
                raise ValueError("Image URL is not allowed")
            with tempfile.TemporaryDirectory(prefix="potato-image-") as directory:
                path = Path(directory) / "image"
                await _download_image(source, path)
                loaded = load_image(path)
        else:
            path = resolve_attachment_path(source)
            if path is None:
                raise ValueError("Image file is unavailable; regenerate it or upload it again")
            source = str(path)
            loaded = load_image(path)
        if is_interrupted():
            raise ValueError("Image loading interrupted")
        return image_result(source, loaded, question)
    except Exception:
        # Do not expose source paths, URL credentials or transport details in errors/logs.
        return json.dumps({"success": False, "error":
                          "Image could not be loaded. Check access, size (50 MiB maximum), and format "
                          f"({IMAGE_FORMAT_HELP}). Regenerate it or upload it again. No visual analysis was performed."})


READ_IMAGE_SCHEMA = {
    "name": "read_image",
    "description": "Load a local or HTTP(S) image into your visual context. Use after rendering PDF pages or crops to PNG. For MPO, HEIC/HEIF and AVIF photos, inspect the primary image. No separate vision model is used.",
    "parameters": {"type": "object", "properties": {
        "image_url": {"type": "string", "description": "Local image path or HTTP(S) URL"},
        "question": {"type": "string", "description": "Optional focus for your inspection"},
    }, "required": ["image_url"]},
}

registry.deregister("vision_analyze")
registry.register(name="read_image", toolset="vision", schema=READ_IMAGE_SCHEMA,
                  handler=lambda args, **kw: read_image(args.get("image_url", ""), args.get("question", "")),
                  check_fn=lambda: True, is_async=True, description="Load image pixels", emoji="🖼️")
