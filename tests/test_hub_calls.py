""" Voice calls: who speaks when, what the session is handed, and what is left of the call in the history. The sound is its own
transcript, a zero being silence, so that only the turns of the call are at stake. """
# Imports
import json
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from hub_clients import EchoEars, receive_until, runner, send
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan.claude_code import talk
from clairechan.hub.calls import CALL_URL, TAKEN, UNAVAILABLE, Phone
from clairechan.hub.calls.mouth import Sound
from clairechan.hub.ears import BYTES_S, PAUSED_BYTES, Samples
from clairechan.hub.security import UNAUTHORIZED
from clairechan.hub.server import Hub, create_app
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_hub

# Constants
FAKE_TALKER: Path = Path(__file__).with_name("fake_talker.py")
AT_ONCE: int = 10_000_000
""" A rate of samples that plays any line in no time. """
FOR_LONG: int = 1
""" A rate of samples that has a line last for longer than any test. """


# Classes
class CallEars(EchoEars):
	""" Hears the bytes of the sound as text, whatever the silence around. """

	def __call__(self, samples: Samples) -> str:
		return super().__call__(samples).replace("\0", "").strip()


class Calls:
	""" A hub whose calls are played by fakes, with one conversation of the PC. """

	def __init__(self, store: Store, folder: Path) -> None:
		self.store, self.told_file = store, folder / "told.jsonl"
		phone = Phone({}, self.say, lambda: hears)
		app = create_app(store, ["127.0.0.0/8"], CallEars(), machines=folder / "machines.toml", phone=phone)
		self.client = TestClient(app, client=("127.0.0.1", 50000))
		self.hub: Hub = app.state.hub
		self.token = store.pair("phone", "client")
		conversation = store.create("The site")
		conversation.runner = "pc"
		store.save(conversation)
		self.conversation = conversation.id
		self.rate = AT_ONCE
		self.lines: list[tuple[str, str]] = []
		""" The lines she said, after the language of the voice that did. """

	def say(self, text: str, language: str) -> Sound:
		self.lines.append((language, text))
		return Sound(bytes(2 * len(text)), self.rate)

	@contextmanager
	def call(self, options: str = "&resumed=true") -> Generator[WebSocketTestSession]:
		url = f"{CALL_URL}?token={self.token}&conversation={self.conversation}&language=en{options}"
		with self.client.websocket_connect(url) as socket:
			yield socket
			socket.close()
			eventually(lambda: not self.hub.calls, "the end of the call")

	@property
	def told(self) -> list[str]:
		""" What the model was told, its opening left out. """
		return [json.loads(line) for line in self.told_file.read_text(encoding="utf-8").splitlines()][1:]

	@property
	def history(self) -> list[tuple[str, str]]:
		return [(str(event["kind"]), str(event.get("text", ""))) for event in self.store.events(self.conversation)]


# Functions
@pytest.fixture
def calls(store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Calls]:
	calls = Calls(store, tmp_path)

	def helper(_prompt: str, _model: str) -> list[str]:
		return [sys.executable, str(FAKE_TALKER), str(calls.told_file)]

	monkeypatch.setattr(talk.stream, "helper", helper)
	with calls.client:
		yield calls


def hears(samples: Samples, *, over_her: bool) -> bool:
	return bool(np.any(samples))


def quiet(socket: WebSocketTestSession, seconds: float) -> None:
	for _ in range(round(seconds * 10)):
		socket.send_bytes(bytes(BYTES_S // 10))


def say(socket: WebSocketTestSession, text: str) -> str:
	""" Says the text, then stays silent for long enough to be done. Gives what the hub heard. """
	socket.send_bytes(text.encode().ljust(len(text) + len(text) % 2))
	quiet(socket, 0.3)
	heard = until(socket, "heard")
	quiet(socket, 2)
	return str(heard["text"])


def until(socket: WebSocketTestSession, kind: str) -> JsonDict:
	""" The next message of a kind, the others and her sounds being skipped. """
	while True:
		message = socket.receive()
		if message["type"] == "websocket.close":
			raise WebSocketDisconnect(message["code"])
		if (text := message.get("text")) and (told := json.loads(text))["kind"] == kind:
			return told


def test_a_call_answers_what_the_user_says_and_leaves_both_in_the_history(calls: Calls) -> None:
	with calls.call("") as socket:
		assert until(socket, "said")["text"] == "Hi, I'm listening."
		assert say(socket, "where are we") == "where are we"
		assert until(socket, "said")["text"] == "You said where are we."

	assert calls.history == [
		("her_voice", "Hi, I'm listening."),
		("user_voice", "where are we"),
		("her_voice", "You said where are we."),
		("call_ended", ""),
	]


def test_each_line_is_said_by_the_voice_of_its_language_whatever_that_of_the_page(calls: Calls) -> None:
	calls.store.add_event(calls.conversation, "prompt", {"text": "Corrige le menu, il reste bleu."})
	with calls.call("") as socket:
		until(socket, "said")
		for question in ("where are we", "tout est prêt"):
			say(socket, question)
			until(socket, "said")

	assert calls.lines == [("fr", "Oui, je t'écoute."), ("en", "You said where are we."), ("fr", "Parfait."), ("fr", "C'est fini.")]


def test_a_request_goes_to_the_session_with_what_was_said_and_its_end_is_told_aloud(calls: Calls) -> None:
	with runner(calls.client, calls.store.pair("pc", "runner")) as pc, calls.call() as socket:
		say(socket, "the menu stays blue")
		until(socket, "said")
		say(socket, "run the tests")
		prompt = receive_until(pc, "prompt")
		until(socket, "said")
		send(pc, to_hub.Event(conversation=calls.conversation, event=to_hub.Reply(text="2 passed")))
		eventually(lambda: quiet(socket, 0.1) or len(calls.told) == 3, "the model to be told of the reply")
		assert until(socket, "said")["text"] == "The session is done."

	assert "User: the menu stays blue\nClaire: You said the menu stays blue." in str(prompt["text"])
	assert str(prompt["text"]).endswith("Run the tests.")
	assert ("prompt", "Run the tests.") in calls.history
	assert "2 passed" in calls.told[-1]


def test_the_user_cuts_her_off_with_words_and_not_by_showing_they_listen(calls: Calls) -> None:
	calls.rate = FOR_LONG
	with calls.call() as socket:
		say(socket, "tell me everything")
		until(socket, "said")
		socket.send_bytes(b"mm-hmm")
		quiet(socket, 0.3)
		assert until(socket, "duck")["on"]
		assert not until(socket, "duck")["on"]
		quiet(socket, 1)

		assert say(socket, "no, wait") == "no, wait"
		eventually(lambda: len(calls.told) == 2, "the model to be told of the cut")

	assert "they heard only: nothing" in calls.told[1]
	assert ("her_voice", "You said tell me everything.") not in calls.history


@pytest.mark.parametrize("start", [b"add a page", b"add a page".ljust(PAUSED_BYTES + 2, b"\0")], ids=["short", "settled"])
def test_a_user_who_goes_on_after_a_pause_is_answered_once_for_the_whole(calls: Calls, start: bytes) -> None:
	with calls.call() as socket:
		socket.send_bytes(start)
		quiet(socket, 0.3)
		until(socket, "heard")
		assert say(socket, " for the prices") == "add a page for the prices"
		assert until(socket, "said")["text"] == "You said add a page for the prices."

	assert [kind for kind, _ in calls.history].count("user_voice") == 1


def test_a_call_with_a_sister_session_leaves_its_steps_followed(calls: Calls) -> None:
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Tests", "state": "running", "session": "s1"}
	with runner(calls.client, calls.store.pair("pc", "runner")) as pc:
		pc.send_json({**child, "start": 0, "events": [{"kind": "prompt", "text": "Run them."}, {"kind": "said", "text": "I do."}]})
		eventually(lambda: calls.store.events("child-ab12"), "the sister session")
		calls.conversation = "child-ab12"
		with calls.call() as socket:
			say(socket, "where are we")
			until(socket, "said")
			pc.send_json({**child, "start": 2, "events": [{"kind": "reply", "text": "They pass."}]})
			eventually(lambda: quiet(socket, 0.1) or "They pass." in calls.told[-1], "the model to be told of the reply")

	kinds = [kind for kind, _ in calls.history]
	assert kinds[:3] == ["prompt", "said", "user_voice"]
	assert {"her_voice", "reply", "call_ended"} <= set(kinds)


def test_she_hangs_up_once_the_user_says_goodbye(calls: Calls) -> None:
	with calls.call() as socket, pytest.raises(WebSocketDisconnect) as closed:
		say(socket, "goodbye")
		until(socket, "nothing more")
	assert closed.value.code == 1000


def test_a_call_is_refused_without_a_token_or_a_conversation(calls: Calls) -> None:
	token, calls.token = calls.token, "stolen"
	with calls.call() as socket, pytest.raises(WebSocketDisconnect) as unauthorized:
		until(socket, "ready")
	calls.token, calls.conversation = token, "missing"
	with calls.call() as socket, pytest.raises(WebSocketDisconnect) as missing:
		until(socket, "ready")

	assert (unauthorized.value.code, missing.value.code) == (UNAUTHORIZED, UNAVAILABLE)


def test_the_last_device_that_calls_takes_the_call_over_and_it_holds_the_updates_back(calls: Calls) -> None:
	with calls.call() as phone:
		with calls.call() as tablet:
			with pytest.raises(WebSocketDisconnect) as taken:
				until(phone, "nothing more")
			until(tablet, "ready")
			assert calls.client.portal
			assert calls.client.portal.call(calls.hub.working, "server")
		phone.close()
		eventually(lambda: calls.history.count(("call_ended", "")) == 2, "the end of both calls")

	assert taken.value.code == TAKEN

