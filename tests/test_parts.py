""" Parts of her replaced by packages: a subclass of the default class, refused otherwise, combined when several replace one,
and the members marked for them kept in a snapshot, their public API. """
# Imports
import importlib
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from clairechan import modules, parts
from clairechan.config import Config
from clairechan.face import avatar as avatar_module
from clairechan.face.assistant import Assistant
from clairechan.face.avatar import Avatar
from clairechan.face.avatar.pill import Pill
from clairechan.parts import ROLES, marked, part
from clairechan.voice.listener import Listener

# Constants
SNAPSHOT: Path = Path(__file__).with_name("parts_api.txt")
""" The members marked for each role, which `CLAIRECHAN_SNAPSHOT=1` writes again after a deliberate change. """


# Classes
class Cheerful(Assistant):
	""" A package's assistant that smiles after each reply. """
	smiled = 0

	def after_reply(self, reply: str) -> None:
		super().after_reply(reply)
		type(self).smiled += 1


class Polite(Assistant):
	def on_unknown_command(self, text: str) -> bool:
		return text == "merci" or super().on_unknown_command(text)


class Quiet(Assistant):
	def on_unknown_command(self, text: str) -> bool:
		return text == "chut" or super().on_unknown_command(text)


class Stranger:
	""" No assistant at all. """


# Functions
def silent(_cue: str) -> None:
	""" Stands in for the chimes. """


def provide(monkeypatch: pytest.MonkeyPatch, *found: tuple[str, str, object]) -> None:
	""" Packages declaring parts, as (package, role, class), in place of the installed ones. """
	entries = [
		SimpleNamespace(
			name=role, value=f"{package}:{getattr(cls, '__name__', cls)}", dist=SimpleNamespace(name=package),
			load=lambda cls=cls: cls,
		)
		for package, role, cls in found
	]

	def entry_points(*, group: str) -> list[SimpleNamespace]:
		return entries if group == parts.GROUP else []

	monkeypatch.setattr(modules, "entry_points", entry_points)
	monkeypatch.setattr(parts, "ORDER", [])
	modules.told()


@pytest.fixture
def quiet_chimes(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(avatar_module, "chime", silent)


def test_a_package_replaces_her_assistant_and_reacts_after_each_reply(quiet_chimes: None, monkeypatch: pytest.MonkeyPatch) -> None:
	provide(monkeypatch, ("cheer", "assistant", Cheerful), ("other", "avatar", Avatar))
	assert part("pill", Pill) is Pill
	assistant = part("assistant", Assistant)(Avatar(), Pill(), Config.load())
	assert isinstance(assistant, Cheerful)
	assistant.on_stop("Done.")
	assert Cheerful.smiled == 1
	assert modules.told() == []


def test_building_a_role_loads_only_the_packages_of_that_role(monkeypatch: pytest.MonkeyPatch) -> None:
	provide(monkeypatch, ("cheer", "assistant", Cheerful))
	entries = modules.entry_points

	def explode() -> None:
		raise RuntimeError("loaded for another role")

	elsewhere = SimpleNamespace(name="avatar", value="broken:Avatar", dist=SimpleNamespace(name="broken"), load=explode)

	def with_elsewhere(*, group: str) -> list[object]:
		return [*entries(group=group), elsewhere]

	monkeypatch.setattr(modules, "entry_points", with_elsewhere)
	assert part("assistant", Assistant) is Cheerful
	assert modules.told() == []


def test_a_class_that_does_not_derive_from_the_default_is_refused_and_told(monkeypatch: pytest.MonkeyPatch) -> None:
	provide(monkeypatch, ("odd", "assistant", Stranger))
	assert part("assistant", Assistant) is Assistant
	assert modules.told() == ["The assistant of odd (odd:Stranger) is no subclass of Assistant, so it is left out"]


def test_two_packages_replacing_one_part_combine_in_the_order_of_the_modules_setting(
	quiet_chimes: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
	provide(monkeypatch, ("quiet", "assistant", Quiet), ("polite", "assistant", Polite))
	combined = part("assistant", Assistant)
	assert combined.__mro__[1:4] == (Quiet, Polite, Assistant)
	assistant = combined(Avatar(), Pill(), Config.load())
	assert assistant.on_unknown_command("merci") and assistant.on_unknown_command("chut")
	assert not assistant.on_unknown_command("bonjour")

	parts.ORDER[:] = ["quiet", "polite"]
	assert part("assistant", Assistant).__mro__[1:3] == (Polite, Quiet)


def test_every_part_built_is_a_known_role_and_its_marked_members_match_the_snapshot() -> None:
	source = Path(parts.__file__).parent
	built = {role for path in source.rglob("*.py") for role in re.findall(r'\bpart\("(\w+)"', path.read_text(encoding="utf-8"))}
	assert built == set(ROLES)

	lines: list[str] = []
	for role, target in ROLES.items():
		module, name = target.split(":")
		cls = getattr(importlib.import_module(module), name)
		assert f"inheritable {name}" in marked(cls), role
		lines += [f"{role}: {member}" for member in marked(cls)]
	api = "\n".join(lines) + "\n"
	if os.environ.get("CLAIRECHAN_SNAPSHOT"):
		SNAPSHOT.write_text(api, encoding="utf-8", newline="\n")
	assert SNAPSHOT.read_text(encoding="utf-8") == api, "The public API of the parts changed: run with CLAIRECHAN_SNAPSHOT=1"



def test_importing_the_api_of_the_face_loads_nothing_of_the_core() -> None:
	code = (
		"import sys, clairechan.api, clairechan.api.face\n"
		"print(sorted(name for name in sys.modules if name.startswith('clairechan.app')))"
	)
	result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True)
	assert result.stdout.strip() == "[]"


def test_a_listener_hook_drops_or_changes_what_whisper_heard() -> None:
	class Deaf(Listener):
		def after_transcribe(self, text: str, language: str) -> str:
			return "" if "secret" in text else super().after_transcribe(text, language)

	listener = Deaf(Config.load())
	woken: list[bool] = []
	listener.woke.connect(lambda: woken.append(True))
	listener.hear("Hey Claire, secret", "en", ended=True)
	assert woken == []
	listener.hear("Hey Claire", "en", ended=True)
	assert woken == [True]

