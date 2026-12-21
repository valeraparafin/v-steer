"""OpenBikeControl v1 steering over mDNS and TCP (https://openbikecontrol.org/mdns)."""

from __future__ import annotations

import asyncio
import errno
import logging
import socket
import uuid
from collections.abc import Callable
from ipaddress import IPv4Address

from zeroconf import IPVersion, ServiceInfo
from zeroconf.asyncio import AsyncZeroconf

from .events import Tap

log = logging.getLogger("vsteer")

SERVICE_TYPE = "_openbikecontrol._tcp.local."
SERVICE_UUID = "d273f680-d548-419d-b9d1-fa0472345229"
PREFERRED_PORT = 36867
STEER_BUTTONS = {Tap.LEFT: 0x18, Tap.RIGHT: 0x19}
SEND_TIMEOUT_S = 0.5


class MyWhooshNetwork:
    def __init__(self) -> None:
        self.on_connection: Callable[[bool], None] = lambda _connected: None
        self._server: asyncio.Server | None = None
        self._mdns: AsyncZeroconf | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._client: asyncio.Task | None = None
        self._steering = asyncio.Lock()

    @property
    def port(self) -> int:
        if self._server is None or not self._server.sockets:
            return 0
        return int(self._server.sockets[0].getsockname()[1])

    async def start(self, address: str) -> None:
        ip = IPv4Address(address)
        hostname = socket.gethostname().split(".", 1)[0]
        device_id = uuid.uuid5(uuid.NAMESPACE_DNS, hostname.casefold()).hex
        # Match BikeControl's preferred port and publish the bound port if busy.
        for port in range(PREFERRED_PORT, PREFERRED_PORT + 10):
            try:
                self._server = await asyncio.start_server(self._serve_client, str(ip), port)
                break
            except OSError as exc:
                if exc.errno != errno.EADDRINUSE:
                    raise
        else:
            self._server = await asyncio.start_server(self._serve_client, str(ip), 0)
        try:
            info = ServiceInfo(
                SERVICE_TYPE,
                f"V-Steer.{SERVICE_TYPE}",
                addresses=[ip.packed],
                port=self.port,
                properties={
                    "version": "1",
                    "id": device_id,
                    "name": "V-Steer",
                    "service-uuids": SERVICE_UUID,
                    "manufacturer": "V-Steer",
                    "model": "VS200 controller",
                },
                # MyWhoosh on Windows resolves the SRV target via the OS. An
                # mDNS-only alias can be visible to Bonjour but fail that lookup.
                server=f"{hostname}.local.",
            )
            self._mdns = AsyncZeroconf(interfaces=[str(ip)], ip_version=IPVersion.V4Only)
            await self._mdns.async_register_service(info, allow_name_change=True)
            log.info("OpenBikeControl discovery: %s via %s on %s:%d", info.name, info.server, ip, self.port)
        except BaseException:
            await self.stop()
            raise

    async def stop(self) -> None:
        server, self._server = self._server, None
        mdns, self._mdns = self._mdns, None
        if server is not None:
            server.close()
            if self._writer is not None:
                self._writer.close()
            if self._client is not None:
                await self._client
            await server.wait_closed()
        if mdns is not None:
            await mdns.async_close()

    async def _serve_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._server is None or self._writer is not None:
            writer.close()
            return
        # Direct mode is for MyWhoosh on this PC. An unrelated LAN client
        # must not take over the single connection and disable keyboard input.
        peer = writer.get_extra_info("peername")
        local = writer.get_extra_info("sockname")
        if not peer or not local or peer[0] != local[0]:
            writer.close()
            return
        sock = writer.get_extra_info("socket")
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            if hasattr(socket, "TCP_KEEPIDLE"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 15)
            if hasattr(socket, "TCP_KEEPINTVL"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 3)
        except OSError as exc:
            log.debug("Could not configure OpenBikeControl keepalive: %s", exc)
        self._writer = writer
        self._client = asyncio.current_task()
        try:
            log.info("OpenBikeControl client connected")
            self.on_connection(True)
            # App Information is optional in v1. Consume it and haptics while watching for EOF.
            while await reader.read(1024):
                pass
        except OSError:
            pass
        finally:
            writer.close()
            self._writer = None
            self._client = None
            self.on_connection(False)
            log.info("OpenBikeControl client disconnected")

    async def pulse(self, direction: Tap, pulse_ms: int, *, can_send: Callable[[], bool]) -> bool:
        writer = self._writer
        if writer is None:
            return False
        async with self._steering:
            if not can_send() or writer is not self._writer:
                return False
            button = STEER_BUTTONS[direction]
            try:
                if not await self._send(writer, button, pressed=True):
                    return False
                await asyncio.sleep(pulse_ms / 1000)
            finally:
                released = await self._send(writer, button, pressed=False)
            return released

    async def _send(self, writer: asyncio.StreamWriter, button: int, *, pressed: bool) -> bool:
        if writer.is_closing():
            return False
        try:
            writer.write(bytes((0x01, button, int(pressed))))
            await asyncio.wait_for(writer.drain(), SEND_TIMEOUT_S)
        except OSError:
            writer.close()
            return False
        return True
