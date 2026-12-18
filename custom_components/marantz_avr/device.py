"""Home Assistant side wrapper around the protocol client."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from datetime import timedelta
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import (
    CONF_INPUT_SOUND_MODES,
    CONF_MODEL,
    CONF_SIGNAL_POLL,
    CONF_SOURCE_NAMES,
    CONF_SOURCES,
    DOMAIN,
    INFO_POLL_INTERVAL,
    INFO_QUERIES,
    PROFILE_ORIGINAL,
)
from .entity_defs import SettingDef, all_queries, slugify_key
from .profiles import Profile
from .protocol import MULTI_RESPONSE_QUERIES, MarantzClient, MarantzError, Update
from .sound_modes import DETAIL_BY_LABEL, MAX_STEPS, category_from_mode, detail_label

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
# Keys whose presence is persisted so entities exist even if the receiver
# can't be queried at startup.
_PERSISTED_PREFIXES = ("SSFUN:", "SSSOD:")
# Persisted (not a receiver key): the FY21 sound mode button last picked,
# per input (stored as "_sound_category:<input>").
_CATEGORY_KEY = SOUND_CATEGORY_KEY = "_sound_category"
# Wait after an input change (or power on) before applying its button, so
# the receiver has finished switching (it re-sends mode and levels).
INPUT_MODE_DELAY = 3.0
# How long to wait for the reported mode to change after one MSRIGHT.
_STEP_TIMEOUT = 3.0


class MarantzDevice:
    """Owns the client, the persisted capabilities and dispatching."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: MarantzClient,
        profile: Profile,
    ) -> None:
        """Initialize."""
        self.hass = hass
        self.entry = entry
        self.client = client
        self.profile = profile
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self.known_keys: set[str] = set()
        self._persisted: dict[str, str] = {}
        self._key_listeners: dict[str, list[Callable[[], None]]] = {}
        self._availability_listeners: list[Callable[[], None]] = []
        self._new_key_listeners: list[Callable[[set[str]], None]] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self._initial_refresh = asyncio.Event()
        self._refresh_task: asyncio.Task[None] | None = None
        self._info_unsub: CALLBACK_TYPE | None = None
        self._full_refresh_unsub: CALLBACK_TYPE | None = None
        self._input_mode_unsub: CALLBACK_TYPE | None = None
        self._input: str | None = None
        self._main_power: str | None = None
        self._ms_changed = asyncio.Event()

    # -- lifecycle ----------------------------------------------------------

    async def async_load(self) -> None:
        """Load persisted capabilities."""
        data = await self._store.async_load() or {}
        self.known_keys = set(data.get("known_keys", []))
        self._persisted = dict(data.get("persisted", {}))
        for key, value in self._persisted.items():
            if not key.startswith("_"):
                self.client.state.setdefault(key, value)

    async def async_start(self) -> None:
        """Connect and run the initial refresh."""
        self._unsubs.append(self.client.add_update_callback(self._handle_updates))
        self._unsubs.append(
            self.client.add_connection_callback(self._handle_connection)
        )
        self._unsubs.append(self.client.add_connect_handler(self._on_connect))
        first_run = not self.known_keys
        await self.client.start()
        if first_run:
            # Nothing cached yet: wait for the refresh so that every supported
            # setting gets an entity right away.  Afterwards the cache is used
            # and the refresh completes in the background.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._initial_refresh.wait(), 120)
        if self.signal_poll_enabled:
            self._unsubs.append(
                async_track_time_interval(
                    self.hass,
                    self._poll_info,
                    timedelta(seconds=INFO_POLL_INTERVAL),
                    cancel_on_shutdown=True,
                )
            )

    async def async_stop(self) -> None:
        """Disconnect."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        for attr in ("_info_unsub", "_full_refresh_unsub", "_input_mode_unsub"):
            if (unsub := getattr(self, attr)) is not None:
                unsub()
                setattr(self, attr, None)
        if self._refresh_task is not None:
            self._refresh_task.cancel()
        await self.client.stop()
        await self._async_save()

    @property
    def signal_poll_enabled(self) -> bool:
        """Return True if signal info is polled every 60 s while on."""
        if not self.profile.info_poll_optional:
            return True
        return bool(self.entry.options.get(CONF_SIGNAL_POLL, True))

    # -- state helpers ------------------------------------------------------

    @property
    def available(self) -> bool:
        """Return if the receiver is reachable."""
        return self.client.connected

    def get(self, key: str) -> str | None:
        """Return a raw state value."""
        return self.client.state.get(key)

    @property
    def model(self) -> str | None:
        """Return the model name (e.g. ``CINEMA 40``)."""
        model = self.get("SYMO") or self.entry.data.get(CONF_MODEL)
        if not model:
            return None
        # SYMO includes the region suffix, e.g. "CINEMA 40USA".
        for suffix in ("USA", "EUR", "JPN", "CHN", "AUS", "UK", "E2", "E3"):
            if model.endswith(suffix):
                return model[: -len(suffix)].strip()
        return model

    @property
    def friendly_name(self) -> str | None:
        """Return the friendly name configured on the receiver."""
        return self.get("NSFRN")

    @property
    def firmware(self) -> str | None:
        """Return the firmware version."""
        return self.get("SSINFFRMAVR")

    # -- sources ------------------------------------------------------------

    def source_name(self, code: str) -> str:
        """Return the display name for a source code.

        A name set in the options wins; then the name the receiver reports
        (network only); then the default.
        """
        code = self.profile.source_aliases.get(code, code)
        if override := (self.entry.options.get(CONF_SOURCE_NAMES) or {}).get(code):
            return str(override)
        if self.profile.receiver_source_names and (name := self.get(f"SSFUN:{code}")):
            return name
        return self.profile.sources.get(code, code)

    def default_sources(self) -> list[str]:
        """Return the source codes enabled by default."""
        sources = self.profile.sources
        hidden = self.profile.hidden_sources
        if self.profile.receiver_source_names and any(
            key.startswith("SSSOD:") for key in self.client.state
        ):
            return [
                code
                for code in sources
                if self.get(f"SSSOD:{code}") in (None, "USE")
                and (code not in hidden or self.get(f"SSSOD:{code}"))
            ]
        if self.profile.key == PROFILE_ORIGINAL and self.model == "AV 10":
            return list(sources)
        return [code for code in sources if code not in hidden]

    def enabled_sources(self) -> list[str]:
        """Return the source codes selected by the user (or the defaults)."""
        selected = self.entry.options.get(CONF_SOURCES)
        if selected:
            return [code for code in self.profile.sources if code in selected]
        return self.default_sources()

    # -- sound modes ----------------------------------------------------------

    @property
    def sound_category(self) -> str | None:
        """Return the active app button (Movie, Music, Game or Pure).

        The serial protocol reports the active mode, never the button (an
        SR6015 doesn't even echo MSMOVIE).  The receiver keeps a button per
        input, so this is the button last picked here for the current
        input, or None if none was picked for it yet.  Direct and Pure
        Direct are reported, so Pure is always known.
        """
        raw = self.get("MS")
        if category := category_from_mode(raw):
            return category
        last = self._persisted.get(self._category_key())
        if last == "Pure":
            # Pure is only Direct or Pure Direct; anything else means a change.
            return None
        return last

    async def async_select_sound_category(self, category: str) -> None:
        """Select an app button (FY21)."""
        command = (self.profile.sound_modes or {})[category]
        self._remember_category(category)
        await self.async_send(command)

    def _category_key(self) -> str:
        """Return the persisted key of the button for the current input."""
        return f"{_CATEGORY_KEY}:{self.get('SI') or ''}"

    @callback
    def _remember_category(self, category: str) -> None:
        key = self._category_key()
        if self._persisted.get(key) == category:
            return
        self._persisted[key] = category
        self._schedule_save()
        for listener in list(self._key_listeners.get(SOUND_CATEGORY_KEY, ())):
            listener()

    async def async_select_sound_detail(self, label: str) -> None:
        """Select a mode inside the current button, stepping if needed."""
        mode = DETAIL_BY_LABEL[label]
        if mode.command is not None:
            await self.async_send(mode.command)
            return
        start = self.get("MS")
        for _ in range(MAX_STEPS):
            self._ms_changed.clear()
            await self.async_send("MSRIGHT")
            try:
                await asyncio.wait_for(self._ms_changed.wait(), _STEP_TIMEOUT)
            except TimeoutError:
                break  # the mode did not change: nothing else to step to
            raw = self.get("MS")
            if detail_label(raw) == label:
                return
            if raw == start:
                break  # back where we started
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="sound_mode_unavailable",
            translation_placeholders={"mode": label},
        )

    # -- commands -----------------------------------------------------------

    async def async_send(self, *commands: str) -> None:
        """Send commands, raising if the receiver isn't connected."""
        if not self.client.connected:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_connected"
            )
        await self.client.send(*commands)

    # -- subscriptions ------------------------------------------------------

    @callback
    def subscribe(
        self, keys: tuple[str, ...] | list[str], listener: Callable[[], None]
    ) -> CALLBACK_TYPE:
        """Call ``listener`` when any of ``keys`` changes."""
        for key in keys:
            self._key_listeners.setdefault(key, []).append(listener)

        @callback
        def _unsub() -> None:
            for key in keys:
                with contextlib.suppress(ValueError, KeyError):
                    self._key_listeners[key].remove(listener)

        return _unsub

    @callback
    def subscribe_availability(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call ``listener`` when the connection state changes."""
        self._availability_listeners.append(listener)
        return lambda: self._availability_listeners.remove(listener)

    @callback
    def subscribe_new_keys(self, listener: Callable[[set[str]], None]) -> CALLBACK_TYPE:
        """Call ``listener`` with keys seen for the first time."""
        self._new_key_listeners.append(listener)
        return lambda: self._new_key_listeners.remove(listener)

    @callback
    def _handle_updates(self, updates: list[Update]) -> None:
        new_keys: set[str] = set()
        notified: set[int] = set()
        for update in updates:
            if update.key not in self.known_keys:
                self.known_keys.add(update.key)
                new_keys.add(update.key)
            if update.key.startswith(_PERSISTED_PREFIXES):
                self._persisted[update.key] = update.value
            for listener in self._key_listeners.get(update.key, ()):
                if id(listener) not in notified:
                    notified.add(id(listener))
                    listener()
            if update.key == "MS":
                self._ms_changed.set()
                if (category := category_from_mode(update.value)) is not None:
                    # The receiver named the button (e.g. MSMOVIE after a
                    # press on the remote or app): remember it.
                    self._remember_category(category)
            if update.key in self.profile.info_triggers:
                self._schedule_info_poll()
            if update.key == "ZM":
                # Settings may have changed while the zone was off.
                if update.value == "ON" and self._main_power == "OFF":
                    self._schedule_full_refresh()
                    self._schedule_input_sound_mode()
                self._main_power = update.value
            if update.key == "SI":
                if self._input is not None and update.value != self._input:
                    self._schedule_input_sound_mode()
                self._input = update.value
        if new_keys:
            self._schedule_save()
            for listener in list(self._new_key_listeners):
                listener(new_keys)

    @callback
    def _handle_connection(self, connected: bool) -> None:
        for listener in list(self._availability_listeners):
            listener()

    # -- refresh ------------------------------------------------------------

    async def _on_connect(self) -> None:
        """Refresh everything after (re)connecting."""
        if self._refresh_task is not None and not self._refresh_task.done():
            self._refresh_task.cancel()
        self._refresh_task = self.entry.async_create_background_task(
            self.hass, self._async_full_refresh(), "marantz_avr refresh"
        )

    def refresh_queries(self) -> list[str]:
        """Return the queries that make up a full status refresh."""
        profile = self.profile
        if profile.static_settings is None:
            return list(
                dict.fromkeys([*profile.base_queries, *all_queries(), *INFO_QUERIES])
            )
        settings = [
            d.query for d in profile.static_definitions() if self._setting_enabled(d)
        ]
        return list(dict.fromkeys([*profile.base_queries, *settings, *INFO_QUERIES]))

    def _keys_by_query(self) -> dict[str, list[str]]:
        """Return the state keys each setting query reports."""
        keys: dict[str, list[str]] = {}
        for definition in self.profile.static_definitions():
            keys.setdefault(definition.query, []).append(definition.key)
        return keys

    def _setting_enabled(self, definition: SettingDef) -> bool:
        """Return True if a setting's entity is enabled (or will be)."""
        registry = er.async_get(self.hass)
        unique_id = f"{self.entry.entry_id}_{slugify_key(definition.key)}"
        for platform in ("select", "switch", "number"):
            if entity_id := registry.async_get_entity_id(platform, DOMAIN, unique_id):
                entry = registry.async_get(entity_id)
                return entry is not None and not entry.disabled
        return self.profile.enabled_default(definition)

    async def _async_full_refresh(self) -> None:
        queries = self.refresh_queries()
        if self.client.paced:
            await self._async_paced_refresh(queries)
        else:
            await self.client.query(queries)
            try:
                await asyncio.wait_for(self.client.drain(), 120)
                await asyncio.sleep(0.5)  # responses arrive within 200 ms
            except TimeoutError:
                _LOGGER.debug("Status refresh did not complete")
        self._initial_refresh.set()
        await self._async_save()

    async def _async_paced_refresh(self, queries: list[str]) -> None:
        """Query one at a time, as the denon-rs232 library does.

        A receiver in standby answers only some queries and every unanswered
        one costs a full timeout, so in standby the refresh stops at the
        first query that gets no reply.
        """
        started = time.monotonic()
        keys_for = self._keys_by_query()
        for query in queries:
            keys = keys_for.get(query)
            if keys and all(
                self.client.last_seen.get(key, 0.0) >= started for key in keys
            ):
                # Already reported during this refresh (e.g. PSBAS with MS?).
                _LOGGER.debug("Skipping %s: already reported", query)
                continue
            try:
                reply = await self.client.ask(query)
            except MarantzError:
                return
            standby = self.get("ZM") != "ON"
            if reply is None and standby and query not in MULTI_RESPONSE_QUERIES:
                _LOGGER.debug("No reply to %s in standby; refresh stopped", query)
                return

    @callback
    def _schedule_full_refresh(self) -> None:
        if self._full_refresh_unsub is not None:
            self._full_refresh_unsub()

        @callback
        def _run(_now: Any) -> None:
            self._full_refresh_unsub = None
            self.hass.async_create_task(self._on_connect())

        self._full_refresh_unsub = async_call_later(self.hass, 3, _run)

    @callback
    def _schedule_input_sound_mode(self) -> None:
        """Apply the input's sound mode button once the input has settled."""
        modes = self.entry.options.get(CONF_INPUT_SOUND_MODES) or {}
        if not modes or not self.profile.sound_modes:
            return
        if self._input_mode_unsub is not None:
            self._input_mode_unsub()

        @callback
        def _run(_now: Any) -> None:
            self._input_mode_unsub = None
            code = self.profile.source_aliases.get(self.get("SI") or "", self.get("SI"))
            # Options store lowercase keys (hassfest rule); map back to the button.
            buttons = {b.lower(): b for b in self.profile.sound_modes or {}}
            mode = buttons.get(str(modes.get(code, "")).lower())
            if mode is not None and self.get("ZM") == "ON" and self.client.connected:
                _LOGGER.debug("Applying sound mode %s for input %s", mode, code)
                self.hass.async_create_task(self.async_select_sound_category(mode))

        self._input_mode_unsub = async_call_later(self.hass, INPUT_MODE_DELAY, _run)

    @callback
    def _schedule_info_poll(self) -> None:
        if self._info_unsub is not None:
            self._info_unsub()

        @callback
        def _run(_now: Any) -> None:
            self._info_unsub = None
            self.hass.async_create_task(self._poll_info())

        self._info_unsub = async_call_later(self.hass, self.profile.info_delay, _run)

    async def _poll_info(self, _now: Any = None) -> None:
        if self.client.connected and self.get("ZM") == "ON":
            await self.client.query(INFO_QUERIES)

    # -- persistence --------------------------------------------------------

    @callback
    def _schedule_save(self) -> None:
        self._store.async_delay_save(self._data_to_save, 10)

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "known_keys": sorted(self.known_keys),
            "persisted": self._persisted,
        }

    async def _async_save(self) -> None:
        await self._store.async_save(self._data_to_save())
