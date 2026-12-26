""" The tool matrix: three levels of switches, the actions and tools it leaves on, its file, and the groups packages add. """
# Imports
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from clairechan import matrix, modules
from clairechan.face import actions
from clairechan.face.actions import Action, Group, tools
from clairechan.i18n import tr
from clairechan.matrix import Matrix, Theme


# Functions
@pytest.fixture
def current(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
	""" A matrix with everything on, saved to a file of its own. """
	monkeypatch.setattr(actions, "CURRENT", [Matrix()])
	monkeypatch.setattr(actions, "SERVERS", {})
	monkeypatch.setattr(matrix, "FILE", tmp_path / "tools.toml")
	return tmp_path / "tools.toml"


def names(*, child: bool = False) -> list[str]:
	return [tool["name"] for tool in tools.listed(child=child)]


def test_a_group_switched_off_leaves_the_tools_and_the_phrases_and_comes_back_with_its_tools(current: Path) -> None:
	assert "minecraft_start" in names(child=True)
	revision = actions.CURRENT[0].revision
	actions.switch("minecraft/minecraft/minecraft_quit", on=False)
	actions.switch("minecraft", on=False)
	assert not any(name.startswith("minecraft") for name in names(child=True))
	assert actions.route("Coupe le son.")

	actions.switch("keys", on=False)
	assert actions.route("Coupe le son.") is None
	assert "mute" not in actions.phrases()

	actions.switch("minecraft", on=True)
	assert "minecraft_start" in names(child=True)
	assert "minecraft_quit" not in names(child=True)
	assert matrix.load(current) == actions.CURRENT[0]
	assert actions.CURRENT[0].revision > revision


def test_vital_groups_never_go_off(current: Path) -> None:
	actions.switch("session", on=False)
	actions.switch("conversations/conversations", on=False)
	assert {"stop_all", "model", "conversations"} <= set(names())
	assert actions.route("Arrête tout.")


def test_the_file_declares_themes_that_take_groups_and_servers_from_their_default_place(current: Path) -> None:
	current.write_text(
		'revision = 7\noff = ["games/minecraft/minecraft_quit"]\n\n'
		'[groups.games]\ntitle = "Games"\nactions = ["minecraft", "keys"]\nservers = ["unityMCP"]\n',
		encoding="utf-8",
	)
	assert actions.reload_matrix()
	assert not actions.reload_matrix()
	actions.SERVERS.update({"unityMCP": ["play"], "blender": []})
	where = actions.layout()
	assert where.themes[0] == Theme("games", "Games", ("minecraft", "keys"), ("unityMCP",))
	assert where.theme_of["blender"] == matrix.OTHER
	assert "minecraft" not in [theme.id for theme in where.themes[1:]]
	assert "minecraft_quit" not in names() and "minecraft_start" in names()
	assert actions.CURRENT[0].server_on(where, "unityMCP")
	assert not actions.CURRENT[0].switched("games", on=False).server_on(where, "unityMCP", "play")


def test_a_switch_writes_a_file_it_reads_again_whatever_the_id_of_a_declared_theme(current: Path) -> None:
	current.write_text('[groups."été"]\ntitle = "Été"\nactions = ["keys"]\n', encoding="utf-8")
	assert actions.reload_matrix()
	actions.switch("été", on=False)
	assert matrix.load(current) == actions.CURRENT[0]
	assert "mute" not in names()


def test_a_broken_file_keeps_the_matrix_read_before(current: Path) -> None:
	actions.switch("minecraft", on=False)
	current.write_text("off = [", encoding="utf-8")
	with pytest.raises(ValueError, match=r"tools.toml"):
		actions.reload_matrix()
	current.write_text('off = "minecraft"', encoding="utf-8")
	with pytest.raises(ValueError, match=r"tools\.toml: .*\$\.off"):
		actions.reload_matrix()
	assert not actions.CURRENT[0].is_on("minecraft")


def test_a_package_adds_a_group_replaces_an_action_by_name_and_a_broken_one_is_told(monkeypatch: pytest.MonkeyPatch) -> None:
	extra = ModuleType("extra")
	extra.__dict__.update(
		GROUP=Group("lights", "Lights", servers=("homeassistant",)),
		ACTIONS=[
			Action("lights_on", "Turns the lights on.", run=lambda _: tr("Light.", "Lumière."), phrases="allume"),
			Action("mute", "Mutes the speakers of the living room.", run=lambda _: "Muted."),
		],
	)
	mixed = ModuleType("mixed")
	mixed.__dict__.update(GROUP=Group("mixed", "Mixed"), ACTIONS=["lights_on"])
	entries = [
		SimpleNamespace(name="lights", value="extra", dist=None, load=lambda: extra),
		SimpleNamespace(name="empty", value="empty", dist=None, load=lambda: ModuleType("empty")),
		SimpleNamespace(name="mixed", value="mixed", dist=None, load=lambda: mixed),
	]
	def entry_points(*, group: str) -> list[SimpleNamespace]:
		return entries if group == actions.ENTRY_GROUP else []
	monkeypatch.setattr(modules, "entry_points", entry_points)
	modules.told()

	groups = actions.loaded_groups()
	combined = actions.combined(groups)
	assert groups[-1][0].id == "lights"
	assert [action.group for action in combined if action.name in ("lights_on", "mute")] == ["lights", "lights"]
	assert [action.name for action in combined].count("mute") == 1
	left_out = "hold no GROUP and list of ACTIONS, so they are left out"
	assert modules.told() == [f"The actions of empty {left_out}", f"The actions of mixed {left_out}"]
	layout = Matrix().layout(group for group, _ in groups)
	assert layout.theme_of["homeassistant"] == "lights"

