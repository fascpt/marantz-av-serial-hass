"""Select entities for receiver settings."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MarantzConfigEntry
from .device import MarantzDevice
from .entity import MarantzEntity, MarantzSettingEntity, setup_dynamic_entities
from .entity_defs import MAIN, SELECTS, SelectDef
from .sound_modes import DETAIL_MODES, detail_label


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MarantzConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up select entities."""
    device = entry.runtime_data
    if device.profile.sound_mode_detail:
        async_add_entities([MarantzSoundModeDetail(device)])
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


class MarantzSoundModeDetail(MarantzEntity, SelectEntity):
    """The mode inside the current sound mode button (FY21)."""

    _attr_name = "Sound mode detail"
    _attr_icon = "mdi:surround-sound"

    def __init__(self, device: MarantzDevice) -> None:
        """Initialize."""
        super().__init__(device, MAIN, ("MS",))
        self._attr_options = [mode.label for mode in DETAIL_MODES]
        self._attr_unique_id = f"{device.entry.entry_id}_sound_mode_detail"

    @property
    def current_option(self) -> str | None:
        """Return the detail mode of the reported surround mode."""
        return detail_label(self._device.get("MS"))

    async def async_select_option(self, option: str) -> None:
        """Select a detail mode, stepping with MSRIGHT if it has no command."""
        await self._device.async_select_sound_detail(option)
