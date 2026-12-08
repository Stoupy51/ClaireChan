""" The push to talk keys, read directly or by the elevated relay, which only ever reads the keys her shortcuts ask for. """
# Imports
import ctypes
import logging
import mmap
import threading
from collections.abc import Iterator

import pytest

from clairechan.voice import push_to_talk
from clairechan.voice.push_to_talk import (
	CLOSE_KEY_SLOT,
	CTRL,
	DOWN,
	KEYS_PER_SLOT,
	PRESSED,
	PUSH_TO_TALK_SLOT,
	SEEN,
	STATE_SIZE,
	TICK,
	held,
	kernel32,
	watch,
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


def ctrl_marks(
	shortcut: tuple[int, ...], polls: list[set[int]], monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[bool], list[bool]]:
	""" Whether `watch` has Ctrl marked after each of its polls, each given the keys down then, and at each of its calls. """
	ctrl_held = threading.Event()
	marks: list[bool] = []
	remaining = iter(polls)
	down = next(remaining)

	def key_state(key: int) -> int:
		return DOWN if key in down else 0

	def next_poll(_seconds: float) -> None:
		nonlocal down
		marks.append(ctrl_held.is_set())
		down = next(remaining)

	calls: list[bool] = []

	def pressed() -> None:
		calls.append(ctrl_held.is_set())

	monkeypatch.setattr(ctypes.windll.user32, "GetAsyncKeyState", key_state)
	monkeypatch.setattr(push_to_talk.time, "sleep", next_poll)
	with pytest.raises(StopIteration):
		watch(lambda: shortcut, threading.Event(), ctrl_held, pressed)
	return marks, calls


def test_ctrl_joining_the_keys_marks_that_press_until_the_next_one(mappings: None, monkeypatch: pytest.MonkeyPatch) -> None:
	polls = [{129}, {129, CTRL}, {129}, set[int](), {129}, set[int]()]
	marks, calls = ctrl_marks((129,), polls, monkeypatch)
	assert marks == [False, True, True, True, False, False]
	# The press, Ctrl joining it, then the next press
	assert calls == [False, True, False]


def test_ctrl_held_before_the_keys_marks_their_press_at_once(mappings: None, monkeypatch: pytest.MonkeyPatch) -> None:
	assert ctrl_marks((129,), [{129, CTRL}, {129, CTRL}, set[int]()], monkeypatch)[1] == [True]


def test_a_shortcut_that_holds_ctrl_itself_is_never_marked(mappings: None, monkeypatch: pytest.MonkeyPatch) -> None:
	assert ctrl_marks((CTRL, 130), [{CTRL, 130}, set[int]()], monkeypatch)[0] == [False, False]


@pytest.mark.skipif(bool(ctypes.windll.shell32.IsUserAnAdmin()),reason="a state made elevated is owned by the administrators")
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

