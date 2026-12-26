""" A call from the phone page, in a real browser: a tone stands in for the microphone, and the test for the hub that talks. """
# Imports
import json
from collections.abc import Generator
from contextlib import contextmanager

import pytest
from pwa_pages import MICROPHONE, QUESTIONS_MOCK, Devtools, loaded, opened, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
CALLS: str = """
window.__calls = [];
window.__played = [];
const Hub = window.WebSocket;
class Call {
	readyState = 1;
	chunks = [];
	constructor(url) {
		this.options = new URLSearchParams(url.split("?")[1]);
		window.__calls.push(this);
	}
	send(sound) { this.chunks.push(Math.max(...new Int16Array(sound).map(Math.abs))); }
	close(code) { this.closed = code; }
	tell(message) { this.onmessage({ data: JSON.stringify(message) }); }
	speak(text, seconds) {
		this.tell({ kind: "said", text, rate: 16000 });
		this.onmessage({ data: new Int16Array(16000 * seconds).buffer });
	}
}
window.WebSocket = class {
	static OPEN = 1;
	constructor(url) { return url.includes("/ws/call") ? new Call(url) : new Hub(url); }
};
const start = AudioBufferSourceNode.prototype.start;
AudioBufferSourceNode.prototype.start = function (when) {
	window.__played.push({ from: when, to: when + this.buffer.duration });
	start.call(this, when);
};
"""


# Functions
class Phone(Gestures):
	""" The page of a phone, on the conversation c1. """

	def tap_on(self, button: str) -> None:
		self.press(f'document.getElementById("{button}")')

	def hub(self, act: str) -> None:
		""" Has the hub do something on the last call, such as `speak("Hello.", 1)`. """
		self.run(f"window.__calls.at(-1).{act}")

	def reads(self, text: str, node: str = "call-state") -> None:
		eventually(lambda: self.run(f'document.getElementById("{node}").innerText') == text, f"{node} to read {text}")

	def heard(self) -> list[int]:
		""" How loud each piece of sound the last call was sent is. """
		return json.loads(str(self.run("JSON.stringify(window.__calls.at(-1)?.chunks ?? [])")))

	def tell_event(self, event: JsonDict) -> None:
		message = json.dumps({"kind": "event", "conversation": "c1", "event": event})
		self.run(f"window.__socket.onmessage({{ data: {json.dumps(message)} }})")
		self.frames()

	def call_the_hub(self) -> None:
		self.tap_on("call")
		eventually(lambda: self.run("Boolean(window.__calls.at(-1)?.onclose)"), "the page to call the hub")


@contextmanager
def phone(chrome: Devtools, *events: JsonDict) -> Generator[Phone]:
	server = serve({"/api/conversations/c1/events": list(events)}, QUESTIONS_MOCK + CALLS + MICROPHONE)
	with opened(chrome, server, lambda socket: Phone(socket, touch=True)) as page:
		page.as_phone()
		loaded(page, f"http://127.0.0.1:{server.server_port}/")
		eventually(lambda: page.run('document.getElementById("call").checkVisibility()'), "the conversation")
		yield page
		assert page.run("window.__errors") == []


def test_a_call_hears_once_the_hub_is_ready_and_plays_her_lines_one_after_the_other(chrome: Devtools) -> None:
	with phone(chrome) as page:
		page.call_the_hub()
		page.reads("Calling...")
		assert page.heard() == []
		page.hub('tell({ kind: "ready" })')
		page.reads("Listening")
		eventually(lambda: max(page.heard(), default=0) > 1000, "the microphone to reach the hub")

		page.hub('speak("The first line.", 0.5)')
		page.hub('speak("The second one.", 0.5)')
		page.reads("Speaking")
		page.reads("The first line.", "call-line")
		page.reads("The second one.", "call-line")
		page.reads("Listening")
		first, second = json.loads(str(page.run("JSON.stringify(window.__played)")))
		assert second["from"] == pytest.approx(first["to"])

		page.tap_on("call-end")
		assert page.run("window.__calls[0].closed") == 1000
		assert page.run('window.__tracks.every((track) => track.readyState === "ended")')
		assert not page.run('document.getElementById("call-bar").checkVisibility()')


def test_what_the_user_cuts_off_is_played_no_more(chrome: Devtools) -> None:
	with phone(chrome) as page:
		page.call_the_hub()
		page.hub('tell({ kind: "ready" })')
		page.hub('speak("A long story.", 60)')
		page.reads("Speaking")
		page.hub('tell({ kind: "hush" })')
		page.hub('tell({ kind: "heard", text: "stop" })')
		page.reads("Thinking...")
		page.reads("stop", "call-line")


def test_a_muted_microphone_goes_on_sending_a_silence(chrome: Devtools) -> None:
	with phone(chrome) as page:
		page.call_the_hub()
		page.hub('tell({ kind: "ready" })')
		eventually(lambda: max(page.heard(), default=0) > 1000, "the microphone to reach the hub")
		page.tap_on("call-mute")
		page.reads("Microphone off")
		eventually(lambda: page.heard()[-5:] == [0] * 5, "five silent pieces of sound")


def test_a_lost_call_is_taken_up_again_until_another_device_takes_it(chrome: Devtools) -> None:
	with phone(chrome) as page:
		page.call_the_hub()
		page.hub('tell({ kind: "ready" })')
		page.hub("onclose({ code: 1006 })")
		page.reads("Calling...")
		eventually(lambda: page.run("window.__calls.length") == 2, "a second call")
		assert page.run('window.__calls.map((call) => call.options.get("resumed"))') == ["false", "true"]

		page.hub("onclose({ code: 4409 })")
		assert not page.run('document.getElementById("call-bar").checkVisibility()')
		assert "another device" in str(page.run("document.body.innerText"))


@pytest.mark.parametrize("button", ["open-settings", "open-maps", "open-live"])
def test_a_call_is_followed_and_hung_up_from_the_other_pages(chrome: Devtools, button: str) -> None:
	with phone(chrome) as page:
		page.call_the_hub()
		page.hub('tell({ kind: "ready" })')
		page.run(f'document.getElementById("{button}").click()')
		page.frames()
		page.tap_on("call-with")
		assert page.run('document.getElementById("composer").checkVisibility()')

		page.run(f'document.getElementById("{button}").click()')
		page.frames()
		page.tap_on("call-end")
		assert page.run("window.__calls[0].closed") == 1000


def test_a_refused_microphone_ends_the_call_before_it_starts(chrome: Devtools) -> None:
	with phone(chrome) as page:
		page.run("window.__refuse = true")
		page.tap_on("call")
		eventually(lambda: "The microphone is refused" in str(page.run("document.body.innerText")), "the page to tell why")
		assert page.run("window.__calls.length") == 0
		assert not page.run('document.getElementById("call-bar").checkVisibility()')


def test_what_was_said_in_a_call_shows_in_the_thread_without_cutting_the_turn_it_falls_in(chrome: Devtools) -> None:
	history: list[JsonDict] = [
		{"id": 1, "kind": "prompt", "text": "Run the tests", "at": 1}, {"id": 2, "kind": "said", "text": "They all pass.", "at": 2},
	]
	with phone(chrome, *history) as page:
		page.tell_event({"id": 3, "kind": "user_voice", "text": "So, how is it going?", "at": 3})
		page.tell_event({"id": 4, "kind": "her_voice", "text": "Almost done.", "at": 4})
		page.tell_event({"id": 5, "kind": "reply", "text": "They all pass.", "at": 5})
		page.tell_event({"id": 6, "kind": "call_ended", "seconds": 65, "at": 6})

		thread = str(page.run('document.getElementById("thread").innerText'))
		assert thread.count("They all pass.") == 1
		assert thread.index("So, how is it going?") < thread.index("Almost done.") < thread.index("Call ended after 1:05")

