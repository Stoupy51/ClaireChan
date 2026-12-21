""" The MCP servers of the user in the tool matrix: read from the sessions and the user's config, denied by rules a session reads
as it starts, and a session started again once the rules changed. """
# Imports
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

from clairechan import claude_code
from clairechan.app.sessions import session
from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import mcp_servers, stream, trust
from clairechan.config import Config
from clairechan.face.actions import agents
from clairechan.face.actions.agents import children
from clairechan.face.actions.agents.children import Children
from clairechan.face.actions.tools import tool
from clairechan.paths import ROOT

# Constants
INIT: str = json.dumps({
	"type": "system", "subtype": "init", "session_id": "s1", "model": "claude-opus-5-5",
	"mcp_servers": [{"name": "blender", "status": "connected"}, {"name": "clairechan", "status": "connected"},
		{"name": "claude.ai Gmail", "status": "failed"}],
	"tools": ["Bash", "mcp__clairechan__timer", "mcp__blender__look", "mcp__blender__generate_video", "mcp__claude_ai_Gmail__send"],
})


# Functions
def test_the_init_line_names_the_servers_and_tools_a_session_loaded() -> None:
	started = stream.read(INIT)[0]
	assert isinstance(started, stream.Started)
	assert started.servers == (("blender", "connected"), ("claude.ai Gmail", "failed"))
	seen = mcp_servers.tools_by_server([name for name, _ in started.servers], started.tools)
	assert seen == {"blender": ["look", "generate_video"], "claude.ai Gmail": ["send"]}


def test_the_init_line_is_recorded_for_its_probe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	monkeypatch.setattr(stream, "SEEN", tmp_path / "seen.json")
	monkeypatch.setattr(stream, "RECORDED", {})
	stream.record(INIT)
	assert stream.broken_lines() is None
	stream.record(json.dumps({"type": "system", "subtype": "init", "session_id": "s2"}))
	assert stream.broken_lines() == "a system/init line has no tools"


def test_the_servers_of_the_user_config_are_known_before_any_session_names_them() -> None:
	trust.FILE.write_text(json.dumps({"mcpServers": {"bot": {}, "clairechan": {}}}), encoding="utf-8")
	assert mcp_servers.configured() == ["bot"]


def test_her_sessions_get_the_rules(started_session: Callable[[Config], StreamSession]) -> None:
	session.DENIED[:] = ["mcp__bot"]
	started = started_session(Config.load())
	assert json.loads(started.settings.read_text(encoding="utf-8"))["permissions"] == {"deny": ["mcp__bot"]}


def test_her_sister_sessions_get_the_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	ran: list[tuple[str, ...]] = []

	def run(*arguments: str, **_: object) -> SimpleNamespace:
		ran.append(arguments)
		return SimpleNamespace(stdout="", stderr="no")

	monkeypatch.setattr(children, "run", run)
	sisters = Children()
	sisters.denied = ["mcp__bot", "mcp__blender__look"]
	sisters.start("tests", "Run them.", str(tmp_path))
	assert ran[0][ran[0].index("--disallowedTools") + 1] == "mcp__bot,mcp__blender__look"


def test_a_sister_session_takes_the_hubs_tools_beside_hers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	ran: list[tuple[str, ...]] = []

	def run(*arguments: str, **_: object) -> SimpleNamespace:
		ran.append(arguments)
		return SimpleNamespace(stdout="", stderr="no")

	monkeypatch.setattr(children, "run", run)
	sisters = Children()
	sisters.hub_servers = {"maps": {"type": "http", "url": "http://127.0.0.1:3/maps"}}
	sisters.start("tests", "Note it on the map.", str(tmp_path))

	servers = json.loads(ran[0][ran[0].index("--mcp-config") + 1])["mcpServers"]
	assert (list(servers), ran[0][ran[0].index("--allowedTools") + 1]) == (["clairechan", "maps"], "mcp__clairechan,mcp__maps")


def test_a_sister_session_gets_the_advisor_its_tool_offers_for_itself_alone(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	ran: list[tuple[str, ...]] = []

	def run(*arguments: str, **_: object) -> SimpleNamespace:
		ran.append(arguments)
		return SimpleNamespace(stdout="", stderr="no")

	monkeypatch.setattr(children, "run", run)
	action = next(action for action in agents.ACTIONS if action.name == "child_session")
	assert tool(action)["inputSchema"]["properties"]["advisor"]["enum"] == claude_code.ADVISORS

	asked: dict[str, str | None] = {"name": "tests", "brief": "Run them.", "folder": str(tmp_path)}
	for advisor in ("fable", "haiku", None):
		action.run(asked | {"advisor": advisor})
	assert ran[0][ran[0].index("--advisor") + 1] == "fable"
	assert not any("--advisor" in arguments for arguments in ran[1:])


def test_a_sister_session_gets_its_environment_in_its_settings_and_uv_never_syncs_the_app(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	ran: list[tuple[str, ...]] = []

	def run(*arguments: str, **_: object) -> SimpleNamespace:
		ran.append(arguments)
		return SimpleNamespace(stdout="", stderr="no")

	monkeypatch.setattr(children, "run", run)
	monkeypatch.delenv("UV_NO_SYNC", raising=False)
	sisters = Children()
	sisters.start("app", "Run them.", str(ROOT))
	sisters.start("other", "Run them.", str(tmp_path))

	environments = [json.loads(arguments[arguments.index("--settings") + 1])["env"] for arguments in ran]
	assert environments[0]["UV_NO_SYNC"] == "1"
	assert "UV_NO_SYNC" not in environments[1]
	assert environments[1]["PATH"].startswith(str(claude_code.GIT_BIN or ""))

