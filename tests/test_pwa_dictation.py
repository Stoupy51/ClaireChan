""" Dictating to the hub from the phone page: a real hub and a real browser, a tone standing in for the microphone
and a count of seconds for Parakeet. """
# Imports
import asyncio
import json
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from statistics import median

import numpy as np
import pytest
import stouputils as stp
import uvicorn
from pwa_pages import Devtools, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, opened
from waiting import eventually

from clairechan.hub.ears import RATE, Samples
from clairechan.hub.server import create_app
from clairechan.hub.store import Store

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
WORDS: tuple[str, ...] = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten") * 12
PAGE: str = """
window.__errors = [];
addEventListener("error", (event) => window.__errors.push(String(event.message)));
addEventListener("unhandledrejection", (event) => window.__errors.push(String(event.reason)));
localStorage.setItem("claire.token", TOKEN);
localStorage.setItem("claire.lang", "en");
window.__sent = [];
window.__dictations = [];
window.__tracks = [];
window.WebSocket = class extends WebSocket {
	constructor(url) {
		super(url);
		if (url.includes("/ws/client")) window.__socket = this;
		else window.__dictations.push(this);
	}
	send(data) {
		if (this === window.__socket) window.__sent.push(JSON.parse(data));
		super.send(data);
	}
};
Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: async () => {
	if (window.__refuse) throw new DOMException("refused", "NotAllowedError");
	const context = new AudioContext();
	const tone = context.createOscillator();
	const microphone = context.createMediaStreamDestination();
	tone.connect(microphone);
	tone.start();
	// Silent until the finger lifts, as the page's own context is: a real microphone needs no gesture
	context.resume();
	addEventListener("pointerup", () => context.resume());
	window.__tracks.push(...microphone.stream.getTracks());
	return microphone.stream;
} } });
"""
WAVE_STEPS: str = """new Promise((resolve) => {
	const bar = document.querySelector("#dictation-wave i");
	const places = [];
	const frame = () => {
		places.push(bar.getBoundingClientRect().x);
		if (places.length < 40) requestAnimationFrame(frame);
		else resolve(places.slice(1).map((x, index) => places[index] - x).filter((step) => step > 0.01));
	};
	requestAnimationFrame(frame);
})"""
""" How far the oldest bar of the wave moves left from one frame to the next, when it moves. """


# Functions
class CountingEars:
	""" Hears four words a second of sound, and puts a full stop to a finished dictation. """

	def __call__(self, samples: Samples) -> str:
		assert samples.dtype == np.float32
		return " ".join(WORDS[:int(4 * len(samples) / RATE)])

	def correct(self, text: str) -> str:
		return f"{text}."


class RewritingEars(CountingEars):
	""" Writes its first word another way each time it hears, as Parakeet changes its mind about one said before. """
	def __init__(self) -> None:
		self.hearings = 0

	def __call__(self, samples: Samples) -> str:
		self.hearings += 1
		return super().__call__(samples).replace("one", "One," if self.hearings % 2 else "one", 1)


@contextmanager
def dictating(
	chrome: Devtools, store: Store, tmp_path: Path, *, touch: bool = True, ears: type[CountingEars] = CountingEars,
) -> Generator[Gestures]:
	""" The page of a phone, its draft "Ask to review.", the cursor after "Ask", on a hub that answers on the loopback. """
	app = create_app(store, ["127.0.0.0/8"], ears(), machines=tmp_path / "machines.toml")
	server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
	# The loop of the hub's Linux server: Windows' own one sometimes never finishes closing a socket the page holds
	running = threading.Thread(target=asyncio.run, args=(server.serve(),), kwargs={"loop_factory": asyncio.SelectorEventLoop})
	running.start()
	try:
		eventually(lambda: server.started, "the hub to listen")
		port = server.servers[0].sockets[0].getsockname()[1]
		with opened(chrome, serve({}, ""), touch=touch) as page:
			script = PAGE.replace("TOKEN", json.dumps(store.pair("phone", "client")))
			page.call("Page.enable")
			page.call("Page.addScriptToEvaluateOnNewDocument", {"source": script})
			loaded(page, f"http://127.0.0.1:{port}/")
			eventually(lambda: page.run("window.__socket.readyState === 1 && !document.getElementById('composer').hidden"), "the hub")
			page.run("""(() => {
				const text = document.getElementById("text");
				text.value = "Ask to review.";
				text.setSelectionRange(3, 3);
			})()""")
			yield page
	finally:
		server.should_exit = True
		running.join()


def button(name: str) -> str:
	return f'document.getElementById("{name}")'


def seen(page: Gestures) -> JsonDict:
	seen = page.run("""(() => {
		const shown = (id) => document.getElementById(id)?.checkVisibility() ?? false;
		return {
			dictating: shown("dictation"), writing: shown("text"), live: document.getElementById("dictated")?.innerText ?? "",
			bars: document.querySelectorAll("#dictation-wave i").length, draft: document.getElementById("text").value,
			microphone: window.__tracks.map((track) => track.readyState), errors: window.__errors,
			focused: document.activeElement.id === "text",
		};
	})()""")
	assert stp.is_generic_instance(seen, dict[str, object])
	return seen


def heard(page: Gestures, words: int) -> str:
	""" The words shown live once there are at least `words` of them. """
	def found() -> str:
		live = str(seen(page)["live"])
		return live if set(live.split()) >= set(WORDS[:words]) else ""

	return str(eventually(found, f"{words} words to show live, the page showing {seen(page)}"))


def test_words_show_as_they_are_said_then_go_at_the_cursor(chrome: Devtools, store: Store, tmp_path: Path) -> None:
	with dictating(chrome, store, tmp_path) as page:
		page.press(button("mic"))
		live = heard(page, 4)
		during = seen(page)
		# Taps that follow the first one too closely are taken for it
		eventually(lambda: int(str(seen(page)["bars"])) > 6, "half a second of sound")
		steps = page.run(WAVE_STEPS)
		page.press(button("dictation-finish"))
		eventually(lambda: not seen(page)["dictating"], "the dictation to end")
		after = seen(page)

	# A bar and its gap are 4 px: the wave slides them in over the frames rather than jumping by one
	assert stp.is_generic_instance(steps, list[float | int])
	assert median(steps) < 3, steps
	assert live.startswith("Ask one two three four")
	assert live.endswith("to review.")
	assert (during["dictating"], during["writing"], during["draft"]) == (True, False, "Ask to review.")
	assert str(after["draft"]).startswith("Ask one two three four")
	assert str(after["draft"]).endswith(". to review.")
	assert (after["writing"], after["focused"], after["microphone"], after["errors"]) == (True, True, ["ended"], [])


def test_words_already_shown_do_not_fade_in_again_when_an_earlier_one_is_rewritten(
	chrome: Devtools, store: Store, tmp_path: Path,
) -> None:
	with dictating(chrome, store, tmp_path, ears=RewritingEars) as page:
		page.run("""(() => {
			const box = document.getElementById("dictated");
			window.__faded = [];
			const record = () => window.__faded.push(box.querySelector(".fresh")?.textContent ?? "");
			new MutationObserver(record).observe(box, { childList: true });
		})()""")
		page.press(button("mic"))
		heard(page, 8)
		faded = page.run("window.__faded")

	assert stp.is_generic_instance(faded, list[str])
	assert sum("two" in each for each in faded) == 1, faded


def test_cancelling_keeps_the_draft_and_frees_the_microphone(chrome: Devtools, store: Store, tmp_path: Path) -> None:
	with dictating(chrome, store, tmp_path) as page:
		page.press(button("mic"))
		heard(page, 3)
		page.press(button("dictation-cancel"))
		eventually(lambda: not seen(page)["dictating"], "the dictation to end")
		after = seen(page)

	assert (after["draft"], after["microphone"], after["errors"]) == ("Ask to review.", ["ended"], [])


def test_the_send_button_writes_then_sends_the_message(chrome: Devtools, store: Store, tmp_path: Path) -> None:
	with dictating(chrome, store, tmp_path) as page:
		page.press(button("mic"))
		heard(page, 4)
		page.press(button("dictation-send"))
		sent = eventually(lambda: page.run('window.__sent.filter((each) => each.kind === "prompt")'), "the prompt")
		after = seen(page)

	assert stp.is_generic_instance(sent, list[dict[str, object]])
	assert str(sent[0]["text"]).startswith("Ask one two three four")
	assert str(sent[0]["text"]).endswith(". to review.")
	assert (after["draft"], after["errors"]) == ("", [])


def test_a_press_held_dictates_until_it_is_released(chrome: Devtools, store: Store, tmp_path: Path) -> None:
	with dictating(chrome, store, tmp_path) as page:
		page.press(button("thread"))
		x, y = page.middle(button("mic"))
		page.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
		heard(page, 4)
		page.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
		eventually(lambda: not seen(page)["dictating"], "the release to end the dictation")
		after = seen(page)

	assert str(after["draft"]).startswith("Ask one two three four")
	assert after["errors"] == []


def test_a_press_held_on_a_page_never_touched_keeps_dictating_once_released(chrome: Devtools, store: Store, tmp_path: Path) -> None:
	with dictating(chrome, store, tmp_path) as page:
		x, y = page.middle(button("mic"))
		page.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
		# No sound yet: the browser plays none before the finger lifts
		page.run("window.__pressed = performance.now()")
		eventually(lambda: page.run("window.__tracks.length && performance.now() - window.__pressed > 600"), "the press to be a hold")
		page.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
		heard(page, 4)
		assert seen(page)["errors"] == []


def test_a_connection_that_drops_mid_dictation_loses_no_word(chrome: Devtools, store: Store, tmp_path: Path) -> None:
	with dictating(chrome, store, tmp_path, touch=False) as page:
		page.press(button("mic"))
		heard(page, 4)
		page.run("window.__dictations[0].close()")
		eventually(lambda: page.run("window.__dictations[1]?.readyState === 1"), "the page to connect again")
		heard(page, 10)
		page.press(button("dictation-finish"))
		eventually(lambda: not seen(page)["dictating"], "the dictation to end")
		after = seen(page)

	assert str(after["draft"]).startswith("Ask one two three four five six seven eight nine ten")
	assert after["errors"] == []


def test_a_long_dictation_shows_every_word_past_what_is_transcribed_again(
	chrome: Devtools, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr("clairechan.hub.ears.SETTLE_BYTES", 2 * 2 * RATE)
	with dictating(chrome, store, tmp_path) as page:
		page.press(button("mic"))
		# The words of a stretch start over at "one" once it is settled: more than one "one" shows the stretches joined
		eventually(lambda: str(seen(page)["live"]).split().count("one") > 1, "a first stretch to be settled")
		assert seen(page)["errors"] == []


def test_a_refused_microphone_says_so_and_leaves_the_message_box(chrome: Devtools, store: Store, tmp_path: Path) -> None:
	with dictating(chrome, store, tmp_path) as page:
		page.run("window.__refuse = true")
		page.press(button("mic"))
		eventually(lambda: page.run('document.getElementById("thread").innerText.includes("microphone is refused")'), "the notice")
		after = seen(page)

	assert (after["dictating"], after["writing"], after["draft"], after["errors"]) == (False, True, "Ask to review.", [])

