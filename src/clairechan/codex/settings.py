""" Account-local Codex overrides and the user's shared Claude configuration. """
import json
import sys
import tomllib
from pathlib import Path
from typing import TypedDict

from clairechan.claude_code import CONFIG, instructions, mcp_servers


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


def overrides(home: Path, ours: dict[str, Server], denied: list[str]) -> dict[str, object]:
	""" Leave the user's sandbox and native servers intact. `ours`, ClaireChan's and the hub's servers, live only in this process. """
	path = home / "config.toml"
	native = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
	config: dict[str, object] = {}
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


def guidance(folder: Path, additions: str) -> str:
	""" Personal rules, project instructions, memory and skill locations available to either engine. """
	files = [CONFIG / "CLAUDE.md", *sorted((CONFIG / "rules").rglob("*.md")), folder / "CLAUDE.md"]
	parts = [additions or instructions()]
	parts.extend(f"{path}:\n{path.read_text(encoding='utf-8', errors='replace')[:32000]}" for path in files if path.is_file())
	for path in (CONFIG / "memory", CONFIG / "projects", CONFIG / "skills", folder / ".claude" / "skills"):
		if path.is_dir():
			parts.append(f"Use relevant memory and skills under {path}. Read a skill's SKILL.md before using it.")
			if path.name == "skills":
				parts.extend(str(skill) for skill in sorted(path.glob("*/SKILL.md")))
	return "\n\n".join(parts)

