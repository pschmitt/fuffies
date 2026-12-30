"""Pictures people upload: whatever comes in, a small square WebP without metadata goes out."""

import io

from PIL import Image, ImageOps

SIDE = 256
LARGEST = 10 * 1024 * 1024  # bytes of an upload
PIXELS = 50_000_000  # more is no photo but an attack


def square(content, crop=True):
    """`crop` cuts the edges off, for photos; otherwise the whole picture stays, for logos."""
    try:
        with Image.open(io.BytesIO(content), formats=("PNG", "JPEG", "WEBP")) as image:
            if image.width * image.height > PIXELS:
                raise ValueError("this picture is too large")
            image.draft("RGB", (SIDE * 2, SIDE * 2))
            turned = ImageOps.exif_transpose(image).convert("RGBA")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        text = str(error) if str(error).startswith("this picture") else "this is not a PNG, JPEG or WebP picture"
        raise ValueError(text) from None
    fitted = ImageOps.fit(turned, (SIDE, SIDE)) if crop else ImageOps.contain(turned, (SIDE, SIDE))
    out = Image.new("RGBA", (SIDE, SIDE))  # a new one, so nothing but the pixels is left
    out.paste(fitted, ((SIDE - fitted.width) // 2, (SIDE - fitted.height) // 2))
    packed = io.BytesIO()
    out.save(packed, "WEBP", quality=88)
    return packed.getvalue()
