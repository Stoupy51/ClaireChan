""" The videos a reply of the phone page names, played in a real browser from a real hub and the files of a machine. """
# Imports
import asyncio
import json
import shutil
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from pwa_pages import Devtools, opened, serve
from test_pwa_gestures import Gestures
from test_pwa_map_editor import START
from waiting import eventually, eventually_async

from clairechan.hub.server import create_app
from clairechan.hub.store import Store
from clairechan.hub_protocol import connection, to_hub, to_runner, videos

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
CLIP: Path = Path(__file__).with_name("clip.webm")
""" 20 seconds of a test pattern, in 16 kB. """
BUTTONS: str = "[...document.querySelectorAll('.msg.hers button.video')]"
SHOWN: str = f"{BUTTONS}.filter((each) => each.offsetParent).map((each) => each.textContent)"
PLAYER: str = "document.querySelector('dialog.player[open] video')"


# Classes
class Machine:
	""" A runner that only sends the videos it is asked for, and what a test has it say. """
	machine: str = "pc"
	socket: connection.Socket | None = None
	loop: asyncio.AbstractEventLoop | None = None
	conversation: str = ""

	async def handle(self, message: to_runner.Message) -> None:
		pass

	async def connected(self) -> None:
		self.loop = asyncio.get_running_loop()

	def reply(self, text: str) -> None:
		assert self.socket and self.loop
		frame = to_hub.Event(conversation=self.conversation, event=to_hub.Reply(text=text))
		asyncio.run_coroutine_threadsafe(self.socket.send(to_hub.ENCODER.encode(frame).decode()), self.loop).result(10)


# Functions
@contextmanager
def reading(
	chrome: Devtools, folder: Path, events: list[tuple[str, dict[str, object]]], machine: Machine | None = None,
) -> Generator[Gestures]:
	""" A phone on a conversation of a machine that works in `folder`, whose history is `events`. """
	store, machine = Store(folder / "hub.db"), machine or Machine()
	conversation = store.create("Le montage")
	machine.conversation = conversation.id
	conversation.runner, conversation.cwd = machine.machine, str(folder)
	store.save(conversation)
	store.add_events(conversation.id, events)
	kept = {"token": store.pair("phone", "client"), "lang": "en", "current": conversation.id}
	token = store.pair(machine.machine, "runner")
	server = uvicorn.Server(uvicorn.Config(create_app(store, ["127.0.0.0/8"]), host="127.0.0.1", port=0, log_level="warning"))

	def address() -> str:
		return f"127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"

	async def connect() -> None:
		await eventually_async(lambda: server.started, "the hub to listen")
		await connection.serve(machine, f"ws://{address()}/ws/runner", token)

	async def run() -> None:
		connecting = asyncio.create_task(connect())
		await server.serve()
		connecting.cancel()

	running = threading.Thread(target=asyncio.run, args=(run(),), kwargs={"loop_factory": asyncio.SelectorEventLoop})
	running.start()
	try:
		eventually(lambda: machine.socket, "the machine to connect")
		with opened(chrome, serve({}, ""), lambda socket: Gestures(socket, touch=True)) as page:
			page.as_phone()
			page.call("Page.enable")
			page.call("Page.addScriptToEvaluateOnNewDocument", {"source": START.replace("KEPT", json.dumps(kept))})
			page.call("Page.navigate", {"url": f"http://{address()}/"})
			eventually(lambda: page.run(f"{BUTTONS}.length"), "the buttons of the videos")
			yield page
			assert page.run("window.__errors") == []
	finally:
		server.should_exit = True
		running.join()
		store.db.close()


def test_the_videos_a_reply_names_are_offered_once_each_when_the_machine_has_them(chrome: Devtools, tmp_path: Path) -> None:
	for name in ("runs/démo 2.mp4", "out/long.webm", "Essai 100% réel.mp4"):
		(tmp_path / name).parent.mkdir(exist_ok=True)
		shutil.copy(CLIP, tmp_path / name)
	text = (
		"Filmé : `runs/démo 2.mp4`, [la longue](out/long.webm) et « Essai 100% réel.mp4 ». Encore long.webm."
		" « 100% real.mp4 » ressort avec une seule image, D:\\clips\\Ma video.mov est effacée,"
		" et ni https://example.com/x.mp4 ni `*.mp4` ne comptent."
	)
	earlier: list[tuple[str, dict[str, object]]] = [("reply", {"text": "word " * 80}) for _ in range(8)]
	with reading(chrome, tmp_path, [*earlier, ("reply", {"text": text})]) as page:
		offered = ["▶ démo 2.mp4", "▶ long.webm", "▶ Essai 100% réel.mp4"]
		eventually(lambda: page.run(SHOWN) == offered, "a button per file of the machine, none for a name only cited")
		at_end = "(({ scrollHeight, scrollTop, clientHeight }) => scrollHeight - scrollTop - clientHeight < 2)"
		eventually(lambda: page.run(f"{at_end}(document.getElementById('thread'))"), "the thread to stay at its end")

		(tmp_path / "out" / "long.webm").unlink()
		page.press(f"{BUTTONS}[1]")
		eventually(lambda: page.run(f"{BUTTONS}[1].textContent.startsWith('long.webm: ')"), "why the video does not come")


def test_a_video_announced_before_it_is_written_is_offered_once_it_is(chrome: Devtools, tmp_path: Path) -> None:
	machine = Machine()
	with reading(chrome, tmp_path, [("reply", {"text": "Je lance le rendu vers `rendu.webm`."})], machine) as page:
		shutil.copy(CLIP, tmp_path / "rendu.webm")
		machine.reply("Fini : `rendu.webm`.")
		eventually(lambda: page.run(SHOWN) == ["▶ rendu.webm"], "the button under the message that says it is done")


def test_a_video_named_without_its_folder_plays_and_seeks(chrome: Devtools, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(videos, "PIECE_BYTES", 4096)
	folder = tmp_path / "ailleurs" / "Démo montage"
	folder.mkdir(parents=True)
	shutil.copy(CLIP, folder / "clip été.webm")
	(folder / "broken.mp4").write_bytes(b"not a video" * 100)
	events: list[tuple[str, dict[str, object]]] = [
		("tool", {"tool": "Bash", "input": {"command": f'ffprobe "{folder / "clip été.webm"}"'}, "added": 0, "removed": 0}),
		("reply", {"text": "Voilà `clip été.webm`, et `broken.mp4`."}),
	]
	with reading(chrome, tmp_path, events) as page:
		eventually(lambda: page.run(f"{SHOWN}.length") == 2, "the two buttons")
		page.press(f"{BUTTONS}[0]")
		eventually(lambda: page.run(f"{PLAYER}?.currentTime > 0"), "the video to play")
		page.run(f"{PLAYER}.currentTime = 15")
		eventually(lambda: page.run(f"!{PLAYER}.seeking && {PLAYER}.currentTime >= 15"), "the video to go on from there")

		page.press("document.querySelector('dialog.player button')")
		page.press(f"{BUTTONS}[1]")
		eventually(lambda: page.run("document.querySelector('dialog.player [role=alert]')?.textContent"), "why it does not play")

