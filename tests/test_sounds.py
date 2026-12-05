""" Packs of chimes as data folders: notes or WAV files, a broken pack told, and a pack rung as soon as the config picks it. """
# Imports
import wave
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

import clairechan.config
from clairechan import modules
from clairechan.assistant import Assistant
from clairechan.config import DEFAULTS, Config
from clairechan.overlay import avatar as avatar_module, sounds
from clairechan.overlay.avatar import Avatar, Pill

# Constants
MANIFEST: str = 'format = 1\nname = "Clicks"\nlicense = "CC0-1.0"\n'


# Functions
def pack(id: str, cues: str, wav: str = "") -> Path:
	""" A pack of the user's, of the manifest's `cues` lines, with a short stereo WAV called `wav` when given. """
	folder = modules.USER_MODULES / "sounds" / id
	folder.mkdir(parents=True)
	(folder / "sounds.toml").write_text(MANIFEST + cues, encoding="utf-8")
	if wav:
		with wave.open(str(folder / wav), "wb") as file:
			file.setnchannels(2)
			file.setsampwidth(2)
			file.setframerate(22050)
			file.writeframes(np.array([[16384, -16384], [0, 32767], [-32768, 0]], np.int16).tobytes())
	return folder


def test_the_default_pack_rings_bells_from_notes() -> None:
	bells = sounds.current()
	assert (bells.id, bells.license) == ("bells", "MIT, as ClaireChan's code")
	assert bells.sounds["wake"].rate == sounds.RATE
	assert np.array_equal(bells.sounds["done"].samples, sounds.bell(1046.5, 1318.5, 1568.0))
	assert modules.told() == []


def test_a_pack_mixes_notes_and_a_wav_of_its_folder() -> None:
	pack("clicks", 'wake = [440, 660.5]\ndone = "done.wav"\n', wav="done.wav")
	clicks = sounds.use("clicks")
	assert np.array_equal(clicks.sounds["wake"].samples, sounds.bell(440.0, 660.5))
	done = clicks.sounds["done"]
	assert done.rate == 22050
	assert done.samples.tolist() == [[0.5, -0.5], [0.0, 32767 / 32768], [-1.0, 0.0]]
	assert ("clicks", "Clicks") in sounds.available()


@pytest.mark.parametrize(("cues", "why"), [
	('wake = [440]\ndone = "gone.wav"\n', "gone.wav does not read"),
	("wake = [440]\n", "gives no done"),
	('wake = ["la"]\ndone = [440]\n', "neither a WAV file nor a list of notes"),
])
def test_a_broken_pack_is_told_and_leaves_her_the_bells(cues: str, why: str) -> None:
	pack("clicks", cues)
	assert sounds.use("clicks").id == "bells"
	assert ("clicks", "Clicks") not in sounds.available()
	problems = modules.told()
	assert len(problems) == 1
	assert why in problems[0]


def test_a_pack_picked_in_the_config_rings_at_once(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
	played: list[tuple[list[float], int]] = []

	def play(samples: sounds.Samples, rate: int) -> None:
		played.append((samples.tolist(), rate))

	monkeypatch.setattr(avatar_module.sd, "play", play)
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	pack("clicks", 'wake = [440]\ndone = "done.wav"\n', wav="done.wav")
	config = Config.load()
	assistant = Assistant(Avatar(), Pill(), config)
	assistant.on_config(replace(config, sounds="clicks"), ["sounds"])
	assert sounds.current().id == "clicks"
	assert played == [([[0.5, -0.5], [0.0, 32767 / 32768], [-1.0, 0.0]], 22050)]
	assistant.avatar.close()
	assistant.pill.close()

