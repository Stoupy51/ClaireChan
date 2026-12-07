""" Skins as data folders: what a skin.toml must tell, the poses a skin may lack, and a skin worn again as the config changes. """
# Imports
import struct
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

import clairechan.config
from clairechan import modules, windows as windows_module
from clairechan.assistant import Assistant
from clairechan.config import DEFAULTS, Config
from clairechan.overlay import skin as skins
from clairechan.overlay.avatar import Avatar
from clairechan.voice.engines.base import Vowels

# Constants
MANIFEST: str = 'format = 1\nname = "Plain"\nauthor = "Tests"\nlicense = "CC0-1.0"\ncanvas = [850, 608]\n'
POSES: tuple[str, ...] = ("idle", "idle_blink", "idle_talk_open")


# Functions
def plain_skin(
	id: str = "plain", manifest: str = MANIFEST, poses: tuple[str, ...] = POSES, size: tuple[int, int] = skins.CANVAS,
) -> Path:
	""" A skin of the user's, of plain sprites of `size` for each of `poses`. """
	folder = modules.USER_MODULES / "skins" / id
	folder.mkdir(parents=True)
	(folder / "skin.toml").write_text(manifest, encoding="utf-8")
	image = QImage(*size, QImage.Format.Format_ARGB32)
	image.fill(QColor(200, 120, 80))
	for pose in poses:
		image.save(str(folder / f"{pose}.png"))
	return folder


def test_the_default_skin_reads_with_its_face_and_its_mouths() -> None:
	skin = skins.current()
	assert (skin.id, skin.face.width()) == ("claire", 240)
	assert skin.talk["hello"] == ("hello_talk_open", "hello_talk_wide")
	assert {"idle", "happy", "thinking_blink"} <= skin.poses
	assert modules.told() == []


def test_her_face_is_cropped_into_a_png_without_a_screen() -> None:
	png = skins.face_png(skins.current(), 64)
	image = QImage.fromData(png)
	assert png.startswith(b"\x89PNG")
	assert (image.width(), image.height()) == (64, 64)


def test_her_icon_is_her_face_in_a_disc_at_every_size_windows_shows() -> None:
	ico = skins.icon_file(skins.current()).read_bytes()
	entries = [struct.unpack_from("<II", ico, 6 + 16 * index + 8) for index in range(struct.unpack_from("<H", ico, 4)[0])]
	images = [QImage.fromData(ico[offset:offset + length]) for length, offset in entries]
	assert [image.width() for image in images] == [16, 32, 48, 256]
	assert (images[-1].pixelColor(0, 0).alpha(), images[-1].pixelColor(128, 128).alpha()) == (0, 255)


def test_a_skin_of_the_users_is_worn_and_listed_by_its_name() -> None:
	plain_skin()
	assert skins.use("plain").name == "Plain"
	assert skins.current().talk == {"idle": ("idle_talk_open",)}
	assert ("plain", "Plain") in skins.available()


@pytest.mark.parametrize(("manifest", "poses", "size", "why"), [
	(MANIFEST.replace('license = "CC0-1.0"\n', ""), POSES, skins.CANVAS, "no license"),
	(MANIFEST.replace("[850, 608]", "[512, 512]"), POSES, skins.CANVAS, "its canvas is [512, 512]"),
	(MANIFEST, ("idle", "idle_blink"), skins.CANVAS, "no idle_talk_open.png"),
	(MANIFEST, POSES, (512, 512), "idle.png is 512x512"),
])
def test_a_broken_skin_is_told_and_leaves_her_in_the_default_one(
	manifest: str, poses: tuple[str, ...], size: tuple[int, int], why: str,
) -> None:
	plain_skin(manifest=manifest, poses=poses, size=size)
	assert skins.use("plain").id == "claire"
	assert ("plain", "Plain") not in skins.available()
	problems = modules.told()
	assert len(problems) == 1
	assert why in problems[0]


def test_a_missing_skin_is_told_and_leaves_her_in_the_default_one() -> None:
	assert skins.use("gone").id == "claire"
	assert modules.told() == ["There is no skin gone"]


def test_a_pose_the_skin_lacks_shows_as_idle_and_she_talks_with_the_mouths_it_has(app: QApplication) -> None:
	plain_skin()
	skins.use("plain")
	avatar = Avatar()
	said: Vowels = ((0.0, "a"), (1.0, ""))
	avatar.set_expression("happy", talking=True)
	assert avatar.frame == "happy"
	assert avatar.sprite(avatar.frame) is avatar.sprites["idle"]
	avatar.speak(said)
	assert avatar.expression == "idle"
	avatar.move_mouth(0.5, said)
	assert avatar.frame == "idle_talk_open"
	avatar.close()


def test_a_skin_set_in_the_config_is_worn_at_once_by_her_pill_and_her_tray_icon(
	app: QApplication, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	plain_skin()
	config = Config.load()
	windows = windows_module.Windows(config)
	windows.assistant = Assistant(windows.avatar, windows.pill, config)
	windows.avatar.reskinned.connect(windows.follow_skin)
	before = windows.pill.face.toImage()
	windows.assistant.on_config(replace(config, skin="plain"), ["skin"])
	assert windows.avatar.skin.id == "plain"
	assert set(windows.avatar.sprites) == set(POSES)
	assert windows.pill.face.toImage() != before
	assert not windows.tray.icon().isNull()
	windows.tray.hide()
	windows.avatar.close()
	windows.pill.close()

