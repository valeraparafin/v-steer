import pytest

from vsteer.ui.icon import IconState, render


@pytest.mark.parametrize("size", [16, 32, 256])
@pytest.mark.parametrize("state", list(IconState))
def test_every_state_renders_at_tray_and_file_sizes(state, size):
    img = render(state, size)
    assert img.size == (size, size) and img.mode == "RGBA"


@pytest.mark.parametrize("size", [16, 24, 32])
def test_badges_preserve_logo(size):
    icons = [render(state, size) for state in IconState]
    assert len({icon.tobytes() for icon in icons}) == len(icons)
    assert len({icon.crop((0, 0, size, size // 3)).tobytes() for icon in icons}) == 1


@pytest.mark.parametrize("state, colour", [
    (IconState.IDLE, (96, 199, 255)),
    (IconState.PARTIAL, (255, 205, 66)),
    (IconState.ASLEEP, (225, 218, 254)),
    (IconState.ERROR, (237, 53, 73)),
])
def test_status_colour_only_in_lower_right(state, colour):
    image = render(state, 160)
    assert image.getpixel((52, 50)) == (255, 255, 255, 255)
    assert image.getpixel((112, 126) if state in (IconState.ASLEEP, IconState.ERROR) else (128, 126))[:3] == colour
    assert render(IconState.READY, 160).getpixel((128, 126))[:3] == (5, 5, 6)
