import pytest

from vsteer.core import Status
from vsteer.ui.icon import IconState
from vsteer.ui.tray_model import (
    MESSAGES,
    TOOLTIP_MAX,
    Notifier,
    battery_low,
    icon_state,
    menu_rows,
    status_line,
    tooltip,
)
from vsteer.vs200 import InputState
from vsteer.zwift.ride import EmulatorState


@pytest.mark.parametrize("vs200,zwift,expected", [
    (InputState.CONNECTED, EmulatorState.READY, IconState.READY),
    (InputState.CONNECTED, EmulatorState.ADVERTISING, IconState.PARTIAL),
    (InputState.SEARCHING, EmulatorState.READY, IconState.IDLE),
    (InputState.CONNECTED, EmulatorState.CONNECTED, IconState.PARTIAL),  # TCP open, not subscribed
    (InputState.SEARCHING, EmulatorState.ADVERTISING, IconState.IDLE),
    (InputState.ASLEEP, EmulatorState.READY, IconState.ASLEEP),
    (InputState.SEARCHING, EmulatorState.STOPPED, IconState.IDLE),
])
def test_icon_state(vs200, zwift, expected):
    assert icon_state(Status(vs200, zwift), None) is expected


def test_an_error_overrides_everything():
    assert icon_state(Status(InputState.CONNECTED, EmulatorState.READY), "no LAN") is IconState.ERROR


def test_tooltip_and_status_line():
    s = Status(InputState.CONNECTED, EmulatorState.ADVERTISING)
    assert status_line(s) == "Remote connected · Game waiting"
    assert status_line(Status(InputState.SEARCHING, EmulatorState.READY)) == "Remote searching · Zwift"
    assert tooltip(s, None) == "V-Steer · Remote connected · Game waiting"
    assert tooltip(s, "Config error") == "V-Steer · Error: Config error"


def test_open_mywhoosh_is_shown_while_zwift_is_handshaking():
    status = Status(InputState.CONNECTED, EmulatorState.CONNECTED, mywhoosh_open=True)
    assert status_line(status) == "Remote connected · MyWhoosh"
    assert icon_state(status, None) is IconState.READY


def test_a_long_error_fits_the_windows_tooltip():
    text = tooltip(Status(), "x" * 500)
    assert len(text) <= 127 and text.endswith("…")


def test_the_messages_are_the_spec_wording():
    assert MESSAGES["pick"] == "Press a button on the VS200 you want to steer with."
    assert MESSAGES["picked"] == "Remote saved."
    assert MESSAGES["error"].format(reason="No LAN address found") == (
        "V-Steer can't steer: No LAN address found. Open the log from the V-Steer menu.")


def test_each_notification_shows_once_per_run():
    sent = []
    n = Notifier(sent.append)
    assert n.once("update", tag="v0.2.1") and not n.once("update", tag="v0.2.1")
    assert sent == ["V-Steer v0.2.1 is out. Download it from the V-Steer menu."]


def test_pick_another_remote_rearms_pick_and_picked():
    sent = []
    n = Notifier(sent.append)
    n.once("pick")
    n.once("picked", device="KICKR BIKE PRO 1337")
    n.rearm("pick", "picked")
    assert n.once("pick") and len(sent) == 3
    assert not n.once("pick")


def test_asleep_status_line():
    """#2: a released remote is shown as sleeping, not as lost."""
    s = Status(vs200=InputState.ASLEEP, zwift=EmulatorState.ADVERTISING)
    assert status_line(s) == "Remote asleep · Game waiting"
    assert icon_state(s, None) is IconState.ASLEEP


def test_asleep_tooltip_fits():
    s = Status(vs200=InputState.ASLEEP, zwift=EmulatorState.ADVERTISING)
    assert len(tooltip(s, None)) <= TOOLTIP_MAX


def test_status_line_shows_the_battery():
    s = Status(vs200=InputState.CONNECTED, zwift=EmulatorState.READY, battery=25)
    assert status_line(s) == "Remote 25% · Zwift"
    assert status_line(Status(vs200=InputState.CONNECTED, zwift=EmulatorState.READY)) == (
        "Remote connected · Zwift")


def test_battery_low_threshold():
    assert battery_low(Status(vs200=InputState.CONNECTED, battery=15))
    assert not battery_low(Status(vs200=InputState.CONNECTED, battery=16))
    assert not battery_low(Status(vs200=InputState.CONNECTED))

@pytest.mark.parametrize("level", [None, 0, 1, 79, 100])
def test_menu_battery(level):
    status = Status(InputState.CONNECTED, battery=level)
    label = "" if level is None else f"Battery: {level}%"
    assert menu_rows(status) == ("Remote: connected", label, "Game: waiting")


def test_disconnected_hides_old_charge():
    for state in (InputState.ASLEEP, InputState.SEARCHING):
        status = Status(state, battery=79)
        assert not menu_rows(status)[1]
        assert "%" not in tooltip(status, None)
