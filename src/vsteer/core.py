"""Routes VS200 taps and keeps the status the UI shows."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum

from .config import Config
from .events import Tap
from .mywhoosh import MyWhooshKeyboard
from .mywhoosh_network import MyWhooshNetwork
from .vs200 import InputState
from .zwift.ride import EmulatorState

log = logging.getLogger("vsteer")


class SteeringGame(Enum):
    ZWIFT = "Zwift"
    MYWHOOSH = "MyWhoosh"


@dataclass(frozen=True)
class Status:
    vs200: InputState = InputState.SEARCHING
    zwift: EmulatorState = EmulatorState.STOPPED
    vs200_address: str = ""
    battery: int | None = None  # the remote's level while connected (#36)
    mywhoosh_open: bool = False
    mywhoosh_connected: bool = False

    @property
    def steering_game(self) -> SteeringGame | None:
        if self.zwift is EmulatorState.READY:
            return SteeringGame.ZWIFT
        if self.mywhoosh_connected or self.mywhoosh_open:
            return SteeringGame.MYWHOOSH
        return None


class Core:
    def __init__(self, cfg: Config, emulator, *, mywhoosh: MyWhooshKeyboard | None = None,
                 mywhoosh_network: MyWhooshNetwork | None = None) -> None:
        self.cfg = cfg
        self.emulator = emulator
        self._mywhoosh = mywhoosh
        self._mywhoosh_network = mywhoosh_network
        self._status = Status(vs200_address=cfg.vs200_address)
        self._listeners: list[Callable[[Status], None]] = []
        self._tasks: set[asyncio.Task] = set()

    @property
    def status(self) -> Status:
        """Read-only: changes go through _update so every listener hears them (#30)."""
        return self._status

    def subscribe(self, listener: Callable[[Status], None]) -> None:
        self._listeners.append(listener)
        listener(self.status)

    def map_tap(self, tap: Tap) -> Tap:
        if not self.cfg.swap:
            return tap
        return Tap.LEFT if tap is Tap.RIGHT else Tap.RIGHT

    def on_tap(self, tap: Tap) -> None:
        task = asyncio.get_running_loop().create_task(self._steer(self.map_tap(tap)))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _steer(self, direction: Tap) -> None:
        if self._mywhoosh_network is not None and self.status.mywhoosh_connected and self._can_steer_mywhoosh():
            delivered = await self._mywhoosh_network.pulse(
                direction, self.cfg.pulse_ms, can_send=self._can_steer_mywhoosh,
            )
            if delivered:
                log.info("steer %s: MyWhoosh over OpenBikeControl", direction.value)
            else:
                log.info("steer %s dropped: the selected game or connection changed", direction.value)
            return
        if self._mywhoosh is not None and self._can_send_mywhoosh_keys():
            delivered = await self._mywhoosh.pulse(
                direction, self.cfg.pulse_ms, can_send=self._can_send_mywhoosh_keys,
            )
            if delivered is not None:
                if delivered:
                    log.info("steer %s: MyWhoosh", direction.value)
                else:
                    log.warning("steer %s dropped: game changed or Windows rejected the key", direction.value)
                return
        if self.emulator is not None and await self.emulator.pulse(direction, self.cfg.pulse_ms):
            log.info("steer %s", direction.value)
        else:
            log.info("steer %s dropped: Zwift is not connected", direction.value)

    async def wait_idle(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks))

    async def stop(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _can_steer_mywhoosh(self) -> bool:
        return self.status.steering_game is not SteeringGame.ZWIFT

    def _can_send_mywhoosh_keys(self) -> bool:
        return self._can_steer_mywhoosh() and not self.status.mywhoosh_connected

    def on_input_state(self, state: InputState) -> None:
        if state is InputState.CONNECTED:
            self._update(vs200=state)
        else:
            self._update(vs200=state, battery=None)

    def on_battery(self, level: int) -> None:
        if not 0 <= level <= 100 or self.status.vs200 is not InputState.CONNECTED:
            return  # a broken read, or a late one after the remote dropped
        if self.emulator is not None:
            self.emulator.set_battery(level)
        self._update(battery=level)

    def set_address(self, address: str) -> None:
        """A new remote: its address is shown at once, and the old one's battery level is dropped."""
        self._update(vs200_address=address, battery=None)

    def on_emulator_state(self, state: EmulatorState) -> None:
        self._update(zwift=state)

    def on_mywhoosh_window(self, is_open: bool) -> None:
        self._update(mywhoosh_open=is_open)

    def on_mywhoosh_connection(self, connected: bool) -> None:
        self._update(mywhoosh_connected=connected)

    def _update(self, **changes) -> None:
        new = replace(self.status, **changes)
        if new != self.status:
            self._status = new
            for listener in self._listeners:
                listener(new)
