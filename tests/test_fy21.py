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
    receiver.state["ZM"] = "ZMON"
    await receiver.push("ZMON")
    # The re-read waits 3 s after the zone comes on.
    await asyncio.sleep(0.5)
    assert "PSMULTEQ: ?" not in receiver.received
    async with asyncio.timeout(10):
        while "PSMULTEQ: ?" not in receiver.received:
            await asyncio.sleep(0.05)
    await hass.config_entries.async_unload(entry.entry_id)


async def _call(hass: HomeAssistant, domain: str, service: str, **data) -> None:
    await hass.services.async_call(domain, service, data, blocking=True)


async def _sent(receiver: FakeReceiver, command: str) -> None:
    async with asyncio.timeout(5):
        while command not in receiver.received:
            await asyncio.sleep(0.02)


async def test_inputs_match_the_app(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    receiver.state["SI"] = "SIGAME"
    entry = await setup_sr6015(
        hass, receiver, options={"source_names": {"SAT/CBL": "Apple TV"}}
    )
    state = hass.states.get(MAIN)
    # A to Z by the shown name: the renamed CBL/SAT sorts as "Apple TV".
    assert state.attributes["source_list"] == [
        "8K",
        "Apple TV",
        "AUX",
        "Blu-ray",
        "CD",
        "DVD",
        "Game",
        "Media Player",
        "Phono",
        "Tuner",
        "TV Audio",
    ]
    assert state.attributes["source"] == "Game"
    await _call(hass, "media_player", "select_source", entity_id=MAIN, source="Game")
    await _sent(receiver, "SIGAME")
    await _call(
        hass, "media_player", "select_source", entity_id=MAIN, source="Apple TV"
    )
    await _sent(receiver, "SISAT/CBL")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_volume_matches_display(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    entry = await setup_sr6015(hass, receiver)
    assert hass.states.get(MAIN).attributes["volume_level"] == 0.46
    await _call(hass, "media_player", "volume_set", entity_id=MAIN, volume_level=0.455)
    await _sent(receiver, "MV455")
    await _call(hass, "media_player", "volume_set", entity_id=MAIN, volume_level=1.0)
    await _sent(receiver, "MV98")  # capped at MVMAX
    await hass.config_entries.async_unload(entry.entry_id)


async def test_sound_mode_buttons(hass: HomeAssistant, receiver: FakeReceiver) -> None:
    from custom_components.marantz_avr.sound_modes import SOUND_MODE_LIST

    entry = await setup_sr6015(hass, receiver)
    state = hass.states.get(MAIN)
    # The fake plays PCM: the app's PCM list, named as the app does.
    assert state.attributes["sound_mode_list"] == [
        "Auto",
        "Movie",
        "Music",
        "Game",
        "Pure",
        "Direct",
        "Multi Ch In",
        "Multi Ch Stereo",
        "Multi In + DSur",
        "Multi In + Neural:X",
        "Multi In + Virtual:X",
        "Pure Direct",
        "Stereo",
        "Virtual",
    ]
    assert state.attributes["sound_mode"] == "Multi Ch Stereo"
    assert state.attributes["sound_mode_raw"] == "MCH STEREO"
    # The app buttons are in the list, not separate entities.
    assert not hass.states.async_entity_ids("button")
    assert SOUND_MODE_LIST[:5] == ["Auto", "Movie", "Music", "Game", "Pure"]
    # Picking a button in the list presses it.
    await _call(
        hass,
        "select",
        "select_option",
        entity_id="select.marantz_sr6015_sound_mode",
        option="Music",
    )
    await _sent(receiver, "MSMUSIC")
    await _call(
        hass, "media_player", "select_sound_mode", entity_id=MAIN, sound_mode="Stereo"
    )
    await _sent(receiver, "MSSTEREO")
    await hass.async_block_till_done()
    assert hass.states.get(MAIN).attributes["sound_mode"] == "Stereo"
    assert hass.states.get("select.marantz_sr6015_sound_mode").state == "Stereo"
    await hass.config_entries.async_unload(entry.entry_id)


def _cycle(receiver: FakeReceiver, modes: list[str]) -> None:
    """Make MSRIGHT / MSLEFT step through a fixed list of modes (wrapping)."""
    original = receiver.respond

    def respond(command: str) -> list[str]:
        if command in ("MSRIGHT", "MSLEFT"):
            current = receiver.state["MS"][2:]
            step = 1 if command == "MSRIGHT" else -1
            nxt = modes[(modes.index(current) + step) % len(modes)]
            receiver.state["MS"] = f"MS{nxt}"
            # The receiver re-sends the current mode, then the new one.
            return [f"MS{current}", f"MS{nxt}"]
        return original(command)

    receiver.respond = respond


async def test_detail_reached_by_stepping(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    modes = ["STEREO", "DOLBY AUDIO-TRUEHD", "DOLBY AUDIO-TRUEHD+DSUR"]
    receiver.state["MS"] = "MSSTEREO"
    _cycle(receiver, modes)
    receiver.state["SYSDA"] = "SYSDA Dolby Audio - TrueHD"
    entry = await setup_sr6015(hass, receiver)
    detail = "select.marantz_sr6015_sound_mode"
    await _call(
        hass,
        "select",
        "select_option",
        entity_id=detail,
        option="Dolby Atmos / Dolby Surround",
    )
    assert receiver.received.count("MSRIGHT") == 2
    assert hass.states.get(detail).state == "Dolby Atmos / Dolby Surround"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_detail_not_available(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    modes = ["STEREO", "DOLBY AUDIO-TRUEHD"]
    receiver.state["MS"] = "MSSTEREO"
    _cycle(receiver, modes)
    receiver.state["SYSDA"] = "SYSDA Dolby Audio - TrueHD"
    entry = await setup_sr6015(hass, receiver)
    detail = "select.marantz_sr6015_sound_mode"
    # Not offered: no error, the picker shows the real mode again.
    await _call(
        hass, "select", "select_option", entity_id=detail, option="Dolby + Neural:X"
    )
    assert receiver.received.count("MSRIGHT") == 2  # one full cycle
    assert hass.states.get(detail).state == "Stereo"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_signal_info_after_input_change(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    from dataclasses import replace
    from unittest.mock import patch

    from custom_components.marantz_avr import profiles

    fast = replace(profiles.FY21, info_delay=0.05)
    with (
        patch.dict(profiles.PROFILES, {"fy21": fast}),
        patch.object(profiles, "FY21", fast),
    ):
        entry = await setup_sr6015(hass, receiver)
    receiver.received.clear()
    await receiver.push("SIBD")
    await receiver.push("MSDOLBY ATMOS")
    await _sent(receiver, "SSINFAISFSV ?")
    await asyncio.sleep(0.2)
    # Two changes in a row -> one re-read.
    assert receiver.received.count("SSINFAISFSV ?") == 1
    await hass.config_entries.async_unload(entry.entry_id)


async def test_signal_poll_option(hass: HomeAssistant, receiver: FakeReceiver) -> None:
    entry = await setup_sr6015(hass, receiver, options={"signal_poll": True})
    assert entry.runtime_data.signal_poll_enabled
    await hass.config_entries.async_unload(entry.entry_id)
    entry2 = await setup_sr6015(hass, receiver)
    assert not entry2.runtime_data.signal_poll_enabled  # off by default
    await hass.config_entries.async_unload(entry2.entry_id)


async def test_no_signal_poll_while_off(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    receiver.state["ZM"] = "ZMOFF"
    entry = await setup_sr6015(hass, receiver)
    receiver.received.clear()
    await entry.runtime_data._poll_info()
    await asyncio.sleep(0.1)
    assert not any(c.startswith("SSINF") for c in receiver.received)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_dashboard_entities(hass: HomeAssistant, receiver: FakeReceiver) -> None:

    receiver.state["MS"] = "MSDOLBY AUDIO-TRUEHD+DSUR"
    receiver.state["SYSDA"] = "SYSDA Dolby Audio - TrueHD"
    entry = await setup_sr6015(hass, receiver)
    surround = hass.states.get("sensor.marantz_sr6015_surround_mode")
    signal = hass.states.get("sensor.marantz_sr6015_audio_input_signal")
    mode = "select.marantz_sr6015_sound_mode"
    # The fake sends SYSMI/SYSDA (as a CINEMA 40 does); those win.
    assert surround.state == "Multi Ch Stereo"
    assert surround.attributes["source_key"] == "SYSMI"
    assert signal.state == "Dolby Audio - TrueHD"
    # A Dolby source: no DTS Surround, Virtual:X or Multi Ch In.
    assert hass.states.get(mode).attributes["options"] == [
        "Auto",
        "Movie",
        "Music",
        "Game",
        "Pure",
        "Direct",
        "Dolby + Neural:X",
        "Dolby Atmos / Dolby Surround",
        "Dolby Audio",
        "Multi Ch Stereo",
        "Pure Direct",
        "Stereo",
        "Virtual",
    ]
    assert hass.states.get(mode).state == "Dolby Atmos / Dolby Surround"
    # Pressing Movie is never echoed: the select keeps showing what the
    # receiver reports, and follows its next report.
    await _call(hass, "select", "select_option", entity_id=mode, option="Movie")
    await _sent(receiver, "MSMOVIE")
    await receiver.push("MSDOLBY AUDIO-TRUEHD")
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    assert hass.states.get(mode).state == "Dolby Audio"
    assert hass.states.get(MAIN).attributes["sound_mode"] == "Dolby Audio"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_sensors_fall_back_to_raw_values(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    receiver.state["MS"] = "MSDOLBY ATMOS"
    receiver.state["SSINFAISSIG"] = "SSINFAISSIG 20"
    original = receiver.respond

    def respond(command: str) -> list[str]:
        if command == "SSINFAISSIG ?":
            return [receiver.state["SSINFAISSIG"]]
        # Without SYSMI/SYSDA, as the FY21 document suggests.
        return [
            line
            for line in original(command)
            if not line.startswith(("SYSMI", "SYSDA"))
        ]

    receiver.respond = respond
    entry = await setup_sr6015(hass, receiver)
    await entry.runtime_data._poll_info()
    await _sent(receiver, "SSINFAISSIG ?")
    await asyncio.sleep(0.1)
    surround = hass.states.get("sensor.marantz_sr6015_surround_mode")
    assert surround.state == "DOLBY ATMOS"
    assert (
        hass.states.get(MAIN).attributes["sound_mode"] == "Dolby Atmos / Dolby Surround"
    )
    assert surround.attributes["source_key"] == "MS"
    signal = hass.states.get("sensor.marantz_sr6015_audio_input_signal")
    assert signal.state == "20"
    assert signal.attributes["source_key"] == "SSINFAISSIG"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_queries_answered_by_ms_are_skipped(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    entry = await setup_sr6015(hass, receiver)
    # MS? already reported tone, bass, treble, DRC and LFE.
    for query in ("PSBAS ?", "PSTRE ?", "PSTONE CTRL ?", "PSDRC ?", "PSLFE ?"):
        assert query not in receiver.received
    assert hass.states.get("number.marantz_sr6015_bass").state == "0"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_options_flow_drops_input_sound_modes(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    from homeassistant.data_entry_flow import FlowResultType

    entry = await setup_sr6015(
        hass, receiver, options={"input_sound_modes": {"TV": "movie"}}
    )
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"profile": "auto", "sources": ["TV", "BD"], "signal_poll": False},
    )
    assert result["step_id"] == "names"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"TV": "Television"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "input_sound_modes" not in entry.options
    assert entry.options["source_names"] == {"TV": "Television"}
    assert entry.options["signal_poll"] is False
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_retired_detail_select_removed(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    from homeassistant.helpers import entity_registry as er

    from custom_components.marantz_avr.const import DOMAIN

    entry = await setup_sr6015(hass, receiver)
    await hass.config_entries.async_unload(entry.entry_id)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "select", DOMAIN, f"{entry.entry_id}_sound_mode_detail", config_entry=entry
    )
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert (
        registry.async_get_entity_id(
            "select", DOMAIN, f"{entry.entry_id}_sound_mode_detail"
        )
        is None
    )
    await hass.config_entries.async_unload(entry.entry_id)


async def test_hidden_sound_modes(hass: HomeAssistant, receiver: FakeReceiver) -> None:
    receiver.state["MS"] = "MSSTEREO"
    entry = await setup_sr6015(
        hass,
        receiver,
        options={"sound_modes": ["Stereo", "Dolby Atmos / Dolby Surround"]},
    )
    mode = "select.marantz_sr6015_sound_mode"
    # PCM source: the DSur entry takes its PCM name.  The option was saved
    # by 0.3.0 (shown list), so Multi Ch In, added since, is shown too.
    expected = ["Multi Ch In", "Multi In + DSur", "Stereo"]
    assert hass.states.get(MAIN).attributes["sound_mode_list"] == expected
    assert hass.states.get(mode).attributes["options"] == expected
    # The receiver switches to a hidden mode: it still shows as current.
    await receiver.push("MSMCH STEREO")
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    assert hass.states.get(mode).state == "Multi Ch Stereo"
    assert hass.states.get(MAIN).attributes["sound_mode"] == "Multi Ch Stereo"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_options_flow_sound_modes_shown(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    entry = await setup_sr6015(hass, receiver)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "profile": "auto",
            "sources": ["TV"],
            "sound_modes": ["Stereo", "Auto"],
            "signal_poll": True,
        },
    )
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    assert "sound_modes" not in entry.options
    assert "Stereo" not in entry.options["hidden_sound_modes"]
    assert "Virtual" in entry.options["hidden_sound_modes"]
    assert entry.runtime_data.shown_sound_modes() == ["Auto", "Stereo"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_command_that_does_not_land_steps(
    hass: HomeAssistant, receiver: FakeReceiver, monkeypatch
) -> None:
    from custom_components.marantz_avr import device as device_module

    monkeypatch.setattr(device_module, "_STEP_TIMEOUT", 0.3)
    modes = ["STEREO", "DOLBY AUDIO-DD", "DOLBY AUDIO-DSUR"]
    receiver.state["MS"] = "MSDOLBY AUDIO-DSUR"
    _cycle(receiver, modes)
    receiver.state["SYSDA"] = "SYSDA Dolby Audio - TrueHD"
    original = receiver.respond

    def respond(command: str) -> list[str]:
        if command == "MSDOLBY DIGITAL":
            # In Dolby Surround the receiver stays put (seen on an SR6015).
            return [receiver.state["MS"]]
        return original(command)

    receiver.respond = respond
    entry = await setup_sr6015(hass, receiver)
    mode = "select.marantz_sr6015_sound_mode"
    await _call(hass, "select", "select_option", entity_id=mode, option="Dolby Audio")
    # Ignored here: one step left, as in the app's list.
    assert receiver.received.count("MSDOLBY DIGITAL") == 1
    assert "MSSTEREO" not in receiver.received
    assert "MSRIGHT" not in receiver.received
    assert receiver.received.count("MSLEFT") == 1
    assert hass.states.get(mode).state == "Dolby Audio"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_dts_command_that_does_not_land_steps(
    hass: HomeAssistant, receiver: FakeReceiver, monkeypatch
) -> None:
    from custom_components.marantz_avr import device as device_module

    monkeypatch.setattr(device_module, "_STEP_TIMEOUT", 0.3)
    modes = ["STEREO", "DTS SURROUND", "DTS+DSUR", "DTS+NEURAL:X", "DTS+VIRTUAL:X"]
    receiver.state["MS"] = "MSDTS+NEURAL:X"
    _cycle(receiver, modes)
    receiver.state["SYSDA"] = "SYSDA DTS"
    original = receiver.respond

    def respond(command: str) -> list[str]:
        if command == "MSDTS SURROUND":
            return [receiver.state["MS"]]  # ignored inside the DTS family
        return original(command)

    receiver.respond = respond
    entry = await setup_sr6015(hass, receiver)
    mode = "select.marantz_sr6015_sound_mode"
    await _call(hass, "select", "select_option", entity_id=mode, option="DTS Surround")
    assert "MSSTEREO" not in receiver.received
    assert receiver.received.count("MSLEFT") == 2  # Neural:X -> DSur -> DTS
    assert hass.states.get(mode).state == "DTS Surround"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_mode_reread_after_button(
    hass: HomeAssistant, receiver: FakeReceiver, monkeypatch
) -> None:
    from homeassistant.core import Event, callback

    from custom_components.marantz_avr import device as device_module

    monkeypatch.setattr(device_module, "BUTTON_SETTLE", 0.1)
    receiver.state["MS"] = "MSSTEREO"
    entry = await setup_sr6015(hass, receiver)
    mode = "select.marantz_sr6015_sound_mode"
    events: list[Event] = []

    @callback
    def _record(event: Event) -> None:
        events.append(event)

    hass.bus.async_listen("state_changed", _record)
    receiver.received.clear()
    await _call(hass, "select", "select_option", entity_id=mode, option="Movie")
    await _sent(receiver, "MSMOVIE")
    # The receiver stays in Stereo and doesn't echo MSMOVIE: the mode is
    # re-read, and the state is written again even though it's unchanged,
    # so a dashboard picker drops "Movie".
    await _sent(receiver, "MS?")
    await asyncio.sleep(0.2)
    await hass.async_block_till_done()
    assert hass.states.get(mode).state == "Stereo"
    assert any(e.data["entity_id"] == mode for e in events)
    assert any(e.data["entity_id"] == MAIN for e in events)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_retired_buttons_removed(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    from homeassistant.helpers import entity_registry as er

    from custom_components.marantz_avr.const import DOMAIN

    entry = await setup_sr6015(hass, receiver)
    await hass.config_entries.async_unload(entry.entry_id)
    registry = er.async_get(hass)
    unique_id = f"{entry.entry_id}_button_movie"
    registry.async_get_or_create("button", DOMAIN, unique_id, config_entry=entry)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get_entity_id("button", DOMAIN, unique_id) is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_dts_dsur_named_as_in_app(
    hass: HomeAssistant, receiver: FakeReceiver, monkeypatch
) -> None:
    from custom_components.marantz_avr import device as device_module

    monkeypatch.setattr(device_module, "_STEP_TIMEOUT", 0.3)
    modes = ["DTS SURROUND", "DTS+DSUR", "DTS+NEURAL:X"]
    receiver.state["MS"] = "MSDTS+DSUR"
    _cycle(receiver, modes)
    receiver.state["SYSDA"] = "SYSDA DTS"
    entry = await setup_sr6015(hass, receiver)
    mode = "select.marantz_sr6015_sound_mode"
    state = hass.states.get(mode)
    assert state.state == "DTS + DSur"
    assert "DTS + DSur" in state.attributes["options"]
    assert "Dolby Atmos / Dolby Surround" not in state.attributes["options"]
    assert hass.states.get(MAIN).attributes["sound_mode"] == "DTS + DSur"
    # Back on a Dolby source the entry takes its Dolby name again.
    await receiver.push("MSDOLBY AUDIO-DSUR")
    await receiver.push("SYSDA Dolby Audio - DD+")
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    assert hass.states.get(mode).state == "Dolby Atmos / Dolby Surround"
    # Picking the DTS name works too.
    receiver.state["MS"] = "MSDTS SURROUND"
    await receiver.push("MSDTS SURROUND")
    await receiver.push("SYSDA DTS")
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    await _call(hass, "select", "select_option", entity_id=mode, option="DTS + DSur")
    assert hass.states.get(mode).state == "DTS + DSur"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_old_dts_option_still_shown(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    entry = await setup_sr6015(hass, receiver, options={"sound_modes": ["DTS"]})
    assert entry.runtime_data.shown_sound_modes() == ["DTS Surround", "Multi Ch In"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_list_follows_source(hass: HomeAssistant, receiver: FakeReceiver) -> None:
    receiver.state["MS"] = "MSDTS SURROUND"
    receiver.state["SYSDA"] = "SYSDA DTS"
    entry = await setup_sr6015(hass, receiver)
    mode = "select.marantz_sr6015_sound_mode"
    assert hass.states.get(mode).attributes["options"] == [
        "Auto",
        "Movie",
        "Music",
        "Game",
        "Pure",
        "Direct",
        "DTS + DSur",
        "DTS + Neural:X",
        "DTS + Virtual:X",
        "DTS Surround",
        "Multi Ch Stereo",
        "Pure Direct",
        "Stereo",
        "Virtual",
    ]
    # Multichannel PCM in Multi Ch In.
    await receiver.push("SYSDA PCM")
    await receiver.push("MSMULTI CH IN")
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    state = hass.states.get(mode)
    assert state.state == "Multi Ch In"
    assert "Multi In + Neural:X" in state.attributes["options"]
    assert "DTS Surround" not in state.attributes["options"]
    # Unknown source: the full list.
    await receiver.push("SYSDA ")
    await receiver.push("MSSTEREO")
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    assert "Dolby Audio" in hass.states.get(mode).attributes["options"]
    assert "DTS Surround" in hass.states.get(mode).attributes["options"]
    await hass.config_entries.async_unload(entry.entry_id)


def test_source_family() -> None:
    from custom_components.marantz_avr.sound_modes import (
        DOLBY,
        DTS_X,
        PCM,
        canonical_label,
        display_label,
        source_family,
    )

    assert source_family("Dolby Atmos - TrueHD") == DOLBY
    assert source_family("DTS:X MSTR") == DTS_X
    assert source_family("PCM") == PCM
    assert source_family(None, "M CH IN+DSUR") == PCM
    assert source_family(None, "STEREO") is None
    # SYSDA wins over the mode (PCM 2.0 in a Dolby upmix).
    assert source_family("PCM", "DOLBY AUDIO-DSUR") == PCM
    assert display_label("DTS Neural:X", PCM) == "Multi In + Neural:X"
    assert canonical_label("Multi In + Neural:X") == "DTS Neural:X"
    assert canonical_label("Dolby + Neural:X") == "DTS Neural:X"
    assert canonical_label("Stereo") == "Stereo"


async def test_family_command_lands_on_default(
    hass: HomeAssistant, receiver: FakeReceiver, monkeypatch
) -> None:
    """MSDOLBY DIGITAL picks DSur / Atmos (seen on an SR6015): step left."""
    from custom_components.marantz_avr import device as device_module

    monkeypatch.setattr(device_module, "_STEP_TIMEOUT", 0.3)
    modes = [
        "STEREO",
        "DOLBY AUDIO-TRUEHD",
        "DOLBY ATMOS",
        "DOLBY AUDIO-TRUEHD+NEURAL:X",
        "MCH STEREO",
        "VIRTUAL",
    ]
    receiver.state["MS"] = "MSSTEREO"
    receiver.state["SYSDA"] = "SYSDA Dolby Atmos - TrueHD"
    _cycle(receiver, modes)
    original = receiver.respond

    def respond(command: str) -> list[str]:
        if command == "MSDOLBY DIGITAL":
            receiver.state["MS"] = "MSDOLBY ATMOS"
            return ["MSDOLBY AUDIO-TRUEHD+DSUR", "MSDOLBY ATMOS"]
        return original(command)

    receiver.respond = respond
    entry = await setup_sr6015(hass, receiver)
    mode = "select.marantz_sr6015_sound_mode"
    receiver.received.clear()
    await _call(hass, "select", "select_option", entity_id=mode, option="Dolby Audio")
    sent = [c for c in receiver.received if c.startswith("MS") and c != "MS?"]
    assert sent == ["MSDOLBY DIGITAL", "MSLEFT"]
    assert hass.states.get(mode).state == "Dolby Audio"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_step_right_from_native(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    modes = ["STEREO", "DTS SURROUND", "DTS+DSUR", "DTS+NEURAL:X", "DTS+VIRTUAL:X"]
    receiver.state["MS"] = "MSDTS SURROUND"
    receiver.state["SYSDA"] = "SYSDA DTS"
    _cycle(receiver, modes)
    entry = await setup_sr6015(hass, receiver)
    mode = "select.marantz_sr6015_sound_mode"
    receiver.received.clear()
    await _call(
        hass, "select", "select_option", entity_id=mode, option="DTS + Virtual:X"
    )
    sent = [c for c in receiver.received if c.startswith("MS") and c != "MS?"]
    assert sent == ["MSRIGHT", "MSRIGHT", "MSRIGHT"]
    assert hass.states.get(mode).state == "DTS + Virtual:X"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_hidden_modes_option(hass: HomeAssistant, receiver: FakeReceiver) -> None:
    entry = await setup_sr6015(
        hass, receiver, options={"hidden_sound_modes": ["Virtual", "Auto"]}
    )
    shown = entry.runtime_data.shown_sound_modes()
    assert "Virtual" not in shown
    assert "Auto" not in shown
    assert "Multi Ch In" in shown
    await hass.config_entries.async_unload(entry.entry_id)
