"""The Marantz AVR (RS-232C / IP) integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_CONNECTION_TYPE,
    CONF_MODEL,
    CONF_PROFILE,
    CONF_SERIAL_URL,
    CONNECTION_SERIAL,
    DEFAULT_NETWORK_PORT,
    DOMAIN,
    PROFILE_AUTO,
)
from .device import MarantzDevice
from .profiles import Profile, resolve_profile
from .protocol import (
    MarantzClient,
    MarantzConnectionError,
    Opener,
    probe_model,
    serial_opener,
    tcp_opener,
)

PLATFORMS: list[Platform] = [
    Platform.MEDIA_PLAYER,
    Platform.NUMBER,
    Platform.REMOTE,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

type MarantzConfigEntry = ConfigEntry[MarantzDevice]


def opener_from_config(data: dict) -> Opener:
    """Build a transport opener from config entry data."""
    if data.get(CONF_CONNECTION_TYPE) == CONNECTION_SERIAL:
        return serial_opener(data[CONF_SERIAL_URL])
    return tcp_opener(data[CONF_HOST], data.get(CONF_PORT, DEFAULT_NETWORK_PORT))


async def _async_profile(hass: HomeAssistant, entry: MarantzConfigEntry) -> Profile:
    """Return the profile, probing the model once if it isn't known yet."""
    option = entry.options.get(CONF_PROFILE, PROFILE_AUTO)
    if option != PROFILE_AUTO or CONF_MODEL in entry.data:
        return resolve_profile(option, entry.data.get(CONF_MODEL))
    # Entries created before profiles existed: ask once, paced, and remember.
    model = await probe_model(opener_from_config(dict(entry.data)))
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_MODEL: model}
    )
    return resolve_profile(option, model)


# Entities from earlier versions that no longer exist (domain, unique id
# suffix): the 0.2 detail select and the 0.3.0 app buttons (now in the list).
_RETIRED_ENTITIES = (
    ("select", "_sound_mode_detail"),
    ("button", "_button_movie"),
    ("button", "_button_music"),
    ("button", "_button_game"),
    ("button", "_button_pure"),
)


def _async_remove_retired_entities(
    hass: HomeAssistant, entry: MarantzConfigEntry
) -> None:
    """Drop registry entries of entities that earlier versions created."""
    registry = er.async_get(hass)
    for domain, suffix in _RETIRED_ENTITIES:
        unique_id = f"{entry.entry_id}{suffix}"
        if entity_id := registry.async_get_entity_id(domain, DOMAIN, unique_id):
            registry.async_remove(entity_id)


def _not_ready(err: Exception) -> ConfigEntryNotReady:
    return ConfigEntryNotReady(
        translation_domain=DOMAIN,
        translation_key="cannot_connect",
        translation_placeholders={"error": str(err)},
    )


async def async_setup_entry(hass: HomeAssistant, entry: MarantzConfigEntry) -> bool:
    """Set up a receiver from a config entry."""
    try:
        profile = await _async_profile(hass, entry)
    except MarantzConnectionError as err:
        raise _not_ready(err) from err
    client = MarantzClient(opener_from_config(dict(entry.data)), pacing=profile.pacing)
    device = MarantzDevice(hass, entry, client, profile)
    await device.async_load()
    try:
        await device.async_start()
    except MarantzConnectionError as err:
        await device.async_stop()
        raise _not_ready(err) from err

    entry.runtime_data = device
    _async_remove_retired_entities(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MarantzConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_stop()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: MarantzConfigEntry) -> None:
    """Remove persisted data when the entry is deleted."""
    from homeassistant.helpers.storage import Store  # noqa: PLC0415

    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_remove()


async def _async_update_listener(
    hass: HomeAssistant, entry: MarantzConfigEntry
) -> None:
    """Reload when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
