""" The MCP servers of the user that Claude Code loads beside hers, and the rules that deny them to her sessions.

Claude Code names a server's tool `mcp__<server>__<tool>`.
In the server's name, every character but letters, digits, `_` and `-` becomes `_`, as `claude.ai Gmail` becomes `claude_ai_Gmail`.
A rule `mcp__<server>` in `permissions.deny` denies the whole server, `mcp__<server>__<tool>` one tool:
Claude Code then leaves them out of the session's context, though the server still starts.
The servers come from the `system/init` line of a headless session (`mcp_servers`, `tools`), remembered in `KNOWN`,
and from the user's own `~/.claude.json` for the remote control mode, which writes no such line.
"""
# Imports
import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

from stouputils.typing import JsonDict

from clairechan.claude_code import trust
from clairechan.config import APP_DATA

# Constants
KNOWN: Path = APP_DATA / "mcp_servers.json"
""" The servers the sessions loaded, with the tools each offered, kept as a denied server's tools leave the next `system/init`. """
OWN: str = "clairechan"
""" Her own server, which the matrix switches through her actions instead. """
PREFIX: str = "mcp__"


# Functions
def normalized(server: str) -> str:
	""" The server's name as Claude Code writes it in its tools' names.

	>>> normalized("claude.ai Gmail"), normalized("unityMCP")
	('claude_ai_Gmail', 'unityMCP')
	"""
	return re.sub(r"[^A-Za-z0-9_-]", "_", server)


def deny_rule(server: str, tool: str = "") -> str:
	""" The rule that denies a server, or one of its tools.

	>>> deny_rule("claude.ai Gmail"), deny_rule("blender", "generate_video")
	('mcp__claude_ai_Gmail', 'mcp__blender__generate_video')
	"""
	return f"{PREFIX}{normalized(server)}" + (f"__{tool}" if tool else "")


def denied(tool: str, rules: Iterable[str]) -> bool:
	""" Whether one of the rules denies the tool named as Claude Code names it.

	>>> denied("mcp__blender__look", ["mcp__blender"]), denied("mcp__blender2__look", ["mcp__blender"])
	(True, False)
	"""
	return any(tool == rule or tool.startswith(f"{rule}__") for rule in rules)


def tools_by_server(servers: Iterable[str], tools: Iterable[str]) -> dict[str, list[str]]:
	""" The tools of each server among the names of the tools a session has, without the `mcp__<server>__` before them.

	>>> tools_by_server(["claude.ai Gmail", "blender"], ["Bash", "mcp__blender__look", "mcp__claude_ai_Gmail__send"])
	{'claude.ai Gmail': ['send'], 'blender': ['look']}
	"""
	names = list(tools)
	found: dict[str, list[str]] = {}
	for server in servers:
		start = f"{deny_rule(server)}__"
		found[server] = [name.removeprefix(start) for name in names if name.startswith(start)]
	return found


def init_servers(row: JsonDict) -> tuple[tuple[str, str], ...]:
	""" The servers a `system/init` line names, with their status, such as `connected` or `failed`, hers left out.

	>>> init_servers({"mcp_servers": [{"name": "blender", "status": "connected"}, {"name": "clairechan", "status": "connected"}]})
	(('blender', 'connected'),)
	"""
	servers: list[JsonDict] = row.get("mcp_servers") or []
	return tuple((str(server["name"]), str(server.get("status") or "")) for server in servers if server.get("name") != OWN)


def configured(path: Path | None = None) -> list[str]:
	""" The servers the user added to Claude Code in their own scope, as `~/.claude.json` holds them. """
	try:
		settings = json.loads((path or trust.FILE).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return []
	servers: Mapping[str, object] = settings.get("mcpServers") or {}
	return [name for name in servers if name != OWN]


def remembered(path: Path | None = None) -> dict[str, list[str]]:
	""" The servers the sessions loaded, with their tools, as `KNOWN` keeps them. """
	try:
		known: dict[str, list[str]] = json.loads((path or KNOWN).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return {}
	return known


def merged(known: Mapping[str, list[str]], seen: Mapping[str, list[str]]) -> dict[str, list[str]]:
	""" What was known, with the servers a session just loaded: a server that came with no tool, as when denied, keeps its old ones.

	>>> merged({"blender": ["look"], "bot": ["send"]}, {"blender": [], "unityMCP": ["play"]})
	{'blender': ['look'], 'bot': ['send'], 'unityMCP': ['play']}
	"""
	result = {server: list(tools) for server, tools in known.items()}
	for server, tools in seen.items():
		result[server] = sorted(set(tools)) if tools else result.get(server, [])
	return result


def remember(known: Mapping[str, list[str]], path: Path | None = None) -> None:
	path = path or KNOWN
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(json.dumps(known, indent=1), encoding="utf-8")

