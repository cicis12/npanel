"""Validate small project images; never embed arbitrary uploaded SVG in HTML."""

import math
import re
from io import BytesIO
from xml.etree import ElementTree as ET

from defusedxml.ElementTree import fromstring
from PIL import Image, ImageOps, UnidentifiedImageError

from app.auth.security import AuthError

MATERIAL_PROJECT_ICONS = {
    "folder",
    "school",
    "public",
    "groups",
    "account_balance",
    "event",
    "volunteer_activism",
    "science",
    "work",
    "payments",
}
MAX_ICON_BYTES = 256 * 1024
SVG_TAGS = {
    "svg",
    "g",
    "path",
    "circle",
    "ellipse",
    "rect",
    "line",
    "polyline",
    "polygon",
    "title",
    "desc",
}
SVG_ATTRIBUTES = {
    "viewBox",
    "width",
    "height",
    "x",
    "y",
    "x1",
    "x2",
    "y1",
    "y2",
    "cx",
    "cy",
    "r",
    "rx",
    "ry",
    "d",
    "points",
    "transform",
    "fill",
    "fill-rule",
    "fill-opacity",
    "stroke",
    "stroke-width",
    "stroke-linecap",
    "stroke-linejoin",
    "stroke-opacity",
    "opacity",
    "preserveAspectRatio",
    "version",
}


def validate_icon(data: bytes) -> tuple[bytes, str, str]:
    if not data or len(data) > MAX_ICON_BYTES:
        raise AuthError("icon_too_large", 413)
    if data.lstrip().startswith(b"<"):
        return validate_svg(data), "image/svg+xml", "svg"
    try:
        with Image.open(BytesIO(data)) as original:
            if (
                original.format not in {"PNG", "JPEG", "WEBP"}
                or original.width > 4096
                or original.height > 4096
                or original.width * original.height > 4_000_000
                or getattr(original, "n_frames", 1) != 1
            ):
                raise AuthError("invalid_icon")
            original.load()
            image = ImageOps.exif_transpose(original).convert("RGBA")
            image.thumbnail((256, 256))
            # Re-encode pixels; do not retain EXIF, ICC, comments or other source metadata.
            clean = Image.new("RGBA", image.size)
            clean.paste(image)
            result = BytesIO()
            clean.save(result, format="PNG")
            if result.tell() > MAX_ICON_BYTES:
                raise AuthError("icon_too_large", 413)
            return result.getvalue(), "image/png", "png"
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise AuthError("invalid_icon") from error


def validate_svg(data: bytes) -> bytes:
    try:
        root = fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
        if root.tag not in {"svg", "{http://www.w3.org/2000/svg}svg"}:
            raise ValueError("Not SVG")
        bounds = [
            float(value) for value in re.split(r"[\s,]+", root.attrib.get("viewBox", "").strip())
        ]
        if (
            len(bounds) != 4
            or not all(math.isfinite(value) for value in bounds)
            or bounds[2] <= 0
            or bounds[3] <= 0
        ):
            raise ValueError("Invalid SVG viewBox")
        elements = list(root.iter())
        if len(elements) > 1024:
            raise ValueError("Too many elements")
        for element in elements:
            if element.tag.startswith("{") and not element.tag.startswith(
                "{http://www.w3.org/2000/svg}"
            ):
                raise ValueError("Foreign namespace")
            tag = element.tag.rsplit("}", 1)[-1]
            if tag not in SVG_TAGS:
                raise ValueError("Active or unsupported SVG element")
            element.tag = tag
            for name, value in element.attrib.items():
                # Reject scripts, event handlers, CSS, URLs, external resources and animations.
                if name not in SVG_ATTRIBUTES or len(value) > 65536:
                    raise ValueError("Unsupported SVG attribute")
                if "\\" in value:
                    raise ValueError("Escaped CSS values are not supported")
                if re.search(r"url\s*\(|javascript:|data:|https?:|[<>]", value, re.I):
                    raise ValueError("External or active SVG value")
            if tag not in {"title", "desc"}:
                element.text = None
            element.tail = None
        root.set("xmlns", "http://www.w3.org/2000/svg")
        root.set("width", "64")
        root.set("height", "64")
        if "viewBox" not in root.attrib:
            # Require a coordinate system before replacing intrinsic dimensions.
            raise ValueError("SVG viewBox is required")
        return ET.tostring(root, encoding="utf-8")
    except AuthError:
        raise
    except Exception as error:
        raise AuthError("invalid_icon") from error
