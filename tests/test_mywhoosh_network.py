import asyncio
import errno
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from vsteer.config import Config
from vsteer.core import Core, SteeringGame
from vsteer.events import Tap
from vsteer.mywhoosh_network import MyWhooshNetwork
from vsteer.zwift.ride import EmulatorState


@pytest.mark.asyncio
@pytest.mark.parametrize("busy", [False, True])
async def test_discovery_uses_pc_hostname_and_bound_port(monkeypatch, busy):
    mdns = SimpleNamespace(async_register_service=AsyncMock(), async_close=AsyncMock())
    monkeypatch.setattr("socket.gethostname", lambda: "cycling-pc")
    monkeypatch.setattr("vsteer.mywhoosh_network.AsyncZeroconf", lambda **_kwargs: mdns)
    port = 36868 if busy else 36867
    server = Mock()
    server.sockets = [Mock(getsockname=lambda: ("127.0.0.1", port))]
    server.wait_closed = AsyncMock()
    bind = AsyncMock(side_effect=[OSError(errno.EADDRINUSE, "busy"), server] if busy else [server])
    monkeypatch.setattr(asyncio, "start_server", bind)
    link = MyWhooshNetwork()
    await link.start("127.0.0.1")
    try:
        assert [call.args[2] for call in bind.await_args_list] == ([36867, 36868] if busy else [36867])
        info = mdns.async_register_service.await_args.args[0]
        assert info.server == "cycling-pc.local."
        assert info.name == "V-Steer._openbikecontrol._tcp.local."
        assert info.parsed_addresses() == ["127.0.0.1"]
        assert info.properties[b"version"] == b"1"
        assert info.properties[b"name"] == b"V-Steer"
        assert info.properties[b"service-uuids"] == b"d273f680-d548-419d-b9d1-fa0472345229"
        assert info.port == port
    finally:
        await link.stop()
    mdns.async_close.assert_awaited_once()


@pytest.mark.asyncio
async def test_connected_mywhoosh_steers_without_a_window_and_yields_to_zwift(monkeypatch):
    mdns = SimpleNamespace(async_register_service=AsyncMock(), async_close=AsyncMock())
    monkeypatch.setattr("vsteer.mywhoosh_network.AsyncZeroconf", lambda **_kwargs: mdns)
    connected = asyncio.Event()
    link = MyWhooshNetwork()
    zwift = SimpleNamespace(pulse=AsyncMock(return_value=True))
    keyboard = SimpleNamespace(pulse=AsyncMock(return_value=None))
    core = Core(Config(swap=True, pulse_ms=1), zwift, mywhoosh=keyboard, mywhoosh_network=link)

    def on_connection(active):
        core.on_mywhoosh_connection(active)
        if active:
            connected.set()
        else:
            connected.clear()

    link.on_connection = on_connection
    await link.start("127.0.0.1")
    advertisement = mdns.async_register_service.await_args.args[0]
    assert advertisement.type == "_openbikecontrol._tcp.local."
    assert advertisement.port == link.port
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", link.port)
        try:
            await asyncio.wait_for(connected.wait(), 1)
            assert core.status.steering_game is SteeringGame.MYWHOOSH
            assert not core.status.mywhoosh_open

            core.on_tap(Tap.RIGHT)
            assert await asyncio.wait_for(reader.readexactly(6), 1) == bytes([1, 0x18, 1, 1, 0x18, 0])
            await core.wait_idle()
            zwift.pulse.assert_not_awaited()
            keyboard.pulse.assert_not_awaited()

            core.on_emulator_state(EmulatorState.READY)
            core.on_tap(Tap.LEFT)
            await core.wait_idle()
            zwift.pulse.assert_awaited_once_with(Tap.RIGHT, 1)

            core.on_emulator_state(EmulatorState.ADVERTISING)
            core.on_tap(Tap.LEFT)
            assert await asyncio.wait_for(reader.readexactly(6), 1) == bytes([1, 0x19, 1, 1, 0x19, 0])
        finally:
            writer.close()
            await writer.wait_closed()
        await link.stop()
        assert core.status.steering_game is None
        core.on_tap(Tap.RIGHT)
        await core.wait_idle()
        keyboard.pulse.assert_awaited_once()
    finally:
        await core.stop()
        await link.stop()


@pytest.mark.asyncio
async def test_remote_lan_client_cannot_claim_local_steering():
    link = MyWhooshNetwork()
    link._server = Mock()
    link.on_connection = Mock()
    writer = Mock()
    writer.get_extra_info.side_effect = {
        "sockname": ("192.0.2.1", 36867), "peername": ("192.0.2.2", 50000),
    }.get
    reader = AsyncMock()
    reader.read.return_value = b""
    await link._serve_client(reader, writer)
    writer.close.assert_called_once()
    link.on_connection.assert_not_called()


@pytest.mark.asyncio
async def test_keepalive_and_reconnect_after_abrupt_disconnect(monkeypatch):
    mdns = SimpleNamespace(async_register_service=AsyncMock(), async_close=AsyncMock())
    monkeypatch.setattr("vsteer.mywhoosh_network.AsyncZeroconf", lambda **_kwargs: mdns)
    link = MyWhooshNetwork()
    changes = asyncio.Queue()
    link.on_connection = changes.put_nowait
    await link.start("127.0.0.1")
    try:
        for _ in range(2):
            reader, writer = await asyncio.open_connection("127.0.0.1", link.port)
            try:
                assert await asyncio.wait_for(changes.get(), 2) is True
                sock = link._writer.get_extra_info("socket")
                assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
                assert await link.pulse(Tap.LEFT, 1, can_send=lambda: True)
                assert await asyncio.wait_for(reader.readexactly(6), 2) == bytes([1, 24, 1, 1, 24, 0])
            finally:
                writer.transport.abort()
            assert await asyncio.wait_for(changes.get(), 2) is False
    finally:
        await link.stop()
