""" The copies of the conversations kept on another machine: what is sent, what stays on its machine, what the hub keeps,
works out and hands to the machine a conversation moves to. """
# Imports
import asyncio
import base64
import json
import os
import re
import subprocess
import time
from pathlib import Path

import msgspec
import pytest
from claude_hooks import payload
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hub_clients import copied, decoded, receive_until, runner, send
from msgspec.structs import replace
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan.app.hub_link import link as link_module
from clairechan.app.hub_link.link import HubLink
from clairechan.conversations import copies
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.copies import Copies, Rules
from clairechan.hub import copying
from clairechan.hub.server import Hub
from clairechan.hub.store import Store
from clairechan.hub_protocol import copier as copier_module, to_hub, to_runner
from clairechan.hub_protocol.copier import Copier
from clairechan.runner.client import Runner

# Constants
USAGE: JsonDict = {"input_tokens": 3, "cache_read_input_tokens": 40_000, "cache_creation_input_tokens": 2000, "output_tokens": 50}


# Functions
def entry(kind: str, cwd: str = "/home/me/site", **fields: object) -> str:
	return json.dumps({"type": kind, "cwd": cwd, **fields})


def transcript_of(folder: Path, session: str = "s1", cwd: str = "/home/me/site", tool: str = "Read") -> Path:
	""" A session's transcript of one turn that used a tool and ended, with an agent's transcript beside it. """
	path = folder / f"{session}.jsonl"
	(folder / session / "subagents").mkdir(parents=True, exist_ok=True)
	(folder / session / "subagents" / "agent-a.jsonl").write_text(entry("user", cwd, message={"content": "Cherche."}) + "\n")
	called: JsonDict = {"type": "tool_use", "name": tool, "input": {}}
	reply: JsonDict = {"id": "m1", "model": "claude-opus-5-5", "usage": USAGE, "content": [called]}
	lines = [
		entry("user", cwd, message={"content": "Refais le menu."}),
		entry("assistant", cwd, message=reply),
		entry("system", cwd, subtype="turn_duration", durationMs=1200),
	]
	path.write_text("\n".join(lines) + "\n", encoding="utf-8")
	return path


def encoded(data: bytes) -> str:
	return base64.b64encode(data).decode()


def keep_all(keeper: Copies, pieces: list[to_runner.Copy | to_hub.Uncopy]) -> list[int | None]:
	return [keeper.write("pc", piece) for piece in copied(pieces)]


def test_a_conversation_is_copied_once_then_only_what_it_gained_and_whole_again_once_it_shrank(tmp_path: Path) -> None:
	transcript = transcript_of(tmp_path / "projects")
	copier, keeper = Copier(Rules()), Copies(tmp_path / "copies")
	copier.on_held(to_runner.Held(held={}))
	assert keep_all(keeper, list(copier.pieces("c1", transcript))) == [None, None]
	agent = tmp_path / "projects" / "s1" / "subagents" / "agent-a.jsonl"
	assert keeper.sizes("c1") == {"s1.jsonl": transcript.stat().st_size, "s1/subagents/agent-a.jsonl": agent.stat().st_size}
	assert list(copier.pieces("c1", transcript)) == []

	with transcript.open("a", encoding="utf-8") as file:
		file.write(entry("user", message={"content": "Et le pied ?"}) + "\n")
	grown = list(copier.pieces("c1", transcript))
	assert [(piece.file, piece.offset) for piece in copied(grown)] == [("s1.jsonl", keeper.sizes("c1")["s1.jsonl"])]
	keep_all(keeper, grown)
	files = keeper.files("c1")
	assert files and (files / "s1.jsonl").read_bytes() == transcript.read_bytes()

	transcript.write_text(entry("user", message={"content": "Compacté."}) + "\n", encoding="utf-8")
	keep_all(keeper, list(copier.pieces("c1", transcript)))
	assert (files / "s1.jsonl").read_bytes() == transcript.read_bytes()


def test_a_piece_that_does_not_follow_the_copy_is_refused_with_the_size_it_holds_and_never_starts_it_over(tmp_path: Path) -> None:
	keeper = Copies(tmp_path / "copies")
	piece = to_runner.Copy(conversation="c1", session="s1", cwd="", file="s1.jsonl", offset=0, size=3, data=encoded(b"ab\n"))
	assert keeper.write("pc", piece) is None
	assert keeper.write("pc", replace(piece, offset=9)) == 3
	assert keeper.write("pc", piece) == 3
	assert keeper.write("pc", replace(piece, restart=True)) is None
	for wrong in (replace(piece, file="../hub.db"), replace(piece, conversation="../x")):
		with pytest.raises(ValueError):
			keeper.write("pc", wrong)
	if os.name != "nt":
		assert (tmp_path / "copies" / "c1" / "files" / "s1.jsonl").stat().st_mode & 0o777 == 0o600
		assert (tmp_path / "copies" / "c1").stat().st_mode & 0o777 == 0o700


def git_repository(folder: Path, remote: str) -> Path:
	folder.mkdir(parents=True)
	subprocess.run(["git", "init", "-q", str(folder)], check=True)
	subprocess.run(["git", "-C", str(folder), "remote", "add", "origin", remote], check=True)
	return folder


def test_only_a_conversation_of_the_users_own_repositories_or_out_of_any_is_copied(tmp_path: Path) -> None:
	own = git_repository(tmp_path / "own", "git@github.com:me/site.git")
	other = git_repository(tmp_path / "other", "git@example.org:someone/site.git")
	(tmp_path / "plain").mkdir()
	subprocess.run(["git", "init", "-q", str(tmp_path / "local")], check=True)
	rules = Rules(own_remotes=(r"github\.com[:/]me/",), never_copied=(str(tmp_path / "plain" / "secret"),))
	assert rules.folder_refusal(str(own)) == ""
	assert rules.folder_refusal(str(tmp_path / "plain")) == ""
	assert "not in one of your own repositories" in rules.folder_refusal(str(other))
	assert "not in one of your own repositories" in rules.folder_refusal(str(tmp_path / "local"))
	assert "is never copied" in rules.folder_refusal(str(tmp_path / "plain" / "secret" / "deeper"))
	assert "cannot be checked" in rules.folder_refusal(str(tmp_path / "gone"))


def test_a_conversation_that_calls_a_private_tool_is_no_longer_copied_and_its_copy_is_deleted(tmp_path: Path) -> None:
	projects = tmp_path / "projects"
	copier = Copier(Rules(private_tools=("mcp__tracker__",)))
	copier.on_held(to_runner.Held(held={}))
	assert len(copied(copier.pieces("c1", transcript_of(projects)))) == 2
	tracked = projects / "s1.jsonl"
	with tracked.open("a", encoding="utf-8") as file:
		file.write(entry("assistant", message={"content": [{"type": "tool_use", "name": "mcp__tracker__read"}]}) + "\n")
	assert list(copier.pieces("c1", tracked)) == [to_hub.Uncopy(conversation="c1")]
	assert list(copier.pieces("c1", tracked)) == []


@pytest.mark.parametrize(("content", "found"), [("[1]", r"Expected `object`"), ('{"sizes": {"s.jsonl": "big"}}', r"at `\$\.sizes")])
def test_a_copy_whose_file_cannot_be_read_is_told_in_the_log_kept_and_started_over_by_its_sender(
	tmp_path: Path, caplog: pytest.LogCaptureFixture, content: str, found: str,
) -> None:
	keeper = Copies(tmp_path / "copies")
	piece = to_runner.Copy(conversation="c1", session="s", cwd="", file="s.jsonl", offset=0, size=4, data=encoded(b"told"))
	keeper.write("pc", piece)
	(tmp_path / "copies" / "c1" / "copy.json").write_text(content, encoding="utf-8")

	keeper.tidy(days=30, total_bytes=0)
	assert keeper.held(["c1"]) == {}
	assert re.search(rf"copy\.json.*{found}", caplog.text)
	assert (tmp_path / "copies" / "c1" / "files" / "s.jsonl").read_bytes() == b"told"
	assert keeper.write("pc", replace(piece, offset=4, size=8)) == 0
	assert keeper.write("pc", piece) is None
	assert keeper.held(["c1"]) == {"c1": {"s.jsonl": 4}}


def test_a_copy_is_compressed_once_it_stops_growing_and_deleted_once_idle_too_long_or_past_the_room_given(tmp_path: Path) -> None:
	keeper = Copies(tmp_path / "copies")
	for conversation in ("old", "c1", "c2"):
		keeper.write("pc", to_runner.Copy(
			conversation=conversation, session="s", cwd="", file="s.jsonl", offset=0, size=1000, data=encoded(b"x" * 1000),
		))
	meta = replace(keeper.meta("old"), updated=time.time() - 40 * 86400)
	(tmp_path / "copies" / "old" / "copy.json").write_bytes(msgspec.json.encode(meta))
	stale = tmp_path / "copies" / "c1" / "files" / "s.jsonl"
	os.utime(stale, (time.time() - 2 * 86400, time.time() - 2 * 86400))

	keeper.tidy(days=30, total_bytes=1e9)
	assert keeper.conversations() == ["c1", "c2"]
	assert not stale.exists() and stale.with_name("s.jsonl.gz").exists()
	path = keeper.transcript("c1")
	assert path and path.read_bytes() == b"x" * 1000

	recent = replace(keeper.meta("c1"), updated=time.time() - 60)
	(tmp_path / "copies" / "c1" / "copy.json").write_bytes(msgspec.json.encode(recent))
	keeper.tidy(days=30, total_bytes=1500)
	assert keeper.conversations() == ["c2"]


def hub_of(client: TestClient) -> Hub:
	app = client.app
	assert isinstance(app, FastAPI)
	hub = app.state.hub
	assert isinstance(hub, Hub)
	return hub


def wait_for_copy(client: TestClient, conversation: str, files: int) -> None:
	""" Waits until the hub keeps `files` files of the copy of a conversation, the pieces a runner sent being written as they come. """
	eventually(lambda: len(hub_of(client).copying.copies.sizes(conversation)) >= files, "the hub to keep the copy", timeout=5)


def test_the_hub_keeps_the_copy_of_what_a_runner_holds_passes_the_servers_on_to_the_pc_and_deletes_it_with_the_conversation(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	on_server_side = store.create("Le serveur")
	on_server_side.runner = "server"
	store.save(on_server_side)
	transcript = transcript_of(tmp_path / "projects")
	copier = Copier(Rules())
	with runner(client, server) as on_server:
		copier.on_held(msgspec.convert(receive_until(on_server, "copies"), to_runner.Held))
		for piece in copier.pieces(on_server_side.id, transcript):
			send(on_server, piece)
		# Else the PC gets the pieces both as they are relayed and from the copy it lacks
		wait_for_copy(client, on_server_side.id, 2)
		with runner(client, pc) as on_pc:
			on_pc.send_json({"kind": "mirror", "held": {}})
			relayed = receive_until(on_pc, "copy")
			assert receive_until(on_pc, "copy")["file"] == "s1/subagents/agent-a.jsonl"
			assert (relayed["conversation"], relayed["file"], relayed["offset"]) == (on_server_side.id, "s1.jsonl", 0)
			# A runner that does not hold the conversation copies nothing of it
			on_pc.send_json({**relayed, "offset": 0, "restart": True, "data": base64.b64encode(b"other").decode()})
			with client.websocket_connect(f"/ws/client?token={phone}") as user:
				user.send_json({"kind": "delete", "conversation": on_server_side.id})
				assert receive_until(on_pc, "uncopy")["conversation"] == on_server_side.id
	assert not hub_of(client).copying.copies.has(on_server_side.id)


def test_what_a_terminal_sessions_turn_used_and_its_context_are_worked_out_from_its_copy(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	terminal, phone, pc = store.pair("pc-terminal", "terminal"), store.pair("phone", "client"), store.pair("pc", "runner")
	headers = {"Authorization": f"Bearer {terminal}"}
	transcript = transcript_of(tmp_path / "projects", session="t1")
	hook = payload("UserPromptSubmit", session_id="t1", cwd="/home/me/site", prompt="Refais le menu.")
	copier = Copier(Rules())
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		copier.on_held(msgspec.convert(receive_until(on_pc, "copies"), to_runner.Held))
		client.post("/api/hook", json=hook, headers=headers)
		client.post("/api/hook", json={**hook, "hook_event_name": "Stop", "last_assistant_message": "Refait."}, headers=headers)
		assert receive_until(on_pc, "copy_wanted")["conversation"] == "t1"
		for piece in copier.pieces("t1", transcript):
			send(on_pc, piece)
		usage = receive_until(user, "usage")
		assert usage["context"] == 42_003
		context = receive_until(user, "context")
		assert (context["used"], context["estimated"], context["model"]) == (42_003, True, "claude-opus-5-5")
		assert [row["id"] for row in context["categories"]] == ["fixed", "messages", "free_space"]


def test_a_conversation_moved_with_its_whole_copy_resumes_there_told_what_did_not_follow_it(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	conversation = store.create("Le site")
	conversation.runner, conversation.session, conversation.cwd = "pc", "s1", "D:/dev/site"
	store.save(conversation)
	store.add_event(conversation.id, "reply", {"text": "Refait."})
	transcript = transcript_of(tmp_path / "projects", tool="mcp__clairechan__weather")
	copier = Copier(Rules())
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server) as on_server:
		with runner(client, pc) as on_pc:
			copier.on_held(msgspec.convert(receive_until(on_pc, "copies"), to_runner.Held))
			for piece in copier.pieces(conversation.id, transcript):
				send(on_pc, piece)
			on_pc.send_json({"kind": "event", "conversation": conversation.id, "event": {"kind": "said", "text": "sync"}})
			receive_until(user, "event", "said")
		user.send_json({"kind": "move", "conversation": conversation.id, "runner": "server"})
		carried = [receive_until(on_server, "carry"), receive_until(on_server, "carry")]
		assert sorted(piece["file"] for piece in carried) == ["s1.jsonl", "s1/subagents/agent-a.jsonl"]
		assert receive_until(on_server, "carried")["session"] == "s1"
		moved = receive_until(user, "event", "moved")
		assert (moved["whole"], moved["from"], moved["runner"], moved["servers"]) == (True, "pc", "server", ["clairechan"])

		user.send_json({"kind": "prompt", "conversation": conversation.id, "text": "Et le pied ?"})
		prompt = receive_until(on_server, "prompt")
		assert (prompt["session"], prompt["moved"]) == ("s1", False)
		assert "goes on here, on server" in prompt["notice"] and "clairechan" in prompt["notice"]


def test_a_move_whose_copy_the_machine_left_while_sending_it_goes_on_from_the_history_only(
	store: Store, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(copier_module, "PIECE_BYTES", 100)
	monkeypatch.setattr(copying, "FRESH_WAIT_S", 0.5)
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	conversation = store.create("Le site")
	conversation.runner, conversation.session = "pc", "s1"
	store.save(conversation)
	store.add_event(conversation.id, "reply", {"text": "Refait."})
	transcript = transcript_of(tmp_path / "projects")
	copier = Copier(Rules())
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server):
		with runner(client, pc) as on_pc:
			copier.on_held(msgspec.convert(receive_until(on_pc, "copies"), to_runner.Held))
			user.send_json({"kind": "move", "conversation": conversation.id, "runner": "server"})
			receive_until(on_pc, "copy_wanted")
			send(on_pc, next(copier.pieces(conversation.id, transcript)))
		assert not receive_until(user, "event", "moved")["whole"]


def test_a_move_asks_nothing_of_the_machine_it_leaves_when_the_hubs_copy_is_up_to_date(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	conversation = store.create("Le site")
	conversation.runner, conversation.session = "pc", "s1"
	store.save(conversation)
	store.add_event(conversation.id, "reply", {"text": "Refait."})
	copier = Copier(Rules())
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server), runner(client, pc) as on_pc:
		copier.on_held(msgspec.convert(receive_until(on_pc, "copies"), to_runner.Held))
		for piece in copier.pieces(conversation.id, transcript_of(tmp_path / "projects")):
			send(on_pc, piece)
		wait_for_copy(client, conversation.id, 2)
		user.send_json({"kind": "move", "conversation": conversation.id, "runner": "server"})
		asked: list[str] = []
		while (kind := on_pc.receive_json()["kind"]) != "forget":
			asked.append(kind)
		assert "copy_wanted" not in asked
		assert receive_until(user, "event", "moved")["whole"]


def test_a_conversation_the_pc_takes_back_by_being_spoken_to_has_its_copy_started_over_from_the_pcs_files(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	conversation = store.create("Le site")
	conversation.runner, conversation.session = "server", "s1"
	store.save(conversation)
	own = tmp_path / "pc" / "s1.jsonl"
	own.parent.mkdir()
	own.write_text(entry("user", message={"content": "Refais le menu, le pied et le reste. " * 30}) + "\n", encoding="utf-8")
	server_copier, pc_copier = Copier(Rules()), Copier(Rules())
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server) as on_server:
		server_copier.on_held(msgspec.convert(receive_until(on_server, "copies"), to_runner.Held))
		for piece in server_copier.pieces(conversation.id, transcript_of(tmp_path / "server")):
			send(on_server, piece)
		wait_for_copy(client, conversation.id, 2)
		with runner(client, pc) as on_pc:
			# The pieces of a conversation the PC does not hold yet are dropped, but its copier counts them as held
			pc_copier.on_held(msgspec.convert(receive_until(on_pc, "copies"), to_runner.Held))
			for piece in pc_copier.pieces(conversation.id, own):
				send(on_pc, piece)
			on_pc.send_json({"kind": "event", "conversation": conversation.id, "event": {"kind": "prompt", "text": "Et le pied ?"}})
			receive_until(user, "event", "prompt")
			with own.open("a", encoding="utf-8") as file:
				file.write(entry("assistant", message={"content": "Le pied aussi."}) + "\n")
			for piece in pc_copier.pieces(conversation.id, own):
				send(on_pc, piece)
			pc_copier.on_copied(msgspec.convert(receive_until(on_pc, "copied"), to_runner.Copied))
			for piece in pc_copier.pieces(conversation.id, own):
				send(on_pc, piece)
			on_pc.send_json({"kind": "event", "conversation": conversation.id, "event": {"kind": "said", "text": "sync"}})
			receive_until(user, "event", "said")
	keeper = hub_of(client).copying.copies
	copy = keeper.transcript(conversation.id)
	assert copy and copy.read_bytes() == own.read_bytes()
	assert list(keeper.sizes(conversation.id)) == ["s1.jsonl"]


def test_a_machine_away_past_the_takeover_delay_while_prompts_wait_has_the_hub_suggest_resuming_elsewhere(
	store: Store, client: TestClient,
) -> None:
	hub = hub_of(client)
	hub.grace, hub.copying.takeover_s = 0.05, 0.05
	conversation = store.create("Le site")
	conversation.runner, conversation.session = "pc", "s1"
	store.save(conversation)
	phone, server = store.pair("phone", "client"), store.pair("server", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server):
		user.send_json({"kind": "prompt", "conversation": conversation.id, "text": "Et le pied ?"})
		assert receive_until(user, "takeover") == {"kind": "takeover", "conversation": conversation.id, "runner": "server"}


def test_a_runner_puts_a_conversation_that_moves_to_it_where_its_session_resumes_it(tmp_path: Path) -> None:
	account = Account("claude_pro", config=tmp_path / "account")
	machine = Runner("server", "opus", Pool([account]), carried=tmp_path / "carried")
	data = base64.b64encode(b'{"type":"user"}\n').decode()
	async def carry() -> None:
		piece = {"conversation": "c1", "session": "s1", "cwd": "", "file": "s1.jsonl", "offset": 0, "size": 16, "data": data}
		await machine.handle(decoded({"kind": "carry", **piece}))
		await machine.handle(decoded({"kind": "carried", "conversation": "c1", "session": "s1", "cwd": "", "account": "claude_pro"}))
	asyncio.run(carry())
	placed = list((tmp_path / "account" / "projects").glob("*/s1.jsonl"))
	assert [path.read_bytes() for path in placed] == [b'{"type":"user"}\n']
	assert not copies.Copies(tmp_path / "carried").has("c1")
	# The hub holds the copy it gave: none of it is sent back
	assert list(machine.copier.pieces("c1", placed[0])) == []


def test_the_first_turn_of_a_conversation_moved_to_the_pc_with_its_copy_reaches_the_hubs_copy(
	app: QApplication, store: Store, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(link_module, "PROJECTS", tmp_path / "pc")
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	conversation = store.create("Le site")
	conversation.runner, conversation.session = "server", "s1"
	store.save(conversation)
	store.add_event(conversation.id, "reply", {"text": "Refait."})
	copier, link = Copier(Rules()), HubLink("token", "wss://hub.test/ws/runner", local=tmp_path / "local")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server) as on_server:
		copier.on_held(msgspec.convert(receive_until(on_server, "copies"), to_runner.Held))
		for piece in copier.pieces(conversation.id, transcript_of(tmp_path / "server")):
			send(on_server, piece)
		wait_for_copy(client, conversation.id, 2)
		with runner(client, pc) as on_pc:
			user.send_json({"kind": "prompt", "conversation": conversation.id, "text": "Et le pied ?"})
			while (message := on_pc.receive_json())["kind"] != "prompt":
				asyncio.run(link.handle(decoded(message)))
			transcript = next((tmp_path / "pc").glob("*/s1.jsonl"))
			with transcript.open("a", encoding="utf-8") as file:
				file.write(entry("assistant", message={"content": "Le pied aussi."}) + "\n")
			for piece in link.copier.pieces(conversation.id, transcript):
				send(on_pc, piece)
			on_pc.send_json({"kind": "event", "conversation": conversation.id, "event": {"kind": "said", "text": "sync"}})
			receive_until(user, "event", "said")
	copy = hub_of(client).copying.copies.transcript(conversation.id)
	assert copy and copy.read_bytes() == transcript.read_bytes()


def test_a_conversation_that_leaves_the_pc_with_its_copy_is_kept_in_the_pcs_mirror_over_an_older_copy(
	app: QApplication, store: Store, client: TestClient, tmp_path: Path,
) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	conversation = store.create("Le site")
	conversation.runner, conversation.session = "pc", "s1"
	store.save(conversation)
	store.add_event(conversation.id, "reply", {"text": "Refait."})
	transcript = transcript_of(tmp_path / "projects")
	copier, link = Copier(Rules()), HubLink("token", "wss://hub.test/ws/runner", local=tmp_path / "local")
	older = to_runner.Copy(
		conversation=conversation.id, session="s1", cwd="", file="s1.jsonl", offset=0, size=4, data=encoded(b"old\n"),
	)
	link.mirror.write("hub", older)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server), runner(client, pc) as on_pc:
		copier.on_held(msgspec.convert(receive_until(on_pc, "copies"), to_runner.Held))
		for piece in copier.pieces(conversation.id, transcript):
			send(on_pc, piece)
		wait_for_copy(client, conversation.id, 2)
		user.send_json({"kind": "move", "conversation": conversation.id, "runner": "server"})
		while (message := on_pc.receive_json())["kind"] != "forget":
			asyncio.run(link.handle(decoded(message)))
	kept = link.mirror.transcript(conversation.id)
	assert kept and kept.read_bytes() == transcript.read_bytes()

