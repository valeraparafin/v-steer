"""Small status bitmaps for pystray's native Windows popup menu."""
from __future__ import annotations

import ctypes as ct
import logging
import struct
import threading
import weakref
from ctypes import wintypes as wt

import pystray
from PIL import Image, ImageDraw

log = logging.getLogger(__name__)
MIIM_BITMAP = 0x80


def draw_symbol(kind: str, value: int, size: int) -> Image.Image:
    image = Image.new("RGBA", (160, 160))
    pen = ImageDraw.Draw(image)
    ink = "#646C77"
    if kind == "remote":
        pen.rounded_rectangle((0, 30, 159, 129), 23, outline=ink, width=12)
        pen.rectangle((75, 40, 84, 119), fill=ink)
        for x in (43, 116):
            pen.rectangle((x-20, 74, x+20, 85), fill=ink)
        x = 116 if value else 43
        pen.rectangle((x-6, 59, x+5, 100), fill=ink)
    elif kind == "battery":
        pen.rounded_rectangle((0, 35, 140, 125), 16, outline=ink, width=12)
        pen.rounded_rectangle((144, 61, 159, 99), 5, fill=ink)
        pen.rectangle((20, 55, 119, 105), fill="#E0E3E7")
        if value:
            colour = "#22965A" if value >= 50 else "#DBA214" if value >= 25 else "#DD493C"
            pen.rectangle((20, 55, 19 + value, 105), fill=colour)
    elif kind == "game":
        pen.rounded_rectangle((0, 19, 159, 117), 17, outline=ink, width=13)
        pen.line([(80, 116), (80, 138)], fill=ink, width=14)
        pen.line([(42, 139), (118, 139)], fill=ink, width=14)
        pen.polygon([(49, 41), (49, 94), (76, 77), (91, 89), (115, 68),
                     (100, 68), (106, 45), (77, 64)], fill="#EE922C")
    return image.resize((size, size), Image.Resampling.LANCZOS)


def _bitmap(image: Image.Image) -> int:
    # Top-down 32-bit DIB with premultiplied alpha for the Windows menu compositor.
    width, height = image.size
    pixels = image.convert("RGBa").tobytes("raw", "BGRa")
    header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, len(pixels), 0, 0, 0, 0)
    create = ct.windll.gdi32.CreateDIBSection
    create.argtypes = [wt.HDC, ct.c_void_p, wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD]
    create.restype = wt.HBITMAP
    bits = ct.c_void_p()
    handle = create(None, header, 0, ct.byref(bits), None, 0)
    if not handle:
        raise ct.WinError()
    ct.memmove(bits, pixels, len(pixels))
    return handle


def _release(handles):
    for handle in handles.values():
        ct.windll.gdi32.DeleteObject(wt.HBITMAP(handle))


class StatusIcon(pystray.Icon):
    """Keep the HBITMAPs alive across native menu rebuilds, including open popups."""

    def __init__(self, *args, **kwargs):
        self._bitmaps = {}
        self._bitmap_lock = threading.Lock()
        weakref.finalize(self, _release, self._bitmaps)
        super().__init__(*args, **kwargs)

    def _create_menu_item(self, descriptor, callbacks):
        info = super()._create_menu_item(descriptor, callbacks)
        symbol = getattr(descriptor, "status_symbol", None)
        if symbol is None:
            return info
        try:
            spec = symbol()
            if spec is None:
                return info
            kind, value = spec
            size = max(16, ct.windll.user32.GetSystemMetrics(49))  # SM_CXSMICON
            key = kind, value, size
            with self._bitmap_lock:
                if key not in self._bitmaps:
                    self._bitmaps[key] = _bitmap(draw_symbol(*key))
                info.hbmpItem = self._bitmaps[key]
                info.fMask |= MIIM_BITMAP
        except Exception:
            log.warning("Menu symbol unavailable", exc_info=True)
        return info
