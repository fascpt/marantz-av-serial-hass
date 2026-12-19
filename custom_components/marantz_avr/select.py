"""Select entities for receiver settings."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MarantzConfigEntry
from .device import MODE_REFRESH_KEY, MarantzDevice
from .entity import MarantzEntity, MarantzSettingEntity, setup_dynamic_entities
from .entity_defs import MAIN, SELECTS, SelectDef
from .sound_modes import mode_label


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MarantzConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up select entities."""
    device = entry.runtime_data
    if device.profile.sound_mode_list:
        async_add_entities([MarantzSoundMode(device)])
    entry.async_on_unload(
        setup_dynamic_entities(
            device,
            SELECTS,
            lambda d: MarantzSelect(device, d),
            async_add_entities,
        )
    )


class MarantzSelect(MarantzSettingEntity, SelectEntity):
    """A setting with a fixed list of values."""

    _def: SelectDef

    def __init__(self, device, definition: SelectDef) -> None:
        """Initialize."""
        super().__init__(device, definition)
        self._attr_options = list(definition.options.values())

    @property
    def current_option(self) -> str | None:
        """Return the current option."""
        raw = self.raw_value
        if raw is None:
            return None
        return self._def.options.get(raw)

    async def async_select_option(self, option: str) -> None:
        """Change the setting."""
        raw = next(k for k, v in self._def.options.items() if v == option)
        await self._device.async_send(self._def.command.format(raw))


class MarantzSoundMode(MarantzEntity, SelectEntity):
    """The surround mode list (FY21), as its own entity for dashboards.

    The same list as the media player's sound mode; the state is the mode
    the receiver reports.
    """

    _attr_name = "Sound mode"
    _attr_icon = "mdi:surround-sound"

    def __init__(self, device: MarantzDevice) -> None:
        """Initialize."""
        super().__init__(device, MAIN, ())
        self._attr_unique_id = f"{device.entry.entry_id}_sound_mode"
        self._shown = device.shown_sound_modes()

    async def async_added_to_hass(self) -> None:
        """Subscribe; every mode report rewrites the state (see entity)."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._device.subscribe(
                (MODE_REFRESH_KEY, "MS", "SYSMI"), self._handle_forced_update
            )
        )

    @property
    def options(self) -> list[str]:
        """Return the shown modes, plus the current one if it is hidden."""
        label = mode_label(self._device.get("MS"))
        if label and label not in self._shown:
            return [*self._shown, label]
        return list(self._shown)

    @property
    def current_option(self) -> str | None:
        """Return the reported mode."""
        return mode_label(self._device.get("MS"))

    async def async_select_option(self, option: str) -> None:
        """Select a sound mode (hidden ones are rejected by the list)."""
        await self._device.async_select_sound_mode(option)
