"""Tests for the paced (send-and-wait) mode of the protocol client."""

from __future__ import annotations

import asyncio
import itertools

import pytest

from custom_components.marantz_avr.protocol import (
    MarantzClient,
    Pacing,
    reply_prefix,
    tcp_opener,
)

from .fake_receiver import FakeReceiver

PACING = Pacing(
    gap=0.05, query_timeout=0.3, multi_response_delay=0.1, power_on_delay=0.4
)
SLACK = 0.01  # timer resolution


async def _client(receiver: FakeReceiver) -> MarantzClient:
    client = MarantzClient(tcp_opener("127.0.0.1", receiver.port), pacing=PACING)
    await client.start(timeout=5)
    await client.drain()
    receiver.received_at.clear()
    return client


async def _settle(client: MarantzClient) -> None:
    """Wait for the queue, then for the receiver to read the last write."""
    await client.drain()
    await asyncio.sleep(0.05)


def _times(receiver: FakeReceiver) -> dict[str, float]:
    return {command: at for at, command in receiver.received_at}


@pytest.mark.parametrize(
    ("command", "prefix"),
    [
        ("PW?", "PW"),
        ("PSMULTEQ: ?", "PSMULTEQ:"),
        ("PSTONE CTRL ?", "PSTONE CTRL"),
        ("DIM ?", "DIM"),
        ("SYMO", "SYMO"),
        ("MVUP", None),
        ("PSDYNEQ ON", None),
    ],
)
def test_reply_prefix(command: str, prefix: str | None) -> None:
    assert reply_prefix(command) == prefix


async def test_minimum_gap(receiver: FakeReceiver) -> None:
    client = await _client(receiver)
    await client.send("MUON", "MUOFF", "ECO?", "DIM ?", "SDAUTO")
    await _settle(client)
    times = [at for at, _ in receiver.received_at]
    assert len(times) == 5
    assert all(b - a >= PACING.gap - SLACK for a, b in itertools.pairwise(times))
    await client.stop()


async def test_query_waits_for_reply_or_timeout(receiver: FakeReceiver) -> None:
    client = await _client(receiver)
    original = receiver.respond
    receiver.respond = lambda c: [] if c == "PSDIRAC ?" else original(c)
    assert await client.ask("ECO?") == "ECOAUTO"
    assert await client.ask("PSDIRAC ?") is None
    await client.ask("MUON")
    await _settle(client)
    times = _times(receiver)
    # The unanswered query holds the line for the full timeout.
    assert times["MUON"] - times["PSDIRAC ?"] >= PACING.query_timeout - SLACK
    await client.stop()


async def test_only_one_query_in_flight(receiver: FakeReceiver) -> None:
    client = await _client(receiver)
    original = receiver.respond
    replies: list[tuple[str, int]] = []

    def respond(command: str) -> list[str]:
        # Record how many commands the receiver had seen when it answered.
        replies.append((command, len(receiver.received)))
        return original(command)

    receiver.respond = respond
    await client.send("ECO?", "DIM ?", "STBY?", "MV?")
    await client.drain()
    # Each command arrived only after the previous one had been answered.
    assert [n for _, n in replies] == list(range(replies[0][1], replies[0][1] + 4))
    await client.stop()


async def test_hold_after_power_on(receiver: FakeReceiver) -> None:
    client = await _client(receiver)
    await client.send("ZMON", "MU?")
    await client.drain()
    times = _times(receiver)
    assert times["MU?"] - times["ZMON"] >= PACING.power_on_delay - SLACK
    await client.stop()


async def test_multi_response_query_not_waited(receiver: FakeReceiver) -> None:
    client = await _client(receiver)
    await client.send("CV?", "MU?")
    await client.drain()
    times = _times(receiver)
    assert times["MU?"] - times["CV?"] >= PACING.multi_response_delay - SLACK
    assert client.state["CVFL"] == "50"
    await client.stop()


async def test_volume_sets_coalesce(receiver: FakeReceiver) -> None:
    client = await _client(receiver)
    original = receiver.respond
    receiver.respond = lambda c: [] if c == "PSDIRAC ?" else original(c)
    # While the unanswered query holds the line, the slider moves.
    await client.send("PSDIRAC ?")
    await asyncio.sleep(0.02)
    await client.send("MV40", "MV41", "MV415", "MV42")
    await _settle(client)
    assert [c for c in receiver.received if c.startswith("MV")] == ["MV42"]
    await client.stop()


async def test_duplicate_queries_dropped(receiver: FakeReceiver) -> None:
    client = await _client(receiver)
    await client.send("PSDIRAC ?")
    await asyncio.sleep(0.02)
    await client.send("ECO?", "ECO?", "ECO?")
    await client.drain()
    assert receiver.received.count("ECO?") == 1
    await client.stop()


async def test_request_timeout_counts_from_send(receiver: FakeReceiver) -> None:
    client = await _client(receiver)
    original = receiver.respond
    receiver.respond = lambda c: [] if c == "PSDIRAC ?" else original(c)
    await client.send("PSDIRAC ?")
    # Queued behind a 0.3 s query, yet answered: the 0.2 s timeout starts
    # only when PW? is written.
    line = await client.request("PW?", "PW", timeout=0.2)
    assert line == "PWON"
    await client.stop()


async def test_queue_cleared_on_disconnect(receiver: FakeReceiver) -> None:
    client = MarantzClient(
        tcp_opener("127.0.0.1", receiver.port),
        pacing=PACING,
        reconnect_interval=0.05,
    )
    await client.start(timeout=5)
    await client.drain()
    original = receiver.respond
    receiver.respond = lambda c: [] if c == "PSDIRAC ?" else original(c)
    await client.send("PSDIRAC ?")
    pending = asyncio.ensure_future(client.ask("ECO?"))
    await asyncio.sleep(0.02)
    await receiver.disconnect_all()
    with pytest.raises(Exception):  # noqa: B017
        await asyncio.wait_for(pending, 2)
    await client.stop()
