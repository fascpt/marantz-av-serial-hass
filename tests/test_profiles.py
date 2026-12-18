"""Tests for model profiles and their selection."""

from __future__ import annotations

import asyncio

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.marantz_avr import profiles
from custom_components.marantz_avr.const import (
    CONF_CONNECTION_TYPE,
    CONF_MODEL,
    CONF_PROFILE,
    CONNECTION_NETWORK,
    DOMAIN,
    PROFILE_AUTO,
    PROFILE_FY21,
    PROFILE_ORIGINAL,
)

from .fake_receiver import FakeReceiver


@pytest.mark.parametrize(
    ("option", "model", "expected"),
    [
        (None, "CINEMA 40USA", PROFILE_ORIGINAL),
        (PROFILE_AUTO, "AV 10", PROFILE_ORIGINAL),
        (PROFILE_AUTO, "SR6015E2", PROFILE_FY21),
        (PROFILE_AUTO, "SR 7015", PROFILE_FY21),
        (PROFILE_AUTO, "*SR5015", PROFILE_FY21),
        (PROFILE_AUTO, None, PROFILE_FY21),
        (PROFILE_ORIGINAL, "SR6015", PROFILE_ORIGINAL),
        (PROFILE_FY21, "CINEMA 40", PROFILE_FY21),
    ],
)
def test_resolve_profile(option: str | None, model: str | None, expected: str) -> None:
    assert profiles.resolve_profile(option, model).key == expected


def sr6015(receiver: FakeReceiver) -> None:
    """Make the fake report itself as an SR6015."""
    original = receiver.respond
    receiver.respond = lambda c: ["SYMOSR6015E2"] if c == "SYMO" else original(c)


async def _setup(
    hass: HomeAssistant, receiver: FakeReceiver, data=None, options=None
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Marantz",
        data={
            CONF_CONNECTION_TYPE: CONNECTION_NETWORK,
            CONF_HOST: "127.0.0.1",
            CONF_PORT: receiver.port,
            **(data or {}),
        },
        options=options or {},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_legacy_entry_probed_once(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    entry = await _setup(hass, receiver)
    assert entry.data[CONF_MODEL] == "CINEMA 40USA"
    assert entry.runtime_data.profile.key == PROFILE_ORIGINAL
    assert not entry.runtime_data.client.paced
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    receiver.received.clear()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await asyncio.wait_for(entry.runtime_data._initial_refresh.wait(), 5)
    assert receiver.received.count("SYMO") == 1  # the original refresh only
    await hass.config_entries.async_unload(entry.entry_id)


async def test_sr6015_uses_fy21_profile(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    sr6015(receiver)
    entry = await _setup(hass, receiver)
    assert entry.data[CONF_MODEL] == "SR6015E2"
    assert entry.runtime_data.profile.key == PROFILE_FY21
    assert entry.runtime_data.client.paced
    await hass.config_entries.async_unload(entry.entry_id)


async def test_profile_override(hass: HomeAssistant, receiver: FakeReceiver) -> None:
    entry = await _setup(
        hass,
        receiver,
        data={CONF_MODEL: "CINEMA 40USA"},
        options={CONF_PROFILE: PROFILE_FY21},
    )
    assert entry.runtime_data.profile.key == PROFILE_FY21
    assert entry.runtime_data.client.paced
    await hass.config_entries.async_unload(entry.entry_id)
