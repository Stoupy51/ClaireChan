""" The pictures and files that pass through the hub, and where the items dropped into the page lie. """
# Imports
import base64
from pathlib import Path

import pytest
from claude_hooks import payload
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner
from stouputils.typing import JsonDict

from clairechan.hub import clients
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.pictures import in_reply


# Functions
def test_reply_images_survive_reopening_the_thread_without_publishing_other_files(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	folder = tmp_path / "lesson"
	folder.mkdir()
	png = b"\x89PNG\r\n\x1a\npreview"
	(folder / "quiz 1.png").write_bytes(png)
	(folder / "code.png").write_bytes(png)
	(folder / "secret.png").write_text("private", encoding="utf-8")
	elsewhere = (tmp_path / "elsewhere.png").as_posix()
	Path(elsewhere).write_bytes(png + b" 2")
	text = f"![Quiz](./quiz%201.png) `![Example](code.png)` ![Other]({elsewhere}) ![Hidden](secret.png)"
	reply = to_hub.Reply(text=text, images=in_reply(text, folder))
	assert list(reply.images) == ["./quiz%201.png", elsewhere]

	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Quiz"})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		on_pc.send_text(to_hub.ENCODER.encode(to_hub.Event(conversation=conversation, event=reply)).decode())
		shown = receive_until(user, "event", "reply")
	name, other = shown["images"]
	assert shown["text"] == text.replace("./quiz%201.png", f"/api/images/{name}").replace(elsewhere, f"/api/images/{other}")
	assert store.events(conversation)[-1]["images"] == [name, other]
	assert client.get(f"/api/images/{name}", headers={"Authorization": f"Bearer {phone}"}).content == png


def test_a_pasted_picture_reaches_the_runner_and_shows_in_the_thread_for_paired_clients_only(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	png = base64.b64encode(b"\x89PNG fake picture").decode()
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Et ça ?", "images": [{"type": "image/png", "data": png}]})
		prompt = receive_until(on_pc, "prompt")
		assert prompt["images"] == [{"type": "image/png", "data": png}]
		shown = receive_until(user, "event", "prompt")
	(name,) = shown["images"]
	headers = {"Authorization": f"Bearer {phone}"}
	assert client.get(f"/api/images/{name}", headers=headers).content == b"\x89PNG fake picture"
	assert client.get(f"/api/images/{name}").status_code == 401
	assert client.get("/api/images/..%2Fhub.db", headers=headers).status_code == 404
	assert store.events(prompt["conversation"])[0]["images"] == [name]


def test_a_tools_pictures_and_failure_are_kept_with_the_call_they_answer_from_a_runner_or_a_terminal(
	store: Store, client: TestClient,
) -> None:
	phone, pc, terminal = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("pc-terminal", "terminal")
	png = base64.b64encode(b"\x89PNG screenshot").decode()
	headers = {"Authorization": f"Bearer {phone}"}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Montre-moi l'écran."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		tool: JsonDict = {"kind": "tool", "tool": "Bash", "input": {}, "use": "t1"}
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": tool})
		failed = {"use": "t1", "failed": True, "text": "Exit code 1", "images": [{"type": "image/tiff", "data": png}]}
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "result", **failed}})
		shot = {"use": "t2", "failed": False, "text": "", "images": [{"type": "image/png", "data": png}]}
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "result", **shot}})
		assert receive_until(user, "event", "result")["images"] == []
		(name,) = receive_until(user, "event", "result")["images"]
		assert client.get(f"/api/images/{name}", headers=headers).content == b"\x89PNG screenshot"
		results = [event for event in store.events(conversation) if event["kind"] == "result"]
		assert [(event["use"], event["failed"], event["images"]) for event in results] == [("t1", True, []), ("t2", False, [name])]

		hook = payload("UserPromptSubmit", session_id="s9", cwd="D:\\dev\\site", prompt="Capture.")
		client.post("/api/hook/pc", json=hook, headers={"Authorization": f"Bearer {terminal}"})
		response = [{"type": "image", "data": png, "mimeType": "image/png"}]
		posted = payload(
			"PostToolUse", session_id="s9", tool_name="mcp__x__shot", tool_input={}, tool_use_id="t3", tool_response=response,
		)
		client.post("/api/hook/pc", json=posted, headers={"Authorization": f"Bearer {terminal}"})
		assert receive_until(user, "event", "result")["use"] == "t3"


def test_a_file_dropped_for_the_server_is_kept_in_its_own_folder_for_paired_clients_only(store: Store, client: TestClient) -> None:
	headers = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	kept = client.post("/api/files?name=notes.md", content=b"# Notes", headers=headers)
	path = Path(kept.json()["path"])
	assert path.is_absolute() and path.name == "notes.md" and path.read_bytes() == b"# Notes"
	assert path.parent.parent == store.files.resolve()
	assert "access-control-allow-origin" not in kept.headers
	assert client.post("/api/files?name=notes.md", content=b"x").status_code == 401
	assert client.get(f"/api/files/{path.parent.name}/notes.md", headers=headers).status_code == 404


def test_a_dropped_files_name_never_takes_it_out_of_its_folder(store: Store, client: TestClient) -> None:
	headers = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	for name in ("../../hub.db", "..\\..\\evil.txt", "..", "/etc/passwd", ""):
		path = Path(client.post("/api/files", params={"name": name}, content=b"x", headers=headers).json()["path"])
		assert path.parent.parent == store.files.resolve() and path.name not in ("", ".", "..")


def test_a_dropped_program_an_empty_or_too_large_file_is_refused(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
	headers = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	refused = client.post("/api/files?name=setup.EXE", content=b"MZ", headers=headers)
	assert refused.status_code == 415 and ".EXE" in refused.json()["error"]
	assert client.post("/api/files?name=empty.txt", content=b"", headers=headers).status_code == 415
	monkeypatch.setattr(clients, "FILE_BYTES", 4)
	assert client.post("/api/files?name=big.txt", content=b"12345", headers=headers).status_code == 413
	assert not store.files.exists() or not any(path.is_file() for path in store.files.rglob("*"))


def test_the_pc_tells_the_phone_where_the_items_dropped_into_its_page_lie(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	items: list[JsonDict] = [{"name": "site", "size": 0, "modified": 0, "folder": True}]
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		user.send_json({"kind": "locate", "request": "1", "items": items})
		assert receive_until(user, "located") == {"kind": "located", "request": "1", "paths": []}
		with runner(client, pc) as on_pc:
			user.send_json({"kind": "locate", "request": "2", "items": items})
			assert receive_until(on_pc, "locate") == {"kind": "locate", "request": "2", "items": items}
			on_pc.send_json({"kind": "located", "request": "2", "paths": ["D:\\dev\\site"]})
			assert receive_until(user, "located") == {"kind": "located", "request": "2", "paths": ["D:\\dev\\site"]}

		# A file to show goes to the PC, and counts as gone while it is away
		user.send_json({"kind": "reveal", "path": "C:\\shot.png"})
		assert receive_until(user, "located") == {"kind": "located", "request": "C:\\shot.png", "paths": []}
		with runner(client, pc) as on_pc:
			user.send_json({"kind": "reveal", "path": "C:\\shot.png"})
			assert receive_until(on_pc, "reveal") == {"kind": "reveal", "path": "C:\\shot.png"}

