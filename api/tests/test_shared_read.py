"""However many ask at once, two readings serve them, and each answer was begun after its question."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest

from app.services import shared_read
from app.services.shared_read import shared_json


class Reader:
    """Counts its readings; each one waits to be let go and answers the value it began with."""

    def __init__(self) -> None:
        self.value = 0
        self.readings = 0
        self.go = threading.Semaphore(0)

    def __call__(self) -> dict:
        self.readings += 1
        began_with = self.value
        assert self.go.acquire(timeout=5)
        if began_with < 0:
            raise RuntimeError("unreadable")
        return {"value": began_with}

    async def begun(self, readings: int) -> None:
        while self.readings < readings:
            await asyncio.sleep(0.001)


def _ask(reader: Reader, question: str = "q") -> asyncio.Task:
    return asyncio.create_task(shared_json("activity", question, reader))


@pytest.fixture(autouse=True)
def _nothing_stays():
    yield
    assert not shared_read._reading and not shared_read._next


@pytest.mark.asyncio
async def test_many_at_once_are_served_by_two_readings_and_none_misses_what_was_written_before():
    reader = Reader()
    first = _ask(reader)
    await reader.begun(1)
    reader.value = 1
    later = [_ask(reader) for _ in range(50)]
    await asyncio.sleep(0.01)
    assert reader.readings == 1
    reader.go.release(2)
    assert json.loads((await first).body) == {"value": 0}
    assert {bytes((await one).body) for one in later} == {b'{"value":1}'}
    assert reader.readings == 2


@pytest.mark.asyncio
async def test_other_questions_do_not_wait():
    slow, quick = Reader(), Reader()
    waiting = _ask(slow, "slow")
    await slow.begun(1)
    quick.go.release()
    assert json.loads((await asyncio.wait_for(_ask(quick, "quick"), 1)).body) == {"value": 0}
    slow.go.release()
    await waiting


@pytest.mark.asyncio
async def test_a_failure_reaches_those_who_asked_and_nobody_after():
    reader = Reader()
    reader.value = -1
    failing = _ask(reader)
    await reader.begun(1)
    reader.value = 2
    after = _ask(reader)
    reader.go.release(2)
    with pytest.raises(RuntimeError):
        await failing
    assert json.loads((await after).body) == {"value": 2}


@pytest.mark.asyncio
async def test_one_who_leaves_takes_the_answer_from_nobody():
    reader = Reader()
    first = _ask(reader)
    await reader.begun(1)
    leaving, staying = _ask(reader), _ask(reader)
    await asyncio.sleep(0)
    first.cancel()
    leaving.cancel()
    reader.go.release(2)
    assert (await staying).status_code == 200
    assert reader.readings == 2


@pytest.mark.asyncio
async def test_a_reading_that_hangs_does_not_hold_those_who_come_after(monkeypatch):
    monkeypatch.setattr(shared_read, "WAIT_FOR_READING_SECONDS", 0.05)
    hangs, reader = Reader(), Reader()
    first = _ask(hangs)
    await hangs.begun(1)
    reader.go.release()
    assert json.loads((await asyncio.wait_for(_ask(reader), 2)).body) == {"value": 0}
    slow = _ask(reader)
    await reader.begun(2)
    hangs.go.release()
    await first
    assert len(shared_read._reading) == 1
    reader.go.release()
    await slow


@pytest.mark.asyncio
async def test_questions_in_turn_are_each_read():
    reader = Reader()
    for n in range(3):
        reader.value = n
        reader.go.release()
        assert json.loads((await _ask(reader)).body) == {"value": n}
