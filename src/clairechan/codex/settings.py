""" Account-local Codex overrides and the user's shared Claude configuration. """
# Imports
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import TypedDict

from clairechan.claude_code import CONFIG, instructions, mcp_servers

# Constants
MEMORY_LINES: int = 200
MEMORY_CHARS: int = 25_000
""" How much of MEMORY.md Claude Code loads into a session, the same a Codex thread is given. """


# Classes
class Server(TypedDict, total=False):
	command: str
	args: list[str]
	env: dict[str, str]
	cwd: str
	url: str
	http_headers: dict[str, str]
	enabled: bool
	disabled_tools: list[str]
	default_tools_approval_mode: str


# Functions
def overrides(home: Path, ours: dict[str, Server], denied: list[str]) -> dict[str, object]:
	""" Leave the user's sandbox and native servers intact. `ours`, ClaireChan's and the hub's servers, live only in this process. """
	path = home / "config.toml"
	native = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
	config: dict[str, object] = {"project_doc_fallback_filenames": ["CLAUDE.md"]}
	if "tool_output_token_limit" not in native:
		config["tool_output_token_limit"] = 4096
	if "model_auto_compact_token_limit" not in native:
		config["model_auto_compact_token_limit"] = 120_000

	if sys.platform == "win32" and not native.get("windows", {}).get("sandbox"):
		config["windows"] = {"sandbox": "unelevated"}

	servers = shared_servers()
	servers.update(native.get("mcp_servers", {}))
	servers.update(ours)
	for name, server in servers.items():
		prefix = mcp_servers.deny_rule(name)
		if prefix in denied:
			server["enabled"] = False
		blocked = [rule[len(prefix) + 2:] for rule in denied if rule.startswith(prefix + "__")]
		if blocked:
			server["disabled_tools"] = sorted(set(server.get("disabled_tools", []) + blocked))
	if servers:
		config["mcp_servers"] = servers
	return config


def shared_servers() -> dict[str, Server]:
	""" Only servers installed by the user, never commands from an untrusted repository. """
	path = Path.home() / ".claude.json"
	try:
		servers = json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {})
	except (OSError, ValueError):
		return {}
	result: dict[str, Server] = {}
	for name, server in servers.items():
		if server.get("command"):
			entry: Server = {"command": server["command"], "args": server.get("args", []), "env": server.get("env", {})}
			if server.get("cwd"):
				entry["cwd"] = server["cwd"]
			result[name] = entry
		elif server.get("type") == "http" and server.get("url"):
			result[name] = {"url": server["url"], "http_headers": server.get("headers", {})}
	return result


def guidance(home: Path, folder: Path, additions: str) -> str:
	""" What a Claude Code session loads of the user's files, for a Codex thread: their instructions, rules, memory index and skills.
	Codex reads the project's CLAUDE.md itself, as `overrides` tells it to.
	It reads the AGENTS.md of its `home` too, so a user's file linked there is left out.
	"""
	files = [CONFIG / "CLAUDE.md", *sorted((CONFIG / "rules").rglob("*.md"))]
	native = home / "AGENTS.md"
	parts = [
		additions or instructions(),
		"Keep shell commands short. Search for the relevant lines first. Limit long outputs at the source and print only "
		"the useful parts of tool results. Read another range if needed. Reuse earlier results in this thread.",
	]
	parts.extend(
		f"{path}:\n{path.read_text(encoding='utf-8', errors='replace')[:32000]}"
		for path in files if path.is_file() and not (native.is_file() and path.samefile(native))
	)

	index = CONFIG / "memory" / "MEMORY.md"
	if index.is_file():
		loaded = "\n".join(index.read_text(encoding="utf-8").splitlines()[:MEMORY_LINES])[:MEMORY_CHARS]
		parts.append(
			f"Your memory is {index.parent}, shared with the user's Claude Code sessions: one file per memory, "
			f"in the format of the files already there. Its index, {index}:\n{loaded}"
		)

	skills = [skill for root in (CONFIG / "skills", folder / ".claude" / "skills") for skill in sorted(root.glob("*/SKILL.md"))]
	if skills:
		parts.append("Skills, each a SKILL.md to read before you follow it:\n" + "\n".join(map(skill_line, skills)))
	return "\n\n".join(parts)


def skill_line(skill: Path) -> str:
	""" A skill as Claude Code lists it: its name and the `description` of its frontmatter, which says when to use it. """
	found = re.search(r"^description:\s*(.*)$", skill.read_text(encoding="utf-8"), re.MULTILINE)
	return f"- {skill.parent.name}: {found[1] if found else ''} ({skill})"

