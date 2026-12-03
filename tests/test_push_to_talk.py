""" The push to talk keys, read directly or by the elevated relay, which only ever reads the keys her shortcuts ask for. """
# Imports
import ctypes
import logging
import mmap
from collections.abc import Iterator

import pytest

from clairechan.voice import push_to_talk
from clairechan.voice.push_to_talk import (
	CLOSE_KEY_SLOT,
	KEYS_PER_SLOT,
	PRESSED,
	PUSH_TO_TALK_SLOT,
	SEEN,
	STATE_SIZE,
	TICK,
	held,
	kernel32,
)


# Functions
@pytest.fixture
def mappings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
	""" Shared memories of their own, so that a running ClaireChan is not touched, with no key down for Windows. """
	monkeypatch.setattr(push_to_talk, "REQUESTS_MAPPING", f"ClaireChanKeysTest{id(monkeypatch)}")
	monkeypatch.setattr(push_to_talk, "STATE_MAPPING", f"ClaireChanKeysStateTest{id(monkeypatch)}")
	def none_down(_key: int) -> int:
		return 0

	monkeypatch.setattr(ctypes.windll.user32, "GetAsyncKeyState", none_down)
	push_to_talk.requests.cache_clear()
	push_to_talk.relay_state.cache_clear()
	push_to_talk.warn_untrusted.cache_clear()
	yield
	if push_to_talk.relay_state().view is not None:
		push_to_talk.relay_state().close()
	push_to_talk.requests.cache_clear()
	push_to_talk.relay_state.cache_clear()


def trust(_handle: int) -> bool:
	return True


@pytest.fixture
def state(mappings: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[mmap.mmap]:
	""" The state made here as the relay would make it, and trusted as if an administrator owned it, as tests run not elevated. """
	monkeypatch.setattr(push_to_talk, "owned_by_administrators", trust)
	memory = mmap.mmap(-1, STATE_SIZE, tagname=push_to_talk.STATE_MAPPING)
	yield memory
	memory.close()


def copy(state: mmap.mmap, down: set[int]) -> None:
	""" What the relay does once: reads the keys asked for, marks those down, and stamps its copy. """
	requests = push_to_talk.requests()
	for index in range(2 * KEYS_PER_SLOT):
		key = requests[index]
		state[SEEN + index] = key
		state[PRESSED + index] = int(key in down)
	state[:TICK] = kernel32().GetTickCount64().to_bytes(TICK, "little")


def test_the_relay_is_asked_for_her_shortcuts_keys_only_and_each_in_its_own_slot(state: mmap.mmap) -> None:
	assert held((17, 130), PUSH_TO_TALK_SLOT) is False
	assert held((27,), CLOSE_KEY_SLOT) is False
	assert push_to_talk.requests()[:] == bytes([17, 130, 0, 0, 27, 0, 0, 0])

	copy(state, {17, 130, 65})
	assert held((17, 130), PUSH_TO_TALK_SLOT) is True
	assert held((27,), CLOSE_KEY_SLOT) is False
	assert 65 not in state[SEEN:SEEN + 2 * KEYS_PER_SLOT]


def test_a_key_code_out_of_range_in_the_config_is_never_held_and_never_raises(mappings: None) -> None:
	assert held((300,), PUSH_TO_TALK_SLOT) is False
	assert held((-1,), CLOSE_KEY_SLOT) is False


def test_a_key_the_relay_has_not_read_yet_or_a_relay_that_stopped_holds_nothing(
	state: mmap.mmap, monkeypatch: pytest.MonkeyPatch,
) -> None:
	held((127,), PUSH_TO_TALK_SLOT)
	copy(state, {127, 128})
	assert held((128,), PUSH_TO_TALK_SLOT) is False
	copy(state, {127, 128})
	assert held((128,), PUSH_TO_TALK_SLOT) is True

	now = kernel32().GetTickCount64()
	monkeypatch.setattr(kernel32(), "GetTickCount64", lambda: now + push_to_talk.RELAY_STALE_MS)
	assert held((128,), PUSH_TO_TALK_SLOT) is False
	assert push_to_talk.relay_state().view is None


@pytest.mark.skipif(bool(ctypes.windll.shell32.IsUserAnAdmin()), reason="a state made elevated is owned by the administrators")
def test_a_state_no_administrator_owns_relays_nothing_and_is_told_once(mappings: None, caplog: pytest.LogCaptureFixture) -> None:
	squatted = mmap.mmap(-1, STATE_SIZE, tagname=push_to_talk.STATE_MAPPING)
	held((65,), PUSH_TO_TALK_SLOT)
	copy(squatted, {65})
	with caplog.at_level(logging.WARNING, logger="clairechan"):
		assert held((65,), PUSH_TO_TALK_SLOT) is False
		assert held((65,), PUSH_TO_TALK_SLOT) is False
	assert len(caplog.records) == 1
	assert push_to_talk.relay_state().view is None
	squatted.close()

