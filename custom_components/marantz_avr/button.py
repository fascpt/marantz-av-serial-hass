"""Buttons for the Marantz app's sound mode buttons (FY21)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MarantzConfigEntry
from .device import MarantzDevice
from .entity import MarantzEntity
from .entity_defs import MAIN
from .sound_modes import BUTTONS

_ICONS = {
    "Movie": "mdi:movie-open",
    "Music": "mdi:music",
    "Game": "mdi:gamepad-variant",
    "Pure": "mdi:surround-sound-2-0",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MarantzConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sound mode buttons."""
    device = entry.runtime_data
    if device.profile.sound_mode_list:
        async_add_entities(MarantzSoundButton(device, name) for name in BUTTONS)


class MarantzSoundButton(MarantzEntity, ButtonEntity):
    """Press Movie, Music, Game or Pure, as in the Marantz app.

    A button has no state: the receiver never reports which one is active
    over RS-232, and keeps one per input and incoming signal.  The surround
    mode it leads to shows in the Sound mode select and sensor.
    """

    def __init__(self, device: MarantzDevice, button: str) -> None:
        """Initialize."""
        super().__init__(device, MAIN, ())
        self._button = button
        self._attr_name = button
        self._attr_icon = _ICONS[button]
        self._attr_unique_id = f"{device.entry.entry_id}_button_{button.lower()}"

    async def async_press(self) -> None:
        """Press the button."""
        await self._device.async_press_sound_button(self._button)
