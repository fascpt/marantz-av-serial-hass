"""Sensor entities for signal information."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MarantzConfigEntry
from .device import MarantzDevice
from .entity import MarantzEntity, MarantzSettingEntity, setup_dynamic_entities
from .entity_defs import MAIN, SENSORS, SensorDef


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MarantzConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensor entities."""
    device = entry.runtime_data
    if device.profile.sound_mode_detail:
        async_add_entities(
            [
                MarantzPreferredSensor(
                    device,
                    "surround_mode",
                    "Surround mode",
                    ("SYSMI", "MS"),
                    "mdi:surround-sound",
                ),
                MarantzPreferredSensor(
                    device,
                    "audio_input_signal",
                    "Audio input signal",
                    ("SYSDA", "SSINFAISSIG"),
                    "mdi:waveform",
                ),
            ]
        )
    entry.async_on_unload(
        setup_dynamic_entities(
            device,
            SENSORS,
            lambda d: MarantzSensor(device, d),
            async_add_entities,
        )
    )


class MarantzSensor(MarantzSettingEntity, SensorEntity):
    """A read-only value reported by the receiver."""

    _def: SensorDef
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        """Return the value."""
        raw = self.raw_value
        if raw is None:
            return None
        if self._def.transform is not None:
            return self._def.transform(raw)
        return raw.strip() or None


class MarantzPreferredSensor(MarantzEntity, SensorEntity):
    """A value taken from the first of several keys the receiver reports (FY21).

    The FY21 document doesn't list SYSMI/SYSDA, so these fall back to the
    raw surround mode (MS) and the raw signal info code (SSINFAISSIG).
    """

    def __init__(
        self,
        device: MarantzDevice,
        unique: str,
        name: str,
        keys: tuple[str, ...],
        icon: str,
    ) -> None:
        """Initialize."""
        super().__init__(device, MAIN, keys)
        self._attr_unique_id = f"{device.entry.entry_id}_{unique}"
        self._attr_name = name
        self._attr_icon = icon

    @property
    def native_value(self) -> str | None:
        """Return the first reported value."""
        for key in self._keys:
            if (value := self._device.get(key)) and value.strip():
                return value.strip()
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return which key the value came from."""
        for key in self._keys:
            if (value := self._device.get(key)) and value.strip():
                return {"source_key": key}
        return {}
