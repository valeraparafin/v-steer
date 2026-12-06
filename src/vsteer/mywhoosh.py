"""Send arrow-key pulses to the foreground MyWhoosh game on Windows."""

from __future__ import annotations

import asyncio
import ctypes
import re
import sys
from collections.abc import Callable
from ctypes import wintypes
from pathlib import PureWindowsPath

from .events import Tap

_GAME_EXE = re.compile(r"MyWhoosh(?:HD|Go)?(?:-Win64-Shipping)?\.exe", re.IGNORECASE)
_QUERY_LIMITED_INFORMATION = 0x1000
_INPUT_KEYBOARD = 1
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_SCANCODE = 0x0008
_ARROW_SCAN_CODES = {Tap.LEFT: 0x4B, Tap.RIGHT: 0x4D}


class _KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("virtual_key", wintypes.WORD), ("scan_code", wintypes.WORD),
        ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra_info", ctypes.c_size_t),
    ]


class _MouseInput(ctypes.Structure):
    _fields_ = [
        ("x", wintypes.LONG), ("y", wintypes.LONG), ("data", wintypes.DWORD),
        ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra_info", ctypes.c_size_t),
    ]


class _InputData(ctypes.Union):
    # MOUSEINPUT gives the Windows INPUT union its required size and alignment.
    _fields_ = [("keyboard", _KeyboardInput), ("mouse", _MouseInput)]


class _Input(ctypes.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("data", _InputData)]


class _WindowsDesktop:
    def __init__(self) -> None:
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        self._user32.GetForegroundWindow.argtypes = []
        self._user32.GetForegroundWindow.restype = wintypes.HWND
        self._user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self._user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        self._user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
        self._user32.SendInput.restype = wintypes.UINT
        self._kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self._kernel32.OpenProcess.restype = wintypes.HANDLE
        self._kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        ]
        self._kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel32.CloseHandle.restype = wintypes.BOOL

    def foreground_window(self) -> int | None:
        return self._user32.GetForegroundWindow()

    def process_name(self, window: int) -> str | None:
        pid = wintypes.DWORD()
        if not self._user32.GetWindowThreadProcessId(window, ctypes.byref(pid)):
            return None
        process = self._kernel32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not process:
            return None
        try:
            path = ctypes.create_unicode_buffer(1024)
            length = wintypes.DWORD(len(path))
            if self._kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(length)):
                return PureWindowsPath(path.value).name
            return None
        finally:
            self._kernel32.CloseHandle(process)

    def arrow(self, direction: Tap, *, release: bool = False) -> bool:
        flags = _KEYEVENTF_SCANCODE | _KEYEVENTF_EXTENDEDKEY
        if release:
            flags |= _KEYEVENTF_KEYUP
        event = _Input(kind=_INPUT_KEYBOARD)
        event.data.keyboard = _KeyboardInput(scan_code=_ARROW_SCAN_CODES[direction], flags=flags)
        return self._user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event)) == 1


class MyWhooshKeyboard:
    def __init__(self, desktop=None) -> None:
        self._desktop = desktop
        if self._desktop is None and sys.platform == "win32":
            self._desktop = _WindowsDesktop()
        self._lock = asyncio.Lock()
        self._last_game_window: int | None = None

    def _is_game_window(self, window: int) -> bool:
        return bool(_GAME_EXE.fullmatch(self._desktop.process_name(window) or ""))

    def _game_window(self) -> int | None:
        if self._desktop is None:
            return None
        window = self._desktop.foreground_window()
        if window and self._is_game_window(window):
            self._last_game_window = window
            return window
        return None

    def active(self) -> bool:
        return self._game_window() is not None

    def available(self) -> bool:
        """Keep the recognized game visible in the tray while its window still exists."""
        if self.active():
            return True
        if self._last_game_window is not None and self._is_game_window(self._last_game_window):
            return True
        self._last_game_window = None
        return False

    async def pulse(self, direction: Tap, pulse_ms: int, *, can_send: Callable[[], bool] | None = None) -> bool | None:
        """Return None for a different app, False for a dropped MyWhoosh press."""
        window = self._game_window()
        if window is None:
            return None
        async with self._lock:
            if can_send is not None and not can_send():
                return False
            if self._desktop.foreground_window() != window or not self._desktop.arrow(direction):
                return False
            try:
                await asyncio.sleep(pulse_ms / 1000)
            finally:
                released = self._desktop.arrow(direction, release=True)
            return released
