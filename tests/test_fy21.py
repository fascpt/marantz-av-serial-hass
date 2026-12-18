"""Integration tests for the FY21 (SR6015) profile."""

from __future__ import annotations

import asyncio

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.marantz_avr.const import (
    CONF_CONNECTION_TYPE,
    CONF_MODEL,
    CONNECTION_NETWORK,
    DOMAIN,
)

from .fake_receiver import FakeReceiver

MAIN = "media_player.marantz_sr6015"


async def setup_sr6015(
    hass: HomeAssistant, receiver: FakeReceiver, options=None
) -> MockConfigEntry:
    """Set up an entry for an SR6015 and wait for its first refresh."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Marantz SR6015",
        data={
            CONF_CONNECTION_TYPE: CONNECTION_NETWORK,
            CONF_HOST: "127.0.0.1",
            CONF_PORT: receiver.port,
            CONF_MODEL: "SR6015E2",
        },
        options=options or {},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await asyncio.wait_for(entry.runtime_data._initial_refresh.wait(), 5)
    return entry


async def test_refresh_sends_only_core_queries(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    entry = await setup_sr6015(hass, receiver)
    queries = [c for c in receiver.received if c.endswith("?")]
    assert len(queries) <= 25
    for absent in ("PSDIRAC ?", "PSDACFIL ?", "NSFRN ?", "SSFUN ?", "TFAN?", "Z2?"):
        assert absent not in receiver.received
    assert "SYMO" not in receiver.received  # model is known from setup
    # Disabled by default -> not queried.
    assert "PSCINEMA EQ. ?" not in receiver.received
    await hass.config_entries.async_unload(entry.entry_id)


async def test_entities(hass: HomeAssistant, receiver: FakeReceiver) -> None:
    entry = await setup_sr6015(hass, receiver)
    registry = er.async_get(hass)
    assert hass.states.get(MAIN) is not None
    assert hass.states.get("media_player.marantz_sr6015_zone_2") is None
    assert hass.states.get("select.marantz_sr6015_multeq").state == "Off"
    assert hass.states.get("number.marantz_sr6015_front_left_level") is not None
    # Unsupported on the SR6015 even though the fake answers it.
    assert hass.states.get("select.marantz_sr6015_dirac_live_filter") is None
    # Created, but disabled.
    cinema_eq = registry.async_get("switch.marantz_sr6015_cinema_eq")
    assert cinema_eq is not None
    assert cinema_eq.disabled
    await hass.config_entries.async_unload(entry.entry_id)


async def test_enabled_entity_gets_queried(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    entry = await setup_sr6015(hass, receiver)
    registry = er.async_get(hass)
    registry.async_update_entity("switch.marantz_sr6015_cinema_eq", disabled_by=None)
    assert "PSCINEMA EQ. ?" in entry.runtime_data.refresh_queries()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_standby_refresh_stops_at_first_miss(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    receiver.state["ZM"] = "ZMOFF"
    receiver.state["PW"] = "PWSTANDBY"
    original = receiver.respond
    # In standby the receiver only answers power queries.
    receiver.respond = lambda c: original(c) if c in ("PW?", "ZM?") else []
    entry = await setup_sr6015(hass, receiver)
    queries = [c for c in receiver.received if c.endswith("?")]
    assert queries == ["PW?", "PW?", "ZM?", "MV?"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_refresh_after_power_on(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    receiver.state["ZM"] = "ZMOFF"
    entry = await setup_sr6015(hass, receiver)
    device = entry.runtime_data
    device._initial_refresh.clear()
    receiver.received.clear()
    await receiver.push("ZMON")
    # The re-read waits 3 s after the zone comes on.
    await asyncio.sleep(0.5)
    assert "PSMULTEQ: ?" not in receiver.received
    async with asyncio.timeout(10):
        while "PSMULTEQ: ?" not in receiver.received:
            await asyncio.sleep(0.05)
    await hass.config_entries.async_unload(entry.entry_id)
