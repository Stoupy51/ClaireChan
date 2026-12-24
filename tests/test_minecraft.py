""" The test Minecraft clients: their bridge answers the tools, and each starts from the user's install with its project's pack. """
# Imports
import json
import os
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import override

import pytest
from stouputils.typing import JsonDict

from clairechan import hidden_desktop
from clairechan.config import Config
from clairechan.face.actions import find
from clairechan.face.actions.minecraft import service as minecraft


# Functions
@pytest.fixture
def minecraft_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	""" A Minecraft install with a mod, a pack and options, beside test clients that start nothing and answer nothing. """
	install = tmp_path / "install"
	(install / "mods").mkdir(parents=True)
	(install / "mods" / "sodium-fabric.jar").touch()
	(install / "mods" / "axiom.jar").touch()
	(install / "config").mkdir()
	(install / "servers.dat").touch()
	(install / "resourcepacks").mkdir()
	(install / "resourcepacks" / "switch_pack.zip").touch()
	(install / "options.txt").write_text('guiScale:2\noverrideWidth:0\nresourcePacks:["vanilla","file/old.zip"]\n', encoding="utf-8")
	(tmp_path / "client" / "mods").mkdir(parents=True)
	(tmp_path / "client" / "mods" / "jei.jar").touch()

	def no_launch(command: str, cwd: str) -> None:
		pass

	def not_running(client: int, _route: str, _body: JsonDict | None = None) -> str:
		return f"Test client {client} is not running."

	monkeypatch.setattr(hidden_desktop, "run", no_launch)
	monkeypatch.setattr(minecraft, "CLIENT", tmp_path / "client")
	monkeypatch.setattr(minecraft, "LEASES", tmp_path / "leases")
	monkeypatch.setattr(minecraft, "call", not_running)
	return install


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


def test_two_sessions_starting_a_minecraft_client_at_once_get_different_ones(
	tmp_path: Path, minecraft_install: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	commands: list[str] = []
	def launch(command: str, cwd: str) -> None:
		commands.append(command)
	monkeypatch.setattr(hidden_desktop, "run", launch)
	settings = replace(Config.load(user=False), minecraft_install=str(minecraft_install))

	# Gradle wrote the command of the first client, that of the second before its mod changed, and none for the third
	(tmp_path / "client" / "src").mkdir()
	(tmp_path / "client" / "build" / "commands").mkdir(parents=True)
	for at, name in enumerate((
		"build.gradle", "gradle.properties", "build/commands/runClient2.json", "src/Bridge.java", "build/commands/runClient.json",
	), 1):
		(tmp_path / "client" / name).write_text('["java", "Main", "--username", "ClaireChan"]', encoding="utf-8")
		os.utime(tmp_path / "client" / name, (at, at))

	answers = [minecraft.start(str(tmp_path), "", settings) for _ in range(4)]
	assert commands[0] == "java Main --username ClaireChan"
	assert [command.split()[3:5] for command in commands[1:]] == [["writeCommands", "runClient2"], ["writeCommands", "runClient3"]]
	assert answers[3] == "All 3 test clients are in use."
	run3 = tmp_path / "client" / "run3"
	assert "overrideWidth:1280" in (run3 / "options.txt").read_text(encoding="utf-8").splitlines()
	assert sorted(jar.name for jar in (run3 / "mods").iterdir()) == ["jei.jar", "sodium-fabric.jar"]


def test_a_minecraft_test_client_loads_the_resource_pack_of_its_project(
	tmp_path: Path, minecraft_install: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	packs = {"Switch": "switch_pack.zip"}
	settings = replace(Config.load(user=False), minecraft_install=str(minecraft_install), minecraft_packs=packs)

	assert minecraft.start(str(tmp_path / "Switch"), "", settings).startswith("Test client 1 is starting")
	run = tmp_path / "client" / "run"
	assert (run / "resourcepacks" / "switch_pack.zip").exists()
	assert 'resourcePacks:["vanilla","file/switch_pack.zip"]' in (run / "options.txt").read_text(encoding="utf-8").splitlines()

	# A call over the tool leaves out the argument it does not give
	monkeypatch.setattr(Config, "load", lambda: settings)
	assert str(find("minecraft_start").run({"folder": str(tmp_path / "Other")})).startswith("Test client 2 is starting")

