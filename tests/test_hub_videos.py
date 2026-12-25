""" A video a conversation names, from the machine that holds it to the phone that plays it. """
# Imports
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import msgspec
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from hub_clients import receive_until, runner, send
from starlette.testclient import WebSocketTestSession

from clairechan.hub.store import Store
from clairechan.hub.videos import NEAR
from clairechan.hub_protocol import to_hub, to_runner, videos

# Constants
FILM: bytes = bytes(range(256)) * 40


# Functions
def answer(on_machine: WebSocketTestSession) -> to_runner.Video:
	""" Answers the hub as a runner does, with what the folder of the machine holds. """
	asked = msgspec.convert(receive_until(on_machine, "video"), to_runner.Video)
	for piece in videos.pieces(asked):
		send(on_machine, piece)
	return asked


def test_a_phone_plays_a_video_of_the_machine_that_holds_the_conversation(
	store: Store, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	conversation = store.create("Le site")
	conversation.runner, conversation.cwd = "pc", str(tmp_path)
	store.save(conversation)
	(tmp_path / "Ma demo.mp4").write_bytes(FILM)
	(tmp_path / "secrets.toml").write_bytes(b"token")
	monkeypatch.setattr(videos, "PIECE_BYTES", 4096)
	address, headers = f"/api/conversations/{conversation.id}/video", {"Authorization": f"Bearer {phone}"}
	assert client.get(address, params={"path": "Ma demo.mp4"}).status_code == 401
	assert client.get(address, params={"path": "Ma demo.mp4"}, headers=headers).status_code == 503

	with ThreadPoolExecutor() as pool, runner(client, pc) as on_pc:
		def film(path: str) -> Response:
			asking = pool.submit(client.get, address, params={"path": path}, headers=headers)
			answer(on_pc)
			return asking.result(timeout=20)

		def played(url: str, wanted: str, pieces: int) -> Response:
			""" A range as a `<video>` asks for it, without the token, which takes the machine as many `pieces`. """
			playing = pool.submit(client.get, url, headers={"Range": wanted} if wanted else {})
			asked = [answer(on_pc) for _ in range(pieces)]
			assert all(piece.length <= 4096 for piece in asked)
			return playing.result(timeout=20)

		assert [film(path).status_code for path in ("secrets.toml", "gone.mp4")] == [404, 404]
		assert film(str(tmp_path / "Ma demo.mp4")).status_code == 200

		# A folder a reply named with its file, then more other paths than are searched
		(tmp_path / "rendus").mkdir()
		(tmp_path / "rendus" / "tour.mp4").write_bytes(FILM)
		named = f"Dans `{tmp_path / 'rendus'}` : `tour.mp4`."
		later: list[tuple[str, dict[str, object]]] = [("said", {"text": f"/tmp/{number}.log"}) for number in range(NEAR)]
		store.add_events(conversation.id, [("reply", {"text": named}), *later])
		assert film("tour.mp4").status_code == 200

		url = film("Ma demo.mp4").json()["url"]
		whole, first, seek = played(url, "", 3), played(url, "bytes=0-1", 1), played(url, "bytes=10000-", 1)
		assert (whole.status_code, whole.content, whole.headers["content-type"]) == (200, FILM, "video/mp4")
		assert (first.status_code, first.content, first.headers["content-range"]) == (206, FILM[:2], "bytes 0-1/10240")
		assert (seek.status_code, seek.content, seek.headers["content-range"]) == (206, FILM[10000:], "bytes 10000-10239/10240")
		assert played(url, "bytes=10240-", 0).status_code == 416

		(tmp_path / "choix.html").write_bytes(b"<h1>Choix</h1>")
		page = played(film("choix.html").json()["url"], "", 1)
		assert (page.content, page.headers["content-type"]) == (b"<h1>Choix</h1>", "text/html; charset=utf-8")
		assert page.headers["content-security-policy"].startswith("sandbox allow-scripts "), "opened alone, it is still not the hub's"

		asking = pool.submit(client.get, address, params={"path": "Ma demo.mp4"}, headers=headers)
		request = receive_until(on_pc, "video")["request"]
		send(on_pc, to_hub.VideoPiece(request=request, data="AAAA", more=False))
		assert asking.result(timeout=20).status_code == 503, "a machine whose version tells no size"

		assert client.get("/api/videos/guessed").status_code == 401
		client.delete("/api/token", headers=headers)
		assert client.get(url).status_code == 401, "the address of a device that signed out"


def test_a_video_is_looked_for_where_the_conversation_worked(tmp_path: Path) -> None:
	folder = tmp_path / "Démo montage"
	folder.mkdir()
	film = folder / "15 septembre.mp4"
	film.write_bytes(FILM)

	def found(near: Path | str) -> Path | None:
		return videos.found(to_runner.Video(request="r1", path=film.name, cwd=str(tmp_path), near=["/nowhere", str(near)]))

	assert (found(folder), found(film), found(folder / "autre.png"), found(tmp_path)) == (film, film, film, None)


@pytest.mark.skipif(sys.platform != "win32", reason="Git Bash writes the drives of Windows")
def test_a_path_of_git_bash_is_one_of_windows() -> None:
	assert videos.local("/e/Videos/a.mp4") == Path("e:/Videos/a.mp4")


def test_an_older_hub_is_sent_the_whole_video_in_pieces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	(tmp_path / "a.webm").write_bytes(FILM)
	monkeypatch.setattr(videos, "PIECE_BYTES", 4096)
	sent = list(videos.pieces(to_runner.Video(request="r1", path="a.webm", cwd=str(tmp_path))))
	assert [piece.more for piece in sent] == [True, True, False]

