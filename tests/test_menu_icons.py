import sys

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows menu")
def test_windows_menu_bitmaps():
    import ctypes as ct
    from ctypes import wintypes as wt

    import pystray
    from pystray._util import win32

    from vsteer.ui.menu_icons import MIIM_BITMAP, StatusIcon, draw_symbol

    get = ct.windll.user32.GetMenuItemInfoW
    get.argtypes = [wt.HMENU, wt.UINT, wt.BOOL, ct.POINTER(win32.MENUITEMINFO)]
    values = [0, 79, 0]
    items = []
    for index, name in enumerate(("remote", "battery", "game")):
        row = pystray.MenuItem(name, None, enabled=True)
        row.status_symbol = lambda i=index, n=name: (n, values[i])
        items.append(row)
    menu = pystray.Menu(*items)
    icon = StatusIcon("test", menu=menu)

    def handles():
        popup = icon._create_menu(menu, [])
        try:
            result = []
            for pos in range(3):
                info = win32.MENUITEMINFO(cbSize=ct.sizeof(win32.MENUITEMINFO), fMask=MIIM_BITMAP | win32.MIIM_STATE)
                assert get(popup, pos, True, ct.byref(info))
                assert not info.fState & win32.MFS_DISABLED
                assert items[pos](icon) is None
                assert info.hbmpItem
                result.append(info.hbmpItem)
            return result
        finally:
            win32.DestroyMenu(popup)

    first = handles()
    values[:2] = [1, 15]
    second = handles()
    assert first[0] != second[0] and first[1] != second[1] and first[2] == second[2]
    assert handles() == second
    for swap, x in [(0, 43), (1, 116)]:
        remote = draw_symbol("remote", swap, 160)
        assert remote.getpixel((x, 62))[3] > 200
        assert remote.getpixel((159-x, 62))[3] == 0
    for charge, rgb in [(15, (221, 73, 60)), (25, (219, 162, 20)), (50, (34, 150, 90))]:
        battery = draw_symbol("battery", charge, 160)
        assert battery.getpixel((25, 80))[:3] == rgb
        assert battery.getpixel((20+charge, 80))[:3] == (224, 227, 231)
