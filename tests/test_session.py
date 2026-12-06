import asyncio
import logging
from types import SimpleNamespace
from typing import ClassVar

import pytest

from vsteer import config
from vsteer.config import Config
from vsteer.events import Tap
from vsteer.mywhoosh import MyWhooshKeyboard
from vsteer.session import Events, HintTimer, ReleaseTimer, Session, WakeWatch
from vsteer.update import RELEASES_PAGE
from vsteer.vs200 import InputState
from vsteer.zwift.ride import EmulatorState


class RecordingEvents(Events):
    def __init__(self):
        self.calls = []

    def status(self, s):
        self.calls.append(("status", s))

    def pick_started(self):
        self.calls.append("pick_started")

    def picked(self, address, device):
        self.calls.append(("picked", address, device))

    def update_available(self, tag):
        self.calls.append(("update", tag))

    def zwift_unavailable(self, reason):
        self.calls.append(("zwift_unavailable", reason))

    def fatal(self, reason):
        self.calls.append(("fatal", reason))

    def named(self, name):
        return [c for c in self.calls if c == name or (isinstance(c, tuple) and c[0] == name)]


class FakeEmulator:
    instances: ClassVar[list] = []

    def __init__(self, address, device_name="KICKR BIKE PRO 1337", fail=None):
        self.address, self.device_name = address, device_name
        self.advertised_name = None
        self.bound_port = 36866
        self.state = EmulatorState.STOPPED
        self.on_state_change = None
        self.started = self.stopped = False
        self.fail = fail
        FakeEmulator.instances.append(self)

    async def start(self):
        if self.fail:
            raise self.fail
        self.started = True
        self.advertised_name = self.device_name
        self.state = EmulatorState.ADVERTISING

    async def stop(self):
        self.stopped = True

    async def pulse(self, direction, ms):
        return True

    def set_battery(self, level):
        self.battery = level


class FakeInput:
    instances: ClassVar[list] = []

    def __init__(self, address, on_tap, on_state=None, on_battery=None):
        self.address, self.on_tap, self.on_state, self.on_battery = address, on_tap, on_state, on_battery
        self.cancelled = False
        FakeInput.instances.append(self)

    async def run(self):
        try:
            if self.on_state:
                self.on_state(InputState.SEARCHING)
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


async def until(condition, timeout=1.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not condition():
        if loop.time() > end:
            raise AssertionError("condition not met")
        await asyncio.sleep(0.005)


async def _no_update():
    return None


async def _never_found(address, timeout):
    await asyncio.sleep(timeout)


def _session(tmp_path, cfg=None, *, pick=None, lan="192.168.1.140", events=None, emulator_factory=None,
             check_update=_no_update, find_device=_never_found, mywhoosh=None):
    FakeEmulator.instances, FakeInput.instances = [], []

    async def never_pick(timeout):
        await asyncio.Event().wait()

    events = events or RecordingEvents()
    session = Session(cfg or Config(vs200_address="AA:AA:AA:AA:AA:AA"), tmp_path / "config.toml", events,
                      pick=pick or never_pick, input_factory=FakeInput,
                      emulator_factory=emulator_factory or FakeEmulator, lan=lan, check_update=check_update,
                      find_device=find_device,
                      mywhoosh=mywhoosh or MyWhooshKeyboard(SimpleNamespace(foreground_window=lambda: None)))
    return session, events


def _picks(*addresses):
    queue = list(addresses)

    async def pick(timeout):
        return queue.pop(0)
    return pick


async def test_first_run_reports_pick_and_saves_the_remote(tmp_path):
    session, events = _session(tmp_path, Config(), pick=_picks("A1:A1:A1:A1:A1:A1"))
    task = asyncio.create_task(session.run())
    await until(lambda: FakeInput.instances)
    assert events.calls[0] == "pick_started"
    assert events.named("picked") == [("picked", "A1:A1:A1:A1:A1:A1", "KICKR BIKE PRO 1337")]
    assert config.load(tmp_path / "config.toml").vs200_address == "A1:A1:A1:A1:A1:A1"
    assert FakeInput.instances[0].address == "A1:A1:A1:A1:A1:A1"
    await session.stop()
    assert await task == 0


async def test_no_press_on_first_run_is_fatal(tmp_path):
    session, events = _session(tmp_path, Config(), pick=_picks(None))
    assert await session.run() == 2
    assert events.named("fatal") == [("fatal", "No VS200 was pressed within 2 minutes")]


@pytest.mark.parametrize("lan,reason", [
    ("", "No LAN address found"),
    ("127.0.0.1", "port 36866 in use"),
    ("127.0.0.1", "mDNS cleanup failed"),
])
async def test_mywhoosh_starts_and_steers_when_the_zwift_link_is_unavailable(tmp_path, lan, reason):
    class BrokenEmulator(FakeEmulator):
        async def start(self):
            if reason == "mDNS cleanup failed":
                self.on_state_change(EmulatorState.READY)
            raise OSError(reason)

    arrows = []

    def arrow(direction, *, release=False):
        arrows.append((direction, release))
        return True

    desktop = SimpleNamespace(foreground_window=lambda: 1, process_name=lambda window: "MyWhoosh.exe", arrow=arrow)
    session, events = _session(tmp_path, Config(pulse_ms=1),
                               pick=_picks("A1:A1:A1:A1:A1:A1", "B2:B2:B2:B2:B2:B2"), lan=lan,
                               emulator_factory=BrokenEmulator, mywhoosh=MyWhooshKeyboard(desktop))
    task = asyncio.create_task(session.run())
    try:
        await until(lambda: FakeInput.instances)
        assert events.named("zwift_unavailable") == [("zwift_unavailable", reason)]
        assert events.named("fatal") == []
        await session.pick_another()
        remote = FakeInput.instances[-1]
        assert remote.address == "B2:B2:B2:B2:B2:B2"
        remote.on_state(InputState.CONNECTED)
        remote.on_battery(87)
        remote.on_tap(Tap.RIGHT)
        await until(lambda: len(arrows) == 2)
        assert arrows == [(Tap.RIGHT, False), (Tap.RIGHT, True)]
        assert events.named("status")[-1][1].battery == 87
    finally:
        await session.stop()
    assert await task == 0


async def test_status_reaches_events(tmp_path):
    session, events = _session(tmp_path)
    task = asyncio.create_task(session.run())
    await until(lambda: FakeInput.instances)
    FakeInput.instances[0].on_state(InputState.CONNECTED)
    assert events.named("status")[-1][1].vs200 is InputState.CONNECTED
    await session.stop()
    await task


async def test_stop_ends_run_and_stops_the_emulator(tmp_path):
    session, _ = _session(tmp_path)
    task = asyncio.create_task(session.run())
    await until(lambda: FakeInput.instances)
    await session.stop()
    assert await asyncio.wait_for(task, 1) == 0
    assert FakeEmulator.instances[0].stopped and FakeInput.instances[0].cancelled


async def test_stop_during_a_pick_returns_quickly(tmp_path):
    session, _ = _session(tmp_path, Config())  # first run: the pick waits forever
    task = asyncio.create_task(session.run())
    await asyncio.sleep(0.05)
    await asyncio.wait_for(session.stop(), 1)
    assert await asyncio.wait_for(task, 1) == 0
    assert not FakeEmulator.instances  # never started, nothing to stop


async def test_stop_before_run_makes_run_return_at_once(tmp_path):
    session, _ = _session(tmp_path)
    await session.stop()
    assert await asyncio.wait_for(session.run(), 1) == 0


async def test_pick_another_restarts_the_input_with_the_new_remote(tmp_path):
    session, events = _session(tmp_path, pick=_picks("B2:B2:B2:B2:B2:B2"))
    task = asyncio.create_task(session.run())
    await until(lambda: FakeInput.instances)
    await session.pick_another()
    assert FakeInput.instances[0].cancelled
    assert FakeInput.instances[-1].address == "B2:B2:B2:B2:B2:B2"
    assert events.named("pick_started") and events.named("picked")[-1][1] == "B2:B2:B2:B2:B2:B2"
    assert config.load(tmp_path / "config.toml").vs200_address == "B2:B2:B2:B2:B2:B2"
    await session.stop()
    await task


async def test_pick_another_without_a_press_keeps_the_old_remote(tmp_path):
    session, events = _session(tmp_path, pick=_picks(None))
    task = asyncio.create_task(session.run())
    await until(lambda: FakeInput.instances)
    await session.pick_another()
    assert FakeInput.instances[-1].address == "AA:AA:AA:AA:AA:AA" and len(FakeInput.instances) == 2
    assert not events.named("fatal") and not events.named("picked")
    await session.stop()
    assert await task == 0


async def test_a_second_pick_another_while_picking_is_ignored(tmp_path):
    started = []

    async def slow_pick(timeout):
        started.append(1)
        await asyncio.Event().wait()

    session, _ = _session(tmp_path, pick=slow_pick)
    task = asyncio.create_task(session.run())
    await until(lambda: FakeInput.instances)
    first = asyncio.create_task(session.pick_another())
    await until(lambda: started)
    await asyncio.wait_for(session.pick_another(), 1)  # returns at once, no second scan
    assert len(started) == 1
    await asyncio.wait_for(session.stop(), 1)  # Review Focus 1: quitting during a pick
    assert await asyncio.wait_for(task, 1) == 0
    await asyncio.wait_for(first, 1)


async def test_pick_another_before_the_ride_starts_is_ignored(tmp_path):
    session, events = _session(tmp_path)
    await session.pick_another()
    assert events.calls == []


def test_set_swap_saves_and_applies(tmp_path):
    cfg = Config(vs200_address="AA:AA:AA:AA:AA:AA")
    session, _ = _session(tmp_path, cfg)
    session.set_swap(True)
    assert cfg.swap is True and config.load(tmp_path / "config.toml").swap is True


def test_set_swap_survives_a_read_only_config(tmp_path, monkeypatch, caplog):
    cfg = Config(vs200_address="AA:AA:AA:AA:AA:AA")
    session, _ = _session(tmp_path, cfg)

    def locked(cfg, path):
        raise PermissionError("read-only")

    monkeypatch.setattr(config, "save", locked)
    with caplog.at_level(logging.WARNING, logger="vsteer"):
        session.set_swap(True)
    assert cfg.swap is True and "read-only" in caplog.text


async def test_a_newer_release_reaches_events(tmp_path, caplog):
    async def newer():
        return "v0.2.1"

    session, events = _session(tmp_path, check_update=newer)
    with caplog.at_level(logging.INFO, logger="vsteer"):
        task = asyncio.create_task(session.run())
        await until(lambda: events.named("update"))
    assert events.named("update") == [("update", "v0.2.1")]
    assert "v0.2.1" in caplog.text and RELEASES_PAGE in caplog.text
    await session.stop()
    await task


async def test_no_update_check_when_turned_off(tmp_path):
    asked = []

    async def check():
        asked.append(1)
        return "v9.9.9"

    session, events = _session(tmp_path, Config(vs200_address="AA:AA:AA:AA:AA:AA", check_updates=False),
                               check_update=check)
    task = asyncio.create_task(session.run())
    await until(lambda: FakeInput.instances)
    await asyncio.sleep(0.02)
    assert not asked and not events.named("update")
    await session.stop()
    await task


async def test_a_crash_in_the_input_ends_run_with_the_error(tmp_path):
    class Broken(FakeInput):
        async def run(self):
            raise RuntimeError("bluetooth stack exploded")

    session, _ = _session(tmp_path)
    session._input_factory = Broken
    with pytest.raises(RuntimeError, match="exploded"):
        await asyncio.wait_for(session.run(), 1)
    assert FakeEmulator.instances[0].stopped


# Moved from test_app.py with the code they test.

def test_hint_counts_from_when_zwift_went_away():
    """#9: the firewall hint waits 60 s of no Zwift, measured from the disconnect, not from app start."""
    t = HintTimer(after_s=60)
    assert not t.update(EmulatorState.ADVERTISING, 0)
    assert not t.update(EmulatorState.ADVERTISING, 59)
    assert t.update(EmulatorState.ADVERTISING, 60)
    assert not t.update(EmulatorState.ADVERTISING, 61)  # once per wait
    assert not t.update(EmulatorState.READY, 70)
    assert not t.update(EmulatorState.ADVERTISING, 100)  # Zwift closed at 100 s
    assert not t.update(EmulatorState.ADVERTISING, 104)  # was: hinted here, 4 s after the close
    assert t.update(EmulatorState.ADVERTISING, 160)


def test_hint_knows_zwift_had_been_connected():
    """Review of #9: after a Zwift restart the hint is about re-pairing, not the firewall."""
    t = HintTimer(after_s=60)
    t.update(EmulatorState.ADVERTISING, 0)
    assert t.was_connected is False
    t.update(EmulatorState.READY, 10)
    t.update(EmulatorState.ADVERTISING, 20)
    assert t.was_connected is True


async def test_nothing_is_announced_when_up_to_date(tmp_path, caplog):
    session, events = _session(tmp_path)
    with caplog.at_level(logging.INFO, logger="vsteer"):
        task = asyncio.create_task(session.run())
        await until(lambda: FakeInput.instances)
        await asyncio.sleep(0.02)
    assert "New version" not in caplog.text and not events.named("update")
    await session.stop()
    await task


async def test_first_run_names_the_device_zwift_will_list(tmp_path):
    """Review: with the mDNS name taken, Zwift lists 'KICKR BIKE PRO 1337 2'; the picked
    notification must name that, not the configured name."""
    class Renamed(FakeEmulator):
        async def start(self):
            await super().start()
            self.advertised_name = f"{self.device_name} 2"

    session, events = _session(tmp_path, Config(), pick=_picks("A1:A1:A1:A1:A1:A1"), emulator_factory=Renamed)
    task = asyncio.create_task(session.run())
    await until(lambda: FakeInput.instances)
    assert events.named("picked") == [("picked", "A1:A1:A1:A1:A1:A1", "KICKR BIKE PRO 1337 2")]
    await session.stop()
    await task


def test_release_timer_fires_once_after_ten_minutes_away():
    """#2: the remote is let go after 10 min without Zwift, once per away period."""
    t = ReleaseTimer(after_s=600)
    assert not t.update(EmulatorState.ADVERTISING, 0)
    assert not t.update(EmulatorState.ADVERTISING, 599)
    assert t.update(EmulatorState.ADVERTISING, 600)
    assert not t.update(EmulatorState.ADVERTISING, 700)


def test_release_timer_restarts_when_zwift_comes_back():
    t = ReleaseTimer(after_s=600)
    t.update(EmulatorState.ADVERTISING, 0)
    assert not t.update(EmulatorState.READY, 500)
    assert not t.update(EmulatorState.ADVERTISING, 550)
    assert not t.update(EmulatorState.ADVERTISING, 1100)
    assert t.update(EmulatorState.STOPPED, 1150)  # STOPPED counts as away


def _quick_release(session):
    session.release_after_s, session.release_check_s = 0.05, 0.01
    session.asleep_after_s, session.wake_pause_s, session.wake_scan_s = 0.05, 0.005, 0.005
    return session


async def test_the_remote_is_released_when_zwift_stays_away(tmp_path, caplog):
    caplog.set_level(logging.INFO, "vsteer")
    session, events = _session(tmp_path)
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released)
    assert FakeInput.instances[0].cancelled
    assert events.named("status")[-1][1].vs200 is InputState.ASLEEP
    assert "so the remote can sleep" in caplog.text
    await session.stop()
    await task


async def test_the_remote_is_searched_again_when_zwift_connects(tmp_path):
    session, _ = _session(tmp_path)
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released)
    FakeEmulator.instances[0].state = EmulatorState.READY
    await until(lambda: len(FakeInput.instances) == 2 and not session.released)
    assert not FakeInput.instances[1].cancelled
    await session.stop()
    await task


async def test_the_remote_is_kept_while_zwift_is_connected(tmp_path):
    def connected_emulator(*a, **kw):
        emulator = FakeEmulator(*a, **kw)
        emulator.start = lambda: _set_ready(emulator)
        return emulator

    session, _ = _session(tmp_path, emulator_factory=connected_emulator)
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: FakeInput.instances)
    await asyncio.sleep(0.2)
    assert not session.released and not FakeInput.instances[0].cancelled
    await session.stop()
    await task


async def _set_ready(emulator):
    emulator.started, emulator.advertised_name = True, emulator.device_name
    emulator.state = EmulatorState.READY


async def test_zwift_connecting_right_after_a_release_starts_the_input(tmp_path):
    """Review Focus: Zwift pairs while the release waits for the input to stop."""
    class ConnectsOnCancel(FakeInput):
        async def run(self):
            try:
                await super().run()
            finally:
                if len(FakeInput.instances) == 1:
                    FakeEmulator.instances[0].state = EmulatorState.READY

    session, _ = _session(tmp_path)
    session._input_factory = ConnectsOnCancel
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: len(FakeInput.instances) == 2)
    await asyncio.sleep(0.1)
    assert not session.released and not FakeInput.instances[1].cancelled
    await session.stop()
    await task


async def test_pick_another_while_released_searches_the_new_remote(tmp_path):
    session, _ = _session(tmp_path, pick=_picks("B2:B2:B2:B2:B2:B2"))
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released)
    await session.pick_another()
    assert not session.released
    assert FakeInput.instances[-1].address == "B2:B2:B2:B2:B2:B2" and not FakeInput.instances[-1].cancelled
    await session.stop()
    await task


async def test_stop_while_released_returns(tmp_path):
    session, _ = _session(tmp_path)
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released)
    await asyncio.wait_for(session.stop(), 1)
    assert await asyncio.wait_for(task, 1) == 0


async def test_a_pick_during_the_release_keeps_one_running_input(tmp_path):
    """Review of #35: a pick that starts while the release waits for the input to stop wins."""
    gate = asyncio.Event()

    class SlowToStop(FakeInput):
        async def run(self):
            try:
                await super().run()
            finally:
                if len(FakeInput.instances) == 1:
                    await gate.wait()

    session, _ = _session(tmp_path, pick=_picks("B2:B2:B2:B2:B2:B2"))
    session._input_factory = SlowToStop
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: FakeInput.instances and FakeInput.instances[0].cancelled)
    pick = asyncio.create_task(session.pick_another())
    await asyncio.sleep(0.02)
    gate.set()
    await pick
    await asyncio.sleep(0.03)
    assert not session.released
    FakeEmulator.instances[0].state = EmulatorState.READY
    await asyncio.sleep(0.05)
    running = [i for i in FakeInput.instances if not i.cancelled]
    assert [i.address for i in running] == ["B2:B2:B2:B2:B2:B2"]
    await session.stop()
    await task


async def test_the_input_reports_the_battery_to_the_emulator(tmp_path):
    """#36: the remote's level reaches the Zwift link through Core."""
    session, events = _session(tmp_path)
    task = asyncio.create_task(session.run())
    await until(lambda: FakeInput.instances)
    FakeInput.instances[0].on_state(InputState.CONNECTED)
    FakeInput.instances[0].on_battery(25)
    assert events.named("status")[-1][1].battery == 25
    await session.stop()
    await task


def test_wake_watch_waits_for_sleep_first():
    """#39: a remote still advertising after the release is not 'woken'; it must sleep first."""
    w = WakeWatch(asleep_after_s=30)
    assert not w.update(True, 0)
    assert not w.update(True, 100)
    assert not w.update(True, 1000)
    assert not w.asleep


def test_wake_watch_ignores_a_short_gap():
    w = WakeWatch(asleep_after_s=30)
    w.update(True, 0)
    w.update(False, 10)
    w.update(False, 29)
    assert not w.asleep
    assert not w.update(True, 35)


def test_wake_watch_fires_once_after_sleep():
    w = WakeWatch(asleep_after_s=30)
    w.update(True, 0)
    w.update(False, 10)
    w.update(False, 41)
    assert w.asleep
    assert w.update(True, 50)
    assert not w.update(True, 55)


def _sightings(*seen):
    """A find_device that reports the remote per `seen`, then keeps the last answer."""
    answers, calls = list(seen), []

    async def find(address, timeout):
        calls.append(address)
        await asyncio.sleep(timeout)
        found = answers.pop(0) if len(answers) > 1 else answers[0]
        return object() if found else None
    find.calls = calls
    return find


async def test_a_woken_remote_reconnects_without_zwift(tmp_path, caplog):
    """#39: a button press on the sleeping remote connects it, Zwift or not."""
    caplog.set_level(logging.INFO, "vsteer")
    remote = {"visible": True}

    async def find(address, timeout):
        await asyncio.sleep(timeout)
        return object() if remote["visible"] else None

    session, _ = _session(tmp_path, find_device=find)
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released)
    remote["visible"] = False  # it fell asleep
    await asyncio.sleep(0.2)
    assert session.released
    remote["visible"] = True  # a button woke it
    await until(lambda: not session.released and len(FakeInput.instances) == 2)
    assert not FakeInput.instances[1].cancelled
    assert "woken by a button press" in caplog.text
    await session.stop()
    await task


async def test_a_remote_that_never_sleeps_is_not_reconnected(tmp_path):
    session, _ = _session(tmp_path, find_device=_sightings(True))
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released)
    await asyncio.sleep(0.3)
    assert session.released and len(FakeInput.instances) == 1
    await session.stop()
    await task


async def test_zwift_connecting_stops_the_wake_watch(tmp_path):
    find = _sightings(False)
    session, _ = _session(tmp_path, find_device=find)
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released and find.calls)
    FakeEmulator.instances[0].state = EmulatorState.READY
    await until(lambda: not session.released)
    calls = len(find.calls)
    await asyncio.sleep(0.1)
    assert len(find.calls) == calls
    assert len([i for i in FakeInput.instances if not i.cancelled]) == 1
    await session.stop()
    await task


async def test_pick_another_stops_the_wake_watch(tmp_path):
    started = asyncio.Event()

    async def slow_pick(timeout):
        started.set()
        await asyncio.Event().wait()

    find = _sightings(False)
    session, _ = _session(tmp_path, pick=slow_pick, find_device=find)
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released and find.calls)
    pick = asyncio.create_task(session.pick_another())
    await started.wait()
    calls = len(find.calls)
    await asyncio.sleep(0.1)
    assert len(find.calls) == calls
    await asyncio.wait_for(session.stop(), 1)
    assert await asyncio.wait_for(task, 1) == 0
    await asyncio.wait_for(pick, 1)


async def test_stop_during_the_wake_watch_returns(tmp_path):
    async def blocked(address, timeout):
        await asyncio.Event().wait()

    session, _ = _session(tmp_path, find_device=blocked)
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released)
    await asyncio.wait_for(session.stop(), 1)
    assert await asyncio.wait_for(task, 1) == 0


async def test_a_woken_remote_is_released_again_without_zwift(tmp_path):
    """Review of #40: a wake press without a ride must not keep the remote awake for good."""
    remote = {"visible": True}

    async def find(address, timeout):
        await asyncio.sleep(timeout)
        return object() if remote["visible"] else None

    session, _ = _session(tmp_path, find_device=find)
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released)
    remote["visible"] = False
    await asyncio.sleep(0.2)
    remote["visible"] = True
    await until(lambda: len(FakeInput.instances) == 2)
    await until(lambda: session.released and FakeInput.instances[1].cancelled)
    await session.stop()
    await task


async def test_scan_errors_do_not_count_as_sleep(tmp_path):
    """Review of #40: Bluetooth off for a while is not the remote falling asleep."""
    radio = {"on": False}

    async def find(address, timeout):
        await asyncio.sleep(timeout)
        if not radio["on"]:
            raise OSError("Bluetooth is off")
        return object()  # still awake and advertising

    session, _ = _session(tmp_path, find_device=find)
    task = asyncio.create_task(_quick_release(session).run())
    await until(lambda: session.released)
    await asyncio.sleep(0.2)
    radio["on"] = True
    await asyncio.sleep(0.2)
    assert session.released and len(FakeInput.instances) == 1
    await session.stop()
    await task


async def test_pick_another_announces_the_new_address(tmp_path):
    session, events = _session(tmp_path, pick=_picks("B2:B2:B2:B2:B2:B2"))
    task = asyncio.create_task(session.run())
    await until(lambda: FakeInput.instances)
    await session.pick_another()
    assert events.named("status")[-1][1].vs200_address == "B2:B2:B2:B2:B2:B2"
    await session.stop()
    await task
