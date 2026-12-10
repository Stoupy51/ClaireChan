""" The MCP servers of the user in the tool matrix: read from the sessions and the user's config, denied by rules a session reads
as it starts, and a session started again once the rules changed. """
# Imports
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

from clairechan.app.sessions import session
from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import mcp_servers, stream, trust
from clairechan.config import Config
from clairechan.face.actions.agents import children
from clairechan.face.actions.agents.children import Children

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

	def run(*arguments: str, cwd: str) -> SimpleNamespace:
		ran.append(arguments)
		return SimpleNamespace(stdout="", stderr="no")

	monkeypatch.setattr(children, "run", run)
	sisters = Children()
	sisters.denied = ["mcp__bot", "mcp__blender__look"]
	sisters.start("tests", "Run them.", str(tmp_path))
	assert ran[0][ran[0].index("--disallowedTools") + 1] == "mcp__bot,mcp__blender__look"

