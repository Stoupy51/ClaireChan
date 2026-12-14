""" The timer, the weather and the program launcher she offers. """
# Imports
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import override

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan import hidden_desktop, i18n
from clairechan.claude_code import background, panels, terminal, transcripts
from clairechan.conversations import registry
from clairechan.face.actions import find, route
from clairechan.face.actions.agents import children, service as agents
from clairechan.face.actions.agents.ending import Ending
from clairechan.face.actions.desktop import programs
from clairechan.face.actions.everyday import alarms, weather
from clairechan.face.actions.everyday.alarms import ALARMS
from clairechan.face.actions.hidden import apps as hidden_apps
from clairechan.face.actions.minecraft import service as minecraft
from clairechan.face.actions.report import Picture
from clairechan.face.actions.session import claude
from clairechan.link import to_core


# Functions
def finished_by(sisters: children.Children) -> list[tuple[str, str]]:
	""" What `sisters` announces finished from now on, each child's name and id: the ones the user drives are not. """
	done: list[tuple[str, str]] = []

	def record(ending: Ending) -> None:
		if not ending.quiet:
			done.append((ending.name, ending.id))

	sisters.finished.connect(record)
	return done


def test_a_timer_set_by_voice_rings_with_what_it_is_for_even_after_her_face_started_again(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(alarms, "PENDING", tmp_path / "alarms.json")
	action, arguments = route("Mets un minuteur de 0 secondes.") or (None, {})
	assert action
	rang: list[str] = []
	ALARMS.rang.connect(rang.append)
	try:
		assert action.run({**arguments, "label": "les pâtes"}) == "0 s timer started."
		eventually(lambda: rang, "the timer to ring")
		assert rang == ["les pâtes"]

		alarms.PENDING.write_text(json.dumps([[0.0, "le four"]]), encoding="utf-8")
		ALARMS.resume()
		eventually(lambda: len(rang) == 2, "the resumed timer to ring")
		assert rang == ["les pâtes", "le four"]
		assert json.loads(alarms.PENDING.read_text(encoding="utf-8")) == []
	finally:
		ALARMS.rang.disconnect(rang.append)


def test_the_weather_of_a_city_is_told_in_words(monkeypatch: pytest.MonkeyPatch) -> None:
	def get(url: str, _query: JsonDict) -> JsonDict:
		if url == weather.GEOCODING:
			return {"results": [{"name": "Rennes", "latitude": 48.1, "longitude": -1.7}]}
		return {
			"current": {"weather_code": 61, "temperature_2m": 14.4, "apparent_temperature": 12.6, "wind_speed_10m": 20.0},
			"daily": {"temperature_2m_min": [9.0], "temperature_2m_max": [16.2], "precipitation_probability_max": [70]},
		}
	monkeypatch.setattr(weather, "get", get)
	assert weather.forecast("Rennes") == (
		"Rennes: light rain, 14 °C (feels like 13), wind 20 km/h. Today between 9 and 16 °C, 70% chance of rain."
	)


def test_a_program_is_found_by_part_of_its_shortcut_name_closest_first(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	for name in ("Discord Canary.lnk", "Discord.lnk", "Steam.lnk"):
		(tmp_path / name).touch()
	started: list[str] = []
	monkeypatch.setattr(programs, "START_MENUS", (tmp_path,))
	def startfile(path: str) -> None:
		started.append(Path(path).stem)
	monkeypatch.setattr(os, "startfile", startfile)
	assert programs.launch("disc") == "Opening Discord."
	assert started == ["Discord"]
	assert programs.launch("word") == "I can't find a program called word."


def test_the_plan_usage_and_the_context_are_laid_out_for_a_human_in_french(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	monkeypatch.setattr(i18n, "heard", "fr")
	outputs = {
		"/usage": (
			"You are currently using your subscription\n\n"
			"Current session: 22% used · resets Oct 14, 1:30am (Europe/Paris)\n"
			"Current week (all models): 27% used · resets Oct 19, 12am (Europe/Paris)\n"
		),
		"/context": (
			"## Context Usage\n\n**Model:** claude-sonnet-5-5  \n**Tokens:** 330.3k / 1m (33%)\n\n### Estimated usage by category\n\n"
			"| Category | Tokens | Percentage |\n|----------|--------|------------|\n"
			"| System prompt | 3.4k | 0.3% |\n| System tools | 20.6k | 2.1% |\n| MCP server instructions | 717 | 0.1% |\n"
			"| MCP tools (deferred) | 2.4k | 0.2% |\n| Memory files | 8.6k | 0.9% |\n| Skills | 6.4k | 0.6% |\n"
			"| Messages | 290.6k | 29.1% |\n| Free space | 636.7k | 63.7% |\n\n### MCP Tools\n\n| Tool | Server | Tokens |\n"
			"| mcp__x | x | 162 |\n"
		),
	}
	def panel(command: str, *_options: str, **_flags: int) -> str:
		return outputs[command]
	monkeypatch.setattr(panels, "panel", panel)
	monkeypatch.setattr(claude, "SESSION_ID", tmp_path / "session_id")
	assert str(claude.context()) == "Il n'y a pas encore de conversation."


	claude.SESSION_ID.write_text("abc")
	report = claude.context()
	assert [part.key for part in report.slices][:2] == ["Messages", "System tools"]
	assert str(report) == (
		"Contexte : 330,3k / 1m (33\u00a0%)\n"
		"Modèle : claude-sonnet-5-5\n"
		"Messages : 290,6k (29,1\u00a0%)\n"
		"Outils : 20,6k (2,1\u00a0%)\n"
		"Mémoire : 8,6k (0,9\u00a0%)\n"
		"Skills : 6,4k (0,6\u00a0%)\n"
		"Prompt : 3,4k (0,3\u00a0%)\n"
		"Consignes MCP : 717 (0,1\u00a0%)\n"
		"Libre : 636,7k (63,7\u00a0%)"
	)
	assert str(claude.plan_usage()) == (
		"Forfait Claude\nFenêtre de 5 h : renouvelée Oct 14, 1:30am (22\u00a0%)\n"
		"Semaine : renouvelée Oct 19, 12am (27\u00a0%)"
	)


def test_english_requests_reach_the_same_actions_as_french_ones() -> None:
	requests = {
		"Set a timer for 8 seconds.": "timer", "Mets un minuteur de 8 secondes.": "timer",
		"What's the weather in London?": "weather", "Quel temps fait-il à Rennes ?": "weather",
		"Show me the context.": "context", "Quel est le contexte ?": "context",
		"Usage des agences sur le dernier mois.": "agent_usage", "Agent usage over the last week.": "agent_usage",
	}
	routed = {request: (route(request) or (None,))[0] for request in requests}
	assert routed == {request: find(name) for request, name in requests.items()}


def test_a_spoken_period_sets_the_days_the_agent_usage_covers() -> None:
	routed = route("Usage des agents sur 7 jours")
	assert routed and agents.period_days(routed[1]["period"] or "") == 7


def test_a_minecraft_tool_relays_the_bridge_answer_and_says_when_the_client_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
	received: list[JsonDict] = []
	class Bridge(BaseHTTPRequestHandler):
		def do_POST(self) -> None:
			received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
			self.send_response(200)
			self.end_headers()
			self.wfile.write(b'{"ok":true}')

		@override
		def log_message(self, format: str, *args: object) -> None:
			pass

	server = HTTPServer(("127.0.0.1", 0), Bridge)
	threading.Thread(target=server.handle_request, daemon=True).start()
	monkeypatch.setattr(minecraft, "BRIDGE_PORT", server.server_port - 2)
	assert find("minecraft_hold").run({"client": "2", "key": "use"}) == '{"ok":true}'
	assert received == [{"key": "use", "ticks": "1"}]

	server.server_close()
	assert find("minecraft_state").run({"client": "2"}) == "Test client 2 is not running: start one with minecraft_start."


def test_two_sessions_starting_a_minecraft_client_at_once_get_different_ones(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	commands: list[str] = []
	def launch(command: str, cwd: str) -> None:
		commands.append(command)
	monkeypatch.setattr(hidden_desktop, "run", launch)
	monkeypatch.setattr(minecraft, "CLIENT", tmp_path)
	monkeypatch.setattr(minecraft, "LEASES", tmp_path / "leases")

	def not_running(client: int, _route: str, _body: JsonDict | None = None) -> str:
		return f"Test client {client} is not running."

	monkeypatch.setattr(minecraft, "call", not_running)
	(tmp_path / "run" / "mods").mkdir(parents=True)
	(tmp_path / "run" / "options.txt").write_text("guiScale:2")
	(tmp_path / "run" / "saves").mkdir()

	answers = [minecraft.start() for _ in range(4)]
	assert [command.split()[1] for command in commands] == ["runClient", "runClient2", "runClient3"]
	assert answers[3] == "All 3 test clients are in use."
	assert (tmp_path / "run3" / "options.txt").read_text() == "guiScale:2"
	assert (tmp_path / "run3" / "mods").is_dir()
	assert not (tmp_path / "run3" / "saves").exists()



@pytest.mark.skipif(sys.platform != "win32", reason="Hidden desktops are a Windows feature")
def test_a_program_started_on_the_hidden_desktop_runs_to_the_end(tmp_path: Path) -> None:
	done = tmp_path / "done.txt"
	hidden_desktop.run(f'cmd /c echo ok> "{done}"', str(tmp_path))
	# The file exists as soon as cmd opens it, before it writes in it
	assert eventually(lambda: done.exists() and done.read_text().strip(), "the program to write its file") == "ok"


@pytest.mark.skipif(sys.platform != "win32", reason="Hidden desktops are a Windows feature")
@pytest.mark.usefixtures("app")
def test_a_program_on_a_desktop_of_its_own_is_clicked_typed_into_saved_and_closed(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(hidden_apps, "CAPTURES", tmp_path)
	note = tmp_path / "note.txt"
	editor = Path(__file__).with_name("editor.py")
	command = [sys.executable, "-m", "clairechan.hidden_desktop", sys.executable, str(editor), str(note)]
	with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as launcher:
		assert launcher.stdout
		number = int(launcher.stdout.readline().split()[-1])
		try:
			path = eventually(
				lambda: shot.path if isinstance(shot := hidden_apps.screenshot(number), Picture) else None,
				"a screenshot of the program",
			)
			picture = QImage(str(path))

			hidden_apps.click(number, picture.width() * 3 // 4, picture.height() * 3 // 4)
			hidden_apps.write(number, "bonjour")
			hidden_apps.press_keys(number, "ctrl+s")
			eventually(lambda: note.exists() and note.read_text() == "bonjour", "the program to save its note")
		finally:
			assert hidden_apps.close(number) == "Closed."
		launcher.wait(timeout=10)


@pytest.mark.usefixtures("app")
def test_a_message_is_typed_into_a_sister_session_s_prompt_box_and_never_into_a_permission_dialog(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	typed: list[str] = []
	followed: list[str] = []
	refused: list[str] = []

	class Terminal:
		def __init__(self) -> None:
			self.output = [f"{terminal.RULE * 20}\r\n{terminal.PROMPT} "]

		def read(self, size: int) -> str:
			if self.output:
				return self.output.pop()
			raise EOFError

		def write(self, text: str) -> None:
			typed.append(text)

		def close(self, *, force: bool) -> None:
			pass

	def sessions() -> dict[str, JsonDict]:
		return {"ab12": {"name": "Rêve", "status": "idle"}, "cd34": {"name": "Tri", "status": "waiting"}}
	def spawn(*_arguments: object, **_options: object) -> Terminal:
		return Terminal()
	def follow(_self: object, _child_id: str, name: str, **_options: object) -> None:
		followed.append(name)
	def note(child_id: str, _why: str) -> None:
		refused.append(child_id)

	monkeypatch.setattr(background, "sessions", sessions)
	monkeypatch.setattr(children.PtyProcess, "spawn", spawn)
	monkeypatch.setattr(children, "SUBMIT_S", 0)
	watched = children.Children()
	monkeypatch.setattr(children.Children, "follow", follow)
	watched.refused.connect(note)

	watched.deliver("ab12", "Continue.\nMerci")
	watched.deliver("cd34", "Oui")
	assert typed == ["\x1b[200~Continue.\nMerci\x1b[201~", "\r"]
	assert (followed, refused) == (["Rêve"], ["cd34"])


def test_the_agent_progress_tells_what_a_running_agent_and_a_finished_one_did(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	session = tmp_path / "project" / "abc" / "subagents"
	session.mkdir(parents=True)
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)
	monkeypatch.setattr(agents, "SESSION_ID", tmp_path / "session_id")
	(tmp_path / "session_id").write_text("abc", encoding="utf-8")
	started = {"type": "user", "timestamp": "2026-10-18T21:00:00+00:00", "message": {"content": "task"}}

	def call(name: str, tool_input: JsonDict) -> JsonDict:
		block = {"type": "tool_use", "name": name, "input": tool_input}
		return {"type": "assistant", "message": {"stop_reason": "tool_use", "content": [block]}}

	read = call("Read", {"file_path": "D:/x/a.py"})
	for agent, last in (("agent-running", call("Edit", {"file_path": "D:/x/app.py"})), ("agent-done", call("SubagentHandback", {}))):
		(session / f"{agent}.meta.json").write_text(json.dumps({"description": agent}), encoding="utf-8")
		rows = "\n".join(json.dumps(row) for row in (started, read, last))
		(session / f"{agent}.jsonl").write_text(rows, encoding="utf-8")

	report = agents.progress()
	assert "agent-running: running" in report
	assert "2 tool calls, last: edits app.py" in report
	assert "agent-done: finished" in report



def test_an_agent_that_stops_is_logged_and_summed_by_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	session = tmp_path / "s1.jsonl"
	folder = tmp_path / "s1" / "subagents"
	folder.mkdir(parents=True)
	(folder / "agent-a1.meta.json").write_text(json.dumps({"description": "Lot", "model": "sonnet"}), encoding="utf-8")
	usage = {"input_tokens": 10, "cache_read_input_tokens": 2_000_000, "cache_creation_input_tokens": 0, "output_tokens": 5000}
	# One entry per block of a reply, each repeating its usage: three entries, two replies
	rows = [
		{"type": "assistant", "message": {"id": reply, "model": "claude-sonnet-5-5", "usage": usage}} for reply in ("m1", "m1", "m2")
	]
	(folder / "agent-a1.jsonl").write_text("\n".join(json.dumps(row) for row in rows) + "\n{cut", encoding="utf-8")
	monkeypatch.setattr(agents, "USAGE_LOG", tmp_path / "usage.jsonl")

	agents.log_usage(str(session), "a1")
	agents.log_usage(str(session), "a1")

	activity = "1 agents, 2 turns, largest context 2.0M"
	tokens = "4.0M read from cache, 0 written to cache, 20 uncached, 10k output"
	assert str(agents.usage()) == f"Agents, last day\n{activity}\n{tokens}\nclaude-sonnet-5-5: {activity} ({tokens})"
	assert str(agents.usage(7)).startswith("Agents, last 7 days\n")


def test_the_agents_usage_by_conversation_names_each_by_its_conversation_its_child_session_or_its_id(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(agents, "USAGE_LOG", tmp_path / "usage.jsonl")
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)
	monkeypatch.setattr(registry, "FILE", tmp_path / "conversations.json")
	saved = {"focused": "c1", "conversations": [{"id": "c1", "title": "Refonte", "session": "s1"}]}
	(tmp_path / "conversations.json").write_text(json.dumps(saved), encoding="utf-8")
	usage = {"input_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 1000}
	reply = json.dumps({"type": "assistant", "message": {"id": "m1", "model": "claude-sonnet-5-5", "usage": usage}})
	for session, agent in (("s1", "a1"), ("s2-unknown", "a2"), ("child-9", "a3")):
		folder = tmp_path / "project" / session / "subagents"
		folder.mkdir(parents=True)
		(folder / f"agent-{agent}.meta.json").write_text(json.dumps({"description": "Lot"}), encoding="utf-8")
		(folder / f"agent-{agent}.jsonl").write_text(reply, encoding="utf-8")
		(tmp_path / "project" / f"{session}.jsonl").write_text(reply, encoding="utf-8")
	agents.log_usage(str(tmp_path / "project" / "s1.jsonl"), "a1")
	agents.log_usage(str(tmp_path / "project" / "s2-unknown.jsonl"), "a2")
	agents.log_child_usage("child-9", "Reticle")
	old = {"time": "2999-01-01T00:00:00", "agent": "a0", "description": "Old", "model": "m", "turns": 1, "peak_context": 0}
	with agents.USAGE_LOG.open("a", encoding="utf-8") as log:
		log.write(json.dumps(old | dict.fromkeys(agents.KINDS, 0)) + "\n")

	report = agents.usage(by_conversation=True)

	assert str(report).startswith("Agents by conversation, last day\n5 agents, 5 turns")
	assert sorted(part.label for part in report.slices) == ["Before tracking by conversation", "Refonte", "Reticle", "s2-unkno"]
	assert agents.usage().slices[0].label == "claude-sonnet-5-5"


def test_a_child_session_is_reported_finished_once_idle_after_working_and_its_usage_logged(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	states = iter(["working", "working", "blocked"])
	monkeypatch.setattr(children, "POLL_S", 0)
	monkeypatch.setattr(children, "WAITING", tmp_path / "children.json")
	monkeypatch.setattr(background, "sessions", lambda: {"ab12": {"state": next(states), "sessionId": "ab12-cd34"}})
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)
	monkeypatch.setattr(agents, "USAGE_LOG", tmp_path / "usage.jsonl")
	usage = {"input_tokens": 10, "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 0, "output_tokens": 3000}
	brief = {"type": "user", "cwd": "D:/dev/site", "message": {"content": "Range la mémoire."}}
	content = [{"type": "text", "text": "Trois notes fusionnées."}]
	reply = {"type": "assistant", "message": {"id": "m1", "model": "claude-fable-5-2", "usage": usage, "content": content}}
	(tmp_path / "project").mkdir()
	(tmp_path / "project" / "ab12-cd34.jsonl").write_text(f"{json.dumps(brief)}\n{json.dumps(reply)}", encoding="utf-8")
	sisters = children.Children()
	done = finished_by(sisters)
	shown: list[to_core.Child] = []
	sisters.changed.connect(shown.append)

	sisters.watch("ab12", "Reticle")

	assert done == [("Reticle", "ab12")]
	assert str(agents.usage()).endswith("1.0M read from cache, 0 written to cache, 10 uncached, 3k output)")
	# The hub is told what the child did each time it changes, not at every poll
	assert [child.state for child in shown] == ["running", "done"]
	assert shown[-1].cwd == "D:/dev/site"
	assert [(event["kind"], event["text"]) for child in shown for event in child.events] == [
		("prompt", "Range la mémoire."), ("said", "Trois notes fusionnées."), ("reply", "Trois notes fusionnées."),
	]


def test_a_child_session_tells_only_the_steps_its_transcript_gained_since_the_last_poll(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	transcript = tmp_path / "project" / "ab12-cd34.jsonl"
	brief = {"type": "user", "cwd": "D:/dev/site", "message": {"content": "Lance les tests."}}
	said = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Je lance."}]}}
	command = {"command": "pytest " + "x" * 400}
	tool = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": command}]}}
	result = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}
	done = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Ils passent."}]}}
	growth = iter([[brief, said], [tool], [], [result, done]])

	def poll() -> dict[str, JsonDict]:
		rows = next(growth, None)
		if rows is not None:
			with transcript.open("a", encoding="utf-8") as file:
				file.write("".join(json.dumps(row) + "\n" for row in rows))
		return {"ab12": {"state": "working" if rows is not None else "done", "sessionId": "ab12-cd34"}}

	monkeypatch.setattr(children, "POLL_S", 0)
	monkeypatch.setattr(children, "WAITING", tmp_path / "children.json")
	monkeypatch.setattr(background, "sessions", poll)
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)
	monkeypatch.setattr(agents, "USAGE_LOG", tmp_path / "usage.jsonl")
	transcript.parent.mkdir()
	transcript.touch()
	shown: list[to_core.Child] = []
	sisters = children.Children()
	sisters.changed.connect(shown.append)

	sisters.watch("ab12", "Tests")

	told = [(child.start, [event["kind"] for event in child.events]) for child in shown]
	assert told == [(0, ["prompt", "said"]), (2, ["tool"]), (3, ["said"]), (4, ["reply"])]
	tool_step = shown[1].events[0]
	assert tool_step["tool"] == "Bash" and str(tool_step["input"]["command"]).endswith("...")
	assert [child.state for child in shown] == ["running", "running", "running", "done"]


def test_a_growing_transcript_is_read_from_where_the_last_read_stopped(tmp_path: Path) -> None:
	transcript = tmp_path / "session.jsonl"
	first, second = {"type": "user", "message": {"content": "Un."}}, {"type": "user", "message": {"content": "Deux."}}
	transcript.write_text(json.dumps(first) + "\n" + json.dumps(second)[:10], encoding="utf-8")
	tail = transcripts.Tail(transcript)

	assert tail.read() == [first]
	# The line still being written is read once whole, and nothing is read twice
	with transcript.open("a", encoding="utf-8") as file:
		file.write(json.dumps(second)[10:] + "\n")
	assert tail.read() == [second]
	assert tail.read() == []


def test_a_transcript_moved_to_the_project_of_a_worktree_is_followed_past_what_was_read(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)
	first, second = {"type": "user", "message": {"content": "Un."}}, {"type": "user", "message": {"content": "Deux."}}
	moved = {"type": "relocated", "sessionId": "ab12-cd34"}
	transcript = tmp_path / "D--dev-site" / "ab12-cd34.jsonl"
	transcript.parent.mkdir()
	transcript.write_text(json.dumps(first) + "\n", encoding="utf-8")
	tail = transcripts.Tail(transcript, "ab12-cd34")
	assert tail.read() == [first]

	# Claude Code moves the whole file and goes on writing in the folder of the worktree
	(tmp_path / "D--dev-site--claude-worktrees-fix").mkdir()
	transcript.rename(tmp_path / "D--dev-site--claude-worktrees-fix" / transcript.name)
	with (tmp_path / "D--dev-site--claude-worktrees-fix" / transcript.name).open("a", encoding="utf-8") as file:
		file.write(json.dumps(moved) + "\n" + json.dumps(second) + "\n")

	assert tail.read() == [moved, second]
	assert tail.read() == []


def test_a_child_session_whose_poll_fails_is_still_watched_until_it_ends(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	polls = iter([None, {"state": "working"}, {"state": "done"}])

	def poll() -> dict[str, JsonDict]:
		if (row := next(polls)) is None:
			raise OSError("claude --bg list failed")
		return {"ab12": row}

	monkeypatch.setattr(children, "POLL_S", 0)
	monkeypatch.setattr(children, "WAITING", tmp_path / "children.json")
	monkeypatch.setattr(background, "sessions", poll)
	monkeypatch.setattr(agents, "USAGE_LOG", tmp_path / "usage.jsonl")
	sisters = children.Children()
	done = finished_by(sisters)
	sisters.watch("ab12", "Tests")

	assert done == [("Tests", "ab12")]



def test_after_a_restart_every_background_session_still_working_is_followed_again_quietly(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(children, "WAITING", tmp_path / "children.json")
	listed: dict[str, JsonDict] = {
		"915e": {"state": "working", "status": "busy", "name": "ComfyUI : skins"},
		"a1b2": {"state": "blocked", "status": "waiting", "name": "Asks a permission"},
		"c3d4": {"state": "blocked", "status": "idle", "name": "Ended its turn"},
		"e5f6": {"state": "done", "name": "Done"},
	}
	watched: list[str] = []

	def poll(*_: int) -> dict[str, JsonDict]:
		return listed

	def start_watching(_self: object, child_id: str, _name: str) -> None:
		watched.append(child_id)

	monkeypatch.setattr(background, "sessions", poll)
	sisters = children.Children()
	shown: list[to_core.Child] = []
	monkeypatch.setattr(children.Children, "start_watching", start_watching)
	sisters.changed.connect(shown.append)

	# The list of children waited for was lost, as the app started again without the one woken by a message
	assert sisters.rescan() == ["915e", "a1b2"]

	assert watched == ["915e", "a1b2"]
	assert [(child.id, child.name, child.state) for child in shown] == [
		("915e", "ComfyUI : skins", "running"), ("a1b2", "Asks a permission", "running"),
	]
	saved = json.loads((tmp_path / "children.json").read_text(encoding="utf-8"))
	assert saved["915e"] == {"name": "ComfyUI : skins", "quiet": True, "wake": False}
	# Once followed, a later rescan leaves them to their watcher
	assert sisters.rescan() == []


def test_a_child_woken_by_a_message_after_its_turn_ended_is_followed_again_without_telling_her_its_end(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	states = iter(["working", "blocked", "working", "working", "blocked"])
	row: JsonDict = {"state": "blocked", "name": "ComfyUI"}

	def poll(*_: int) -> dict[str, JsonDict]:
		return {"915e": row}

	def next_state(*_: int) -> dict[str, JsonDict]:
		row["state"] = next(states)
		return poll()

	monkeypatch.setattr(children, "POLL_S", 0)
	monkeypatch.setattr(children, "WAITING", tmp_path / "children.json")
	monkeypatch.setattr(agents, "USAGE_LOG", tmp_path / "usage.jsonl")
	sisters = children.Children()
	monkeypatch.setattr(children.Children, "start_watching", children.Children.watch)
	done = finished_by(sisters)
	shown: list[to_core.Child] = []
	sisters.changed.connect(shown.append)
	monkeypatch.setattr(background, "sessions", next_state)
	sisters.follow("915e", "ComfyUI")
	assert done == [("ComfyUI", "915e")] and not sisters.waiting

	# Her message wakes it: the next rescan follows its new turn to its end, which it answers her itself
	sisters.rescan()

	assert done == [("ComfyUI", "915e")]
	# Each turn shows running, as the hub is told on following it and on its first poll, then done
	assert [child.state for child in shown] == ["running", "running", "done"] * 2
	assert not sisters.waiting and not sisters.quiet
	assert json.loads((tmp_path / "children.json").read_text(encoding="utf-8")) == {}


def test_a_quiet_child_that_ended_while_the_app_was_closed_is_marked_done_with_its_reply(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	waiting = tmp_path / "children.json"
	waiting.write_text(json.dumps({"915e": {"name": "ComfyUI", "quiet": True}, "ab12": "Reticle"}), encoding="utf-8")
	brief = {"type": "user", "cwd": "D:/ComfyUI", "message": {"content": "Fais le point."}}
	reply = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Rapport écrit."}]}}
	(tmp_path / "project").mkdir()
	(tmp_path / "project" / "915e-0000.jsonl").write_text(f"{json.dumps(brief)}\n{json.dumps(reply)}\n", encoding="utf-8")
	monkeypatch.setattr(children, "POLL_S", 0)
	monkeypatch.setattr(children, "WAITING", waiting)
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)
	monkeypatch.setattr(agents, "USAGE_LOG", tmp_path / "usage.jsonl")
	ended: dict[str, JsonDict] = {
		"915e": {"state": "done", "sessionId": "915e-0000"}, "ab12": {"state": "failed", "sessionId": "ab12-0000"},
	}

	def poll(*_: int) -> dict[str, JsonDict]:
		return ended

	monkeypatch.setattr(background, "sessions", poll)
	sisters = children.Children()
	monkeypatch.setattr(children.Children, "start_watching", children.Children.watch)
	done = finished_by(sisters)
	shown: list[to_core.Child] = []
	sisters.changed.connect(shown.append)

	sisters.resume()

	# The one she started is still announced to her, as an older file names it, the quiet one is not
	assert done == [("Reticle", "ab12")]
	told = {child.id: child for child in shown if child.state != "running"}
	assert told["915e"].state == "done" and told["ab12"].state == "failed"
	assert [event["kind"] for event in told["915e"].events] == ["prompt", "said", "reply"]
	assert json.loads(waiting.read_text(encoding="utf-8")) == {}

