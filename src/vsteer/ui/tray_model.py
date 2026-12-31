"""What the tray shows, as plain data: icon state, tooltip, status line, notification texts."""

from __future__ import annotations

from collections.abc import Callable

from ..core import Status
from ..vs200 import InputState
from .icon import LOW_BATTERY, IconState

TOOLTIP_MAX = 127  # Windows cuts the tray tooltip (szTip holds 128 characters with the terminator)

MESSAGES = {
    "pick": "Press a button on the VS200 you want to steer with.",
    "picked": "Remote saved.",
    "update": "V-Steer {tag} is out. Download it from the V-Steer menu.",
    "battery": "The steering remote's battery is at {level}%. Charge it soon.",
    "zwift_unavailable": "Zwift link unavailable ({reason}). You can still steer in MyWhoosh.",
    "error": "V-Steer can't steer: {reason}. Open the log from the V-Steer menu.",
}


def _remote_ok(status: Status) -> bool:
    return status.vs200 is InputState.CONNECTED


def icon_state(status: Status, error: str | None) -> IconState:
    if error:
        return IconState.ERROR
    if status.vs200 is InputState.ASLEEP:
        return IconState.ASLEEP
    if not _remote_ok(status):
        return IconState.IDLE
    return IconState.READY if status.steering_game is not None else IconState.PARTIAL


def _remote_label(status: Status, *, menu: bool) -> str:
    if status.vs200 is InputState.ASLEEP:
        return "asleep (press to wake)" if menu else "asleep"
    if not _remote_ok(status):
        return "searching"
    if menu or status.battery is None:
        return "connected"
    return f"{status.battery}%"


def menu_rows(status: Status) -> tuple[str, str, str]:
    game = status.steering_game
    battery = f"Battery: {status.battery}%" if _remote_ok(status) and status.battery is not None else ""
    return f"Remote: {_remote_label(status, menu=True)}", battery, f"Game: {game.value if game else 'waiting'}"


def status_line(status: Status) -> str:
    game = status.steering_game
    return f"Remote {_remote_label(status, menu=False)} · {game.value if game else 'Game waiting'}"


def battery_low(status: Status) -> bool:
    return status.battery is not None and status.battery <= LOW_BATTERY


def tooltip(status: Status, error: str | None) -> str:
    text = f"V-Steer · Error: {error}" if error else f"V-Steer · {status_line(status)}"
    return text if len(text) <= TOOLTIP_MAX else text[:TOOLTIP_MAX - 1] + "…"


class Notifier:
    """Sends each kind of notification at most once per run."""

    def __init__(self, send: Callable[[str], None]) -> None:
        self._send = send
        self._shown: set[str] = set()

    def once(self, kind: str, **fmt) -> bool:
        if kind in self._shown:
            return False
        self._shown.add(kind)
        self._send(MESSAGES[kind].format(**fmt))
        return True

    def rearm(self, *kinds: str) -> None:
        self._shown.difference_update(kinds)
