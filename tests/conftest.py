"""Fixtures for Marantz AVR tests."""

from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest

from .fake_receiver import FakeReceiver


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations."""
    return


@pytest.fixture
async def receiver(socket_enabled) -> AsyncGenerator[FakeReceiver]:
    """Start a fake receiver."""
    fake = FakeReceiver()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture(autouse=True)
def fast_command_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    """Speed up tests by shortening the inter-command delay."""
    from custom_components.marantz_avr import protocol

    monkeypatch.setattr(protocol, "COMMAND_INTERVAL", 0.002)
    monkeypatch.setattr(protocol, "POWER_ON_DELAY", 0.01)


@pytest.fixture(autouse=True)
def fast_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Speed up the FY21 profile's paced timing in integration tests."""
    from dataclasses import replace

    from custom_components.marantz_avr import profiles
    from custom_components.marantz_avr.protocol import Pacing

    fast = replace(
        profiles.FY21,
        pacing=Pacing(
            gap=0.002,
            query_timeout=0.05,
            multi_response_delay=0.01,
            power_on_delay=0.02,
        ),
    )
    monkeypatch.setattr(profiles, "FY21", fast)
    monkeypatch.setitem(profiles.PROFILES, fast.key, fast)
