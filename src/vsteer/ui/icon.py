"""Draw the V-Steer logo and the lower-right tray status badge."""

from __future__ import annotations

from enum import Enum

from PIL import Image, ImageDraw, ImageFilter


class IconState(Enum):
    READY = "ready"  # remote connected and game selected
    PARTIAL = "partial"  # waiting for a game
    IDLE = "idle"  # searching for the remote
    ASLEEP = "asleep"
    ERROR = "error"  # steering is impossible


LOW_BATTERY = 15
BACKGROUND = "#050506"
WHITE = "#FFFFFF"
BADGE = "#42454D"


def _logo(draw: ImageDraw.ImageDraw, k: float, colour: str) -> None:
    """The V and its three speed lines share a 160-unit grid."""
    def polygon(points):
        draw.polygon([(round(x * k), round(y * k)) for x, y in points], fill=colour)

    polygon([(21, 27), (61, 34), (87, 118), (70, 137), (45, 48)])
    polygon([(81, 86), (109, 34), (150, 25), (124, 47), (112, 54), (124, 51), (91, 110)])
    for start, y, end in [(14, 60, 44), (4, 78, 50), (20, 96, 55)]:
        polygon([(start, y), (end - 3, y - 6), (end, y + 6)])


def _badge(image: Image.Image, state: IconState, k: float) -> None:
    shadow = Image.new("RGBA", image.size)
    ImageDraw.Draw(shadow).ellipse(tuple(round(v * k) for v in (91, 89, 165, 163)), fill=(0, 0, 0, 225))
    image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(4 * k)))
    draw = ImageDraw.Draw(image)

    def circle(x, y, r, colour):
        draw.ellipse((round((x-r)*k), round((y-r)*k), round((x+r)*k)-1, round((y+r)*k)-1), fill=colour)

    circle(128, 126, 32, "#ED3549" if state is IconState.ERROR else BADGE)
    if state is IconState.ASLEEP:
        circle(127, 127, 23, "#E1DAFE")
        circle(138, 118, 19, BADGE)
    elif state is IconState.ERROR:
        draw.rounded_rectangle(tuple(round(v*k) for v in (122, 104, 134, 129)), radius=5*k, fill=WHITE)
        circle(128, 142, 7, WHITE)
    else:
        circle(128, 126, 19, "#60C7FF" if state is IconState.IDLE else "#FFCD42")


def render(state: IconState, size: int) -> Image.Image:
    canvas = size * 8
    k = canvas / 160
    image = Image.new("RGBA", (canvas, canvas))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, canvas - 1, canvas - 1), radius=36*k, fill=BACKGROUND)
    _logo(draw, k, WHITE)
    if state is not IconState.READY:
        _badge(image, state, k)
    return image.resize((size, size), Image.Resampling.LANCZOS)
