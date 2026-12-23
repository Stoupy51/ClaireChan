""" A video a conversation names, from the machine that holds it to the phone that plays it. """
# Imports
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner, send
from starlette.testclient import WebSocketTestSession

from clairechan.hub.store import Store
from clairechan.hub_protocol import to_runner, videos


# Functions
def answer(on_machine: WebSocketTestSession) -> None:
	""" Answers the hub as a runner does, with what the folder of the machine holds. """
	asked = receive_until(on_machine, "video")
	for piece in videos.pieces(msgspec.convert(asked, to_runner.Video)):
		send(on_machine, piece)


def test_a_phone_plays_a_video_of_the_machine_that_holds_the_conversation(
	store: Store, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	conversation = store.create("Le site")
	conversation.runner, conversation.cwd = "pc", str(tmp_path)
	store.save(conversation)
	film = bytes(range(256)) * 40
	(tmp_path / "Ma demo.mp4").write_bytes(film)
	(tmp_path / "secrets.toml").write_bytes(b"token")
	monkeypatch.setattr(videos, "PIECE_BYTES", 4096)
	address, headers = f"/api/conversations/{conversation.id}/video", {"Authorization": f"Bearer {phone}"}
	assert client.get(address, params={"path": "Ma demo.mp4"}).status_code == 401
	assert client.get(address, params={"path": "Ma demo.mp4"}, headers=headers).status_code == 503

	with ThreadPoolExecutor() as pool, runner(client, pc) as on_pc:
		for path, expected in (("Ma demo.mp4", 200), (str(tmp_path / "Ma demo.mp4"), 200), ("secrets.toml", 404), ("gone.mp4", 404)):
			asking = pool.submit(client.get, address, params={"path": path}, headers=headers)
			answer(on_pc)
			told = asking.result(timeout=20)
			assert told.status_code == expected
			if expected == 200:
				assert (told.content, told.headers["content-type"]) == (film, "video/mp4")

