"""Draws the countdown and the value labels on the finished frame, so text stays sharp."""
from functools import lru_cache

from PIL import Image, ImageDraw


@lru_cache(maxsize=512)
def pill(text: str, size: int, kind: str) -> Image.Image | None:
    from renderer import font, printable
    face = font(size)
    if not face:
        return None
    text = printable(face, text)
    way = "ltr" if kind.startswith("clock") else "rtl"
    width, height = int(face.getlength(text, direction=way)) + 40, int(size * 1.6)
    tail = 12 if kind == "label" else 0
    layer = Image.new("RGBA", (width, height + tail))
    draw = ImageDraw.Draw(layer)
    fill, ink = {"label": ((255, 250, 232, 245), "#3a1c06"), "clock": ((20, 20, 30, 215), "white"),
                 "clock-low": ((190, 45, 35, 235), "white")}[kind]
    draw.rounded_rectangle([0, 0, width - 1, height - 1], height // 3, fill=fill, outline="#ffc928", width=3)
    if tail:  # a small pointer, so it is clear whose number this is
        draw.polygon([(width / 2 - 11, height - 3), (width / 2 + 11, height - 3), (width / 2, height + tail - 1)],
                     fill=fill)
    draw.text((width / 2, height / 2), text, font=face, anchor="mm", direction=way, fill=ink)
    return layer


def faded(layer: Image.Image, alpha: float) -> Image.Image:
    if alpha >= 1:
        return layer
    out = layer.copy()
    out.putalpha(layer.getchannel("A").point(lambda v: int(v * alpha)))
    return out


def countdown(frame: Image.Image, text: str, seconds: int, age: int) -> None:
    layer = pill(text, 52, "clock-low" if seconds <= 10 else "clock")
    if layer is None:
        return
    if age < 5:  # a small beat each time the number changes
        k = 1 + 0.07 * (1 - age / 5)
        big = layer.resize((round(layer.width * k), round(layer.height * k)), Image.Resampling.BILINEAR)
        frame.paste(big, (24 - (big.width - layer.width) // 2, 24 - (big.height - layer.height) // 2), big)
    else:
        frame.paste(layer, (24, 24), layer)


def label(frame: Image.Image, text: str, head: tuple, visibility: float) -> None:
    """head = screen position of the top of the character's head."""
    layer = pill(text, 38, "label")
    if layer is None or visibility <= 0:
        return
    x = min(max(8, head[0] - layer.width / 2), frame.width - layer.width - 8)
    y = max(8, head[1] - layer.height - 6 + (1 - visibility) * 10)
    layer = faded(layer, visibility)
    frame.paste(layer, (round(x), round(y)), layer)
