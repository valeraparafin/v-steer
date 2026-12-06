import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vsteer.config import Config
from vsteer.core import Core
from vsteer.events import Tap
from vsteer.session import Events, ReleaseTimer, Session
from vsteer.ui.tray_model import status_line
from vsteer.zwift.ride import EmulatorState


class Desktop:
    def __init__(self):
        self.window = 101
        self.process = "MyWhoosh-Win64-Shipping.exe"
        self.keys = []

    def foreground_window(self):
        return self.window

    def process_name(self, window):
        return self.process if window == 101 else "explorer.exe"

    def arrow(self, direction, *, release=False):
        self.keys.append((direction, release))
        return True


@pytest.mark.asyncio
@pytest.mark.parametrize("process", ["MyWhoosh.exe", "MYWHOOSH-WIN64-SHIPPING.EXE"])
async def test_focused_mywhoosh_gets_one_swapped_arrow_and_zwift_gets_nothing(process):
    from vsteer.mywhoosh import MyWhooshKeyboard

    desktop = Desktop()
    desktop.process = process
    emulator = SimpleNamespace(pulse=AsyncMock(return_value=True))
    core = Core(Config(swap=True, pulse_ms=1), emulator, mywhoosh=MyWhooshKeyboard(desktop))

    core.on_tap(Tap.LEFT)
    await core.wait_idle()

    assert desktop.keys == [(Tap.RIGHT, False), (Tap.RIGHT, True)]
    emulator.pulse.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("process", ["chrome.exe", "MyWhooshMonitor.exe", None])
async def test_other_foreground_apps_get_no_arrows_and_keep_zwift_routing(process):
    from vsteer.mywhoosh import MyWhooshKeyboard

    desktop = Desktop()
    desktop.process = process
    emulator = SimpleNamespace(pulse=AsyncMock(return_value=True))
    core = Core(Config(pulse_ms=1), emulator, mywhoosh=MyWhooshKeyboard(desktop))

    core.on_tap(Tap.LEFT)
    await core.wait_idle()

    assert desktop.keys == []
    emulator.pulse.assert_awaited_once_with(Tap.LEFT, 1)


@pytest.mark.asyncio
async def test_ready_zwift_wins_even_with_mywhoosh_focused_and_releases_priority_on_disconnect():
    from vsteer.mywhoosh import MyWhooshKeyboard

    desktop = Desktop()
    emulator = SimpleNamespace(pulse=AsyncMock(return_value=True))
    core = Core(Config(pulse_ms=1), emulator, mywhoosh=MyWhooshKeyboard(desktop))
    core.on_mywhoosh_window(True)
    core.on_emulator_state(EmulatorState.READY)
    assert status_line(core.status).endswith("Game: Zwift")

    core.on_tap(Tap.LEFT)
    await core.wait_idle()

    assert desktop.keys == []
    emulator.pulse.assert_awaited_once_with(Tap.LEFT, 1)

    core.on_emulator_state(EmulatorState.ADVERTISING)
    assert status_line(core.status).endswith("Game: MyWhoosh")
    core.on_tap(Tap.RIGHT)
    await core.wait_idle()

    assert desktop.keys == [(Tap.RIGHT, False), (Tap.RIGHT, True)]
    emulator.pulse.assert_awaited_once()


@pytest.mark.asyncio
async def test_queued_mywhoosh_tap_does_not_send_an_arrow_after_zwift_becomes_ready():
    from vsteer.mywhoosh import MyWhooshKeyboard

    desktop = Desktop()
    emulator = SimpleNamespace(pulse=AsyncMock(return_value=True))
    core = Core(Config(pulse_ms=50), emulator, mywhoosh=MyWhooshKeyboard(desktop))
    core.on_tap(Tap.LEFT)
    await asyncio.sleep(0)
    core.on_tap(Tap.RIGHT)
    await asyncio.sleep(0)
    core.on_emulator_state(EmulatorState.READY)

    await core.wait_idle()

    assert desktop.keys == [(Tap.LEFT, False), (Tap.LEFT, True)]
    emulator.pulse.assert_not_awaited()


@pytest.mark.asyncio
async def test_session_shows_mywhoosh_in_the_background_until_the_game_closes(tmp_path):
    from vsteer.mywhoosh import MyWhooshKeyboard

    desktop = Desktop()
    keyboard = MyWhooshKeyboard(desktop)
    session = Session(Config(), tmp_path / "v-steer.toml", Events(), mywhoosh=keyboard)
    emulator = SimpleNamespace(pulse=AsyncMock(return_value=False))
    core = Core(Config(pulse_ms=1), emulator, mywhoosh=keyboard)
    statuses = asyncio.Queue()
    core.subscribe(statuses.put_nowait)
    watch = asyncio.create_task(session._watch_mywhoosh(core))
    try:
        assert status_line(await statuses.get()).endswith("Game: waiting")
        assert status_line(await asyncio.wait_for(statuses.get(), 1)).endswith("Game: MyWhoosh")
        desktop.window = 202
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(statuses.get(), 0.5)
        assert status_line(core.status).endswith("Game: MyWhoosh")
        core.on_tap(Tap.LEFT)
        await core.wait_idle()
        assert desktop.keys == []

        desktop.window = 101
        core.on_tap(Tap.RIGHT)
        await core.wait_idle()
        assert desktop.keys == [(Tap.RIGHT, False), (Tap.RIGHT, True)]

        desktop.window = 202
        desktop.process = None
        assert status_line(await asyncio.wait_for(statuses.get(), 1)).endswith("Game: waiting")
    finally:
        watch.cancel()
        await asyncio.gather(watch, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_queued_mywhoosh_press_is_dropped_when_focus_changes():
    from vsteer.mywhoosh import MyWhooshKeyboard

    desktop = Desktop()
    keyboard = MyWhooshKeyboard(desktop)
    first = asyncio.create_task(keyboard.pulse(Tap.LEFT, 20))
    await asyncio.sleep(0)
    second = asyncio.create_task(keyboard.pulse(Tap.RIGHT, 1))
    await asyncio.sleep(0)
    desktop.window = 202

    assert await first is True
    assert await second is False
    assert desktop.keys == [(Tap.LEFT, False), (Tap.LEFT, True)]


@pytest.mark.asyncio
async def test_cancelling_a_pulse_still_releases_the_key():
    from vsteer.mywhoosh import MyWhooshKeyboard

    desktop = Desktop()
    task = asyncio.create_task(MyWhooshKeyboard(desktop).pulse(Tap.LEFT, 200))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert desktop.keys == [(Tap.LEFT, False), (Tap.LEFT, True)]


@pytest.mark.asyncio
async def test_stopping_core_releases_the_current_arrow_and_cancels_the_next_one():
    from vsteer.mywhoosh import MyWhooshKeyboard

    desktop = Desktop()
    core = Core(Config(pulse_ms=200), SimpleNamespace(), mywhoosh=MyWhooshKeyboard(desktop))
    core.on_tap(Tap.LEFT)
    await asyncio.sleep(0)
    core.on_tap(Tap.RIGHT)
    await asyncio.sleep(0)

    await core.stop()

    assert desktop.keys == [(Tap.LEFT, False), (Tap.LEFT, True)]


def test_focused_mywhoosh_keeps_the_remote_through_the_idle_timeout():
    timer = ReleaseTimer(after_s=10)
    state = EmulatorState.ADVERTISING

    assert timer.update(state, 0) is False
    assert timer.update(state, 10, mywhoosh_active=True) is False
    assert timer.update(state, 20) is False
    assert timer.update(state, 30) is True
