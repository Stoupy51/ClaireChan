""" The tray icon: its menu, in submenus, and starting the app with Windows. """
# Imports
import json
import logging
import os
import sys
import threading
import urllib.request
import winreg
from functools import partial
from pathlib import Path

import stouputils as stp
from PySide6.QtCore import QRect, QSize, Signal
from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import QSystemTrayIcon
from stouputils.typing import JsonDict

from clairechan import actions
from clairechan.config import (
	BUBBLE_HEIGHT_CHOICES,
	BUBBLE_WIDTH_CHOICES,
	CLICK_CHOICES,
	FPS_CHOICES,
	USER_CONFIG,
	ZOOM_CHOICES,
	Config,
)
from clairechan.matrix import SEPARATOR, Theme
from clairechan.modules import characters, skins
from clairechan.overlay import sounds
from clairechan.overlay.avatar import face
from clairechan.overlay.menu import Checklist, Choice, Entry, KeyPicker, Menu, Row, Slider, Submenu, Switch
from clairechan.parts import part
from clairechan.paths import APP_DATA, LOG_FILE
from clairechan.voice import engines
from clairechan.voice.japanese import API

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
SIZES: tuple[str, ...] = tuple(f"{choice:.0%}" for choice in ZOOM_CHOICES)
""" The texts of the size sliders. """
WIDTHS: tuple[str, ...] = tuple(map(str, BUBBLE_WIDTH_CHOICES))
HEIGHTS: tuple[str, ...] = tuple(map(str, BUBBLE_HEIGHT_CHOICES))
""" The texts of the sliders of her bubble's width and height, in pixels. """
CLICKS: tuple[str, ...] = ("Conversations", "Agent usage", "Usage by conversation", "Close")
""" The texts of `CLICK_CHOICES` in the menu. """
TYPING_SPEEDS: tuple[float, ...] = (20.0, 40.0, 60.0, 80.0, 120.0, 200.0, 400.0)
""" Letters per second of her bubble the slider lists. """
SPEEDS: tuple[str, ...] = tuple(f"{speed:g}" for speed in TYPING_SPEEDS)
PAUSES: tuple[float, ...] = (3.0, 5.0, 8.0, 10.0, 15.0, 20.0, 30.0, 60.0)
""" Seconds of silence that send a spoken request, as the slider lists them. """
LANGUAGES: tuple[tuple[str, str], ...] = (("auto", "Detect"), ("en", "English"), ("fr", "French"))
""" The values of `language` the menu offers, with their texts. """
MODELS: tuple[tuple[str, str], ...] = (("sonnet", "Sonnet"), ("opus", "Opus"), ("haiku", "Haiku"))
ENGINE_LABELS: dict[str, str] = {"aivisspeech": "AivisSpeech", "voicevox": "VOICEVOX", "windows": "Windows", "sapi": "Windows (SAPI)"}
VOICE_LANGUAGES: tuple[tuple[str, str], ...] = (("ja", "Japanese"), ("same", "As written"))
WHISPER_MODELS: tuple[tuple[str, str], ...] = (
	("auto", "Auto"), ("base", "Base"), ("small", "Small"), ("medium", "Medium"),
	("large-v3-turbo", "Large v3 turbo"), ("large-v3", "Large v3"),
)
""" Whisper's models the Listening menu offers, read when she starts. """
""" The models of the session and of its agent the menu offers, with their texts. """
HINTS: dict[str, str] = {
	"Open the session": "Opens the conversation your voice talks to.",
	"Session": "Your conversations, the context of the current one, and the usage of your plan and of the agents.",
	"Conversations": "Lists your conversations, the one your voice talks to marked.",
	"Session context": "How full the context window of the current conversation is.",
	"Plan usage": "How much of your 5-hour window and of your week is used.",
	"Agent usage": "Tokens the background agents used over the last day, by model.",
	"Character": "Who she is: name, skin, chimes, voice, personality and wake phrase at once.",
	"Skin": "Her drawings, in place of the character's.",
	"Size": "How big she is on screen.",
	"Text size": "Size of her speech bubble and its text.",
	"Bubble width": "How far the bubble reaches left of her before a line wraps, in pixels.",
	"Bubble height": "How tall its text gets before scrolling, in pixels.",
	"Typing speed": "Letters per second her bubble types at.",
	"Frame rate": "Frames per second of her windows. VSync follows the screen.",
	"Next screen": "Moves her to the next screen.",
	"Speak aloud": "Says her replies. Translating them takes a little of your plan's usage.",
	"Volume": "How loud she is. At 0%, her voice processes stop once the menu closes.",
	"Engine": "The program that turns her lines into sound.",
	"Says": "Her lines translated into Japanese, or said as they are written.",
	"Voice style": "Which voice of the engine she speaks with.",
	"Chimes": "Sounds as she starts listening and as a reply ends.",
	"Wake phrase": "Listens for her name. Off with push to talk keys set, only those keys reach her.",
	"Wake gate": "On: a small model waits for her name before Whisper hears anything, which spares the graphics card. "
		"Off: Whisper hears everything. Always on without an NVIDIA card.",
	"Push to talk": "Keys to hold while you speak, without the wake phrase. Click, then press them.",
	"Language": "Language of the speech recognition. Detect picks it on each sentence.",
	"Whisper model": "Speech recognition model. Bigger hears better and takes more memory. Applies at her next start.",
	"Pause": "Seconds of silence after which she sends what you said.",
	"Correct messages": "Experimental. Claude Haiku fixes the glossary's words Whisper misheard in what you say to her, "
		"on the PC and in the web app, before it is sent. Takes a little of your plan's usage.",
	"Correct dictation": "Experimental. Claude Haiku fixes the glossary's words Whisper misheard in what Ctrl held with "
		"the push to talk keys types, then typed a sentence at a time. Takes a little of your plan's usage.",
	"Microphones": "What a meeting transcription records. Default: the one of Windows.",
	"Speakers": "What a meeting transcription records. Default: the one of Windows.",
	"Name the voices": "Experimental. After a meeting, writes a copy that tells the voices apart.",
	"Close key": "Keys that do what the cross of her bubble does, from any window.",
	"On click": "What a click on her does.",
	"Session model": "The model that answers your requests.",
	"Agent model": "The model of the agent that takes the complicated requests, in the background.",
	"Commit her changes": "When she changes her own code, she commits it herself instead of leaving it for your review.",
	"Shorter outputs (RTK)": "Shortens what shell commands print before the model reads it, which saves tokens. Needs RTK.",
	"Tools": "Switches her tools and MCP servers on and off, by group.",
	"Whole group": "Switches the whole group on or off. The switches under it are kept for when it is back on.",
	"Its tools": "The tools of the row above, each switched on or off on its own.",
	"Open the config": "Opens config.toml, which holds every setting.",
	"View the log": "Opens her log, to see what went wrong.",
	"Open the folder": "Opens the folder of her settings and data.",
	"Start with Windows": "Starts her when you sign in.",
}
""" What each row of the menu says as the cursor stays on it, by its label. """
STYLES_TIMEOUT_S: float = 2.0
""" How long AivisSpeech may take to list its voices, which it does only while it runs. """
RUN_KEY: str = r"Software\Microsoft\Windows\CurrentVersion\Run"
""" Registry key, under HKEY_CURRENT_USER, of the programs Windows starts at logon. """
LAUNCHER: Path = Path(sys.prefix) / "Scripts" / "clairechan.exe"
""" Entry point that `uv sync` installs in the project environment, which starts the app in the background. """


# Classes
@stp.inheritable
class Tray(QSystemTrayIcon):
	open_session = Signal()
	action_requested = Signal(str)
	""" The name of an action picked in the menu. """
	next_screen = Signal()
	""" Her avatar is to stand on the next screen. """
	quit_requested = Signal()
	volume_changed = Signal(float)
	""" The volume of her voice the slider was moved to, from 0 to 1. """

	fps_changed = Signal(str)
	""" The frame rate, one of `FPS_CHOICES`, the slider was moved to. """

	zoom_changed = Signal(float)
	""" The size of her avatar, one of `ZOOM_CHOICES`, the slider was moved to. """

	bubble_width_changed = Signal(int)
	""" The width of her bubble, one of `BUBBLE_WIDTH_CHOICES`, the slider was moved to. """

	bubble_height_changed = Signal(int)
	""" The height of her bubble, one of `BUBBLE_HEIGHT_CHOICES`, the slider was moved to. """

	push_to_talk_changed = Signal(tuple)
	""" The virtual keys recorded for push to talk, empty when removed. """

	close_key_changed = Signal(tuple)
	""" The virtual keys recorded to close her bubble, empty when removed. """

	click_changed = Signal(str)
	""" What a click on her does, one of `CLICK_CHOICES`, picked in the menu. """

	setting_changed = Signal(str, str)
	""" A key of the config and its new value as a TOML literal, to save at once: the config's reload applies it. """

	styles_found = Signal(list)
	""" The voices AivisSpeech offers, as (style id, text) pairs, listed on a thread. """

	def __init__(self, config: Config) -> None:
		super().__init__(QIcon(face(64)))
		self.setToolTip(config.name)
		self.meeting_microphones = config.meeting_microphones
		self.meeting_speakers = config.meeting_speakers
		self.styles: list[tuple[int, str]] = [(config.voice_style, f"#{config.voice_style}")]
		self.voice_style = Choice("Voice style", "\ue77b", (self.styles[0][1],), 0, self.pick_style)
		self.microphones = Checklist("Microphones", "\ue720", (), set(), self.pick_microphones)
		self.speakers = Checklist("Speakers", "\ue7f5", (), set(), self.pick_speakers)
		self.tools_menu = Submenu("Tools", "\ue71d", [], self.show_tools)
		self.styles_found.connect(self.show_styles)
		self.find_styles()
		self.menu = part("menu", Menu)([
			[
				Entry("Open the session", "\ue8a7", self.open_session.emit),
				Submenu("Session", "\ue9d2", [[
					Entry("Conversations", "\ue8bd", lambda: self.action_requested.emit("conversations")),
					Entry("Session context", "\ue9d2", lambda: self.action_requested.emit("context")),
					Entry("Plan usage", "\uec4a", lambda: self.action_requested.emit("plan_usage")),
					Entry("Agent usage", "\ue9d9", lambda: self.action_requested.emit("agent_usage")),
				]]),
			],
			[
				Submenu("Appearance", "\ue771", self.appearance(config)),
				Submenu("Voice", "\ue767", self.voice(config), self.find_styles),
				Submenu("Listening", "\ue1d6", self.listening(config)),
				Submenu("Meetings", "\ue716", self.meetings(config), self.find_devices),
				Submenu("Controls", "\ue765", self.controls(config)),
				Submenu("Agent", "\ue99a", self.agent(config)),
				self.tools_menu,
				Submenu("System", "\ue713", self.system()),
			],
			[Entry("Quit", "\ue7e8", self.quit_requested.emit)],
		], hints=HINTS)
		self.activated.connect(self.on_activated)

	@stp.overridable
	def appearance(self, config: Config) -> list[list[Row]]:
		skin_values, skin_labels, skin_index = offered(config.skin or skins.DEFAULT, tuple(skins.available()))
		cast_values, cast_labels, cast_index = offered(config.character, tuple(characters.available()))
		return [
			[
				Choice("Character", "\ue77b", cast_labels, cast_index, lambda picked: self.save("character", cast_values[picked])),
				Choice("Skin", "", skin_labels, skin_index, lambda picked: self.save("skin", skin_values[picked])),
				Slider("Size", "\ue799", notch(config.avatar_zoom, ZOOM_CHOICES), self.pick_zoom, SIZES),
				Slider("Text size", "\ue8d2", notch(config.text_zoom, ZOOM_CHOICES), self.pick_text_zoom, SIZES),
				Slider("Bubble width", "\ue9a6", notch(config.bubble_width, BUBBLE_WIDTH_CHOICES), self.pick_width, WIDTHS),
				Slider("Bubble height", "\ue9a7", notch(config.bubble_height, BUBBLE_HEIGHT_CHOICES), self.pick_height, HEIGHTS),
				Slider("Typing speed", "\ue765", notch(config.typing_speed, TYPING_SPEEDS), self.pick_typing_speed, SPEEDS),
				Slider("Frame rate", "\ue916", notch_text(config.fps, FPS_CHOICES), self.pick_fps, FPS_CHOICES),
			],
			[Entry("Next screen", "\ue7f4", self.next_screen.emit)],
		]

	@stp.overridable
	def voice(self, config: Config) -> list[list[Row]]:
		sound_values, sound_labels, sound_index = offered(config.sounds or sounds.DEFAULT, tuple(sounds.available()))
		names = tuple((name, ENGINE_LABELS.get(name, name)) for name in engines.names())
		engine_values, engine_labels, engine_index = offered(config.voice_engine or engines.DEFAULT, names)
		language_values, language_labels, language_index = offered(config.voice_language, VOICE_LANGUAGES)
		return [[
			Switch("Speak aloud", "\ue7f5", config.voice, lambda on: self.save("voice", on)),
			Slider("Volume", "\ue767", config.volume, self.volume_changed.emit),
			Choice("Engine", "\ue8d6", engine_labels, engine_index, lambda picked: self.save("voice_engine", engine_values[picked])),
			Choice(
				"Says", "\ue8c1", language_labels, language_index, lambda picked: self.save("voice_language", language_values[picked]),
			),
			self.voice_style,
			Choice("Chimes", "\uea8f", sound_labels, sound_index, lambda picked: self.save("sounds", sound_values[picked])),
		]]

	@stp.overridable
	def listening(self, config: Config) -> list[list[Row]]:
		language = config.language or "auto"
		values, labels, index = offered(language, LANGUAGES)
		models, model_labels, model_index = offered(config.whisper_model, WHISPER_MODELS)
		return [[
			Switch("Wake phrase", "\ue8f2", config.wake_phrase, lambda on: self.save("wake_phrase", on)),
			Switch("Wake gate", "\ue7ba", config.wake_gate, lambda on: self.save("wake_gate", on)),
			KeyPicker("Push to talk", "\ue720", config.push_to_talk, self.push_to_talk_changed.emit),
			Choice("Language", "\ue774", labels, index, lambda picked: self.save("language", values[picked])),
			Choice("Whisper model", "\ue950", model_labels, model_index, lambda picked: self.save("whisper_model", models[picked])),
			Slider("Pause", "\ue916", notch(config.pause_s, PAUSES), self.pick_pause, texts(PAUSES, "s")),
			Switch("Correct messages", "\ue8ac", config.correct_messages, lambda on: self.save("correct_messages", on)),
			Switch("Correct dictation", "\ue765", config.correct_dictation, lambda on: self.save("correct_dictation", on)),
		]]

	@stp.overridable
	def meetings(self, config: Config) -> list[list[Row]]:
		return [[
			self.microphones,
			self.speakers,
			Switch("Name the voices", "\ue716", config.meeting_diarization, lambda on: self.save("meeting_diarization", on)),
		]]

	@stp.overridable
	def controls(self, config: Config) -> list[list[Row]]:
		return [[
			KeyPicker("Close key", "\ue711", config.close_key, self.close_key_changed.emit),
			Choice("On click", "\ue962", CLICKS, CLICK_CHOICES.index(config.click), self.pick_click),
		]]

	@stp.overridable
	def agent(self, config: Config) -> list[list[Row]]:
		model_values, model_labels, model_index = offered(config.model, MODELS)
		agent_values, agent_labels, agent_index = offered(config.agent_model, MODELS)
		return [[
			Choice("Session model", "\ue99a", model_labels, model_index, lambda picked: self.save("model", model_values[picked])),
			Choice("Agent model", "\ue7ad", agent_labels, agent_index, lambda picked: self.save("agent_model", agent_values[picked])),
			Switch("Commit her changes", "\ue73e", config.commit_changes, lambda on: self.save("commit_changes", on)),
			Switch("Shorter outputs (RTK)", "\ue8c6", config.rtk, lambda on: self.save("rtk", on)),
		]]

	@stp.overridable
	def system(self) -> list[list[Row]]:
		return [[
			Entry("Open the config", "\ue713", lambda: os.startfile(USER_CONFIG)),
			Entry("View the log", "\ue8a5", lambda: os.startfile(LOG_FILE)),
			Entry("Open the folder", "\ue838", lambda: os.startfile(APP_DATA)),
			Switch("Start with Windows", "\ue770", starts_with_windows(), start_with_windows),
		]]

	@stp.overridable
	def tools(self) -> list[list[Row]]:
		""" A submenu per themed group of the tool matrix, those holding only vital groups of actions left out. """
		where = actions.layout()
		return [[
			Submenu(theme.title, "\ue8b7", self.theme_rows(theme, where.titles, where.vital))
			for theme in where.themes if theme.servers or not where.vital.issuperset(theme.actions)
		]]

	def theme_rows(self, theme: Theme, titles: dict[str, str], vital: frozenset[str]) -> list[list[Row]]:
		""" The switch of a themed group, then the switch of each group of actions and each MCP server it holds,
		with a list of their tools. A server switched on or off applies once her session starts again, as she has nothing running.
		"""
		current = actions.CURRENT[0]
		items: list[Row] = []
		held = [
			*((group, titles.get(group, group), "\ue943") for group in theme.actions if group not in vital),
			*((server, server, "\ue968") for server in theme.servers),
		]
		for item, title, glyph in held:
			path = SEPARATOR.join((theme.id, item))
			names = tuple(tools_of(item))
			chosen = {index for index, name in enumerate(names) if current.is_on(SEPARATOR.join((path, name)))}
			items.append(Switch(title, glyph, current.is_on(path), partial(actions.switch, path)))
			if names:
				items.append(Checklist("Its tools", "\ue762", names, chosen, partial(self.pick_tools, path, names), none="None"))
		return [[Switch("Whole group", "\ue8b7", current.is_on(theme.id), partial(actions.switch, theme.id))], items]

	def show_tools(self) -> None:
		""" Lists the themed groups as the matrix stands now, as the Tools submenu opens. """
		self.tools_menu.sections[:] = self.tools()

	def pick_tools(self, path: str, names: tuple[str, ...], chosen: tuple[int, ...]) -> None:
		""" Switches the tool the checklist just checked or unchecked. """
		current = actions.CURRENT[0]
		for index, name in enumerate(names):
			tool = SEPARATOR.join((path, name))
			if current.is_on(tool) != (index in chosen):
				actions.switch(tool, index in chosen)

	def save(self, key: str, value: str | float | bool | tuple[str, ...]) -> None:
		self.setting_changed.emit(key, literal(value))

	def pick_fps(self, value: float) -> None:
		self.fps_changed.emit(picked(value, FPS_CHOICES))

	def pick_zoom(self, value: float) -> None:
		self.zoom_changed.emit(picked(value, ZOOM_CHOICES))

	def pick_text_zoom(self, value: float) -> None:
		self.save("text_zoom", picked(value, ZOOM_CHOICES))

	def pick_width(self, value: float) -> None:
		self.bubble_width_changed.emit(picked(value, BUBBLE_WIDTH_CHOICES))

	def pick_height(self, value: float) -> None:
		self.bubble_height_changed.emit(picked(value, BUBBLE_HEIGHT_CHOICES))

	def pick_typing_speed(self, value: float) -> None:
		self.save("typing_speed", picked(value, TYPING_SPEEDS))

	def pick_pause(self, value: float) -> None:
		self.save("pause_s", picked(value, PAUSES))

	def pick_click(self, index: int) -> None:
		self.click_changed.emit(CLICK_CHOICES[index])

	def pick_style(self, index: int) -> None:
		self.save("voice_style", self.styles[index][0])

	def find_styles(self) -> None:
		""" Lists the voices of AivisSpeech on a thread, as the Voice submenu opens, while the engine may be starting. """
		threading.Thread(target=lambda: self.styles_found.emit(voice_styles()), daemon=True).start()

	def show_styles(self, styles: list[tuple[int, str]]) -> None:
		""" Offers the voices found, the one picked kept first among them when AivisSpeech lacks it. """
		current = self.styles[self.voice_style.index]
		if not styles:
			return
		self.styles = styles if current[0] in dict(styles) else [current, *styles]
		self.voice_style.options = tuple(text for _, text in self.styles)
		self.voice_style.index = next(index for index, (style, _) in enumerate(self.styles) if style == current[0])
		for menu in self.menu.chain():
			menu.update()

	def find_devices(self) -> None:
		""" Lists the microphones and speakers Windows has now, checking those the config names, as the Meetings submenu opens. """
		for row, parts, speakers in (
			(self.microphones, self.meeting_microphones, False), (self.speakers, self.meeting_speakers, True),
		):
			row.options = tuple(device_names(speakers=speakers))
			row.chosen = chosen_devices(parts, row.options)

	def pick_microphones(self, chosen: tuple[int, ...]) -> None:
		self.meeting_microphones = device_parts(self.meeting_microphones, self.microphones.options, chosen)
		self.save("meeting_microphones", self.meeting_microphones)

	def pick_speakers(self, chosen: tuple[int, ...]) -> None:
		self.meeting_speakers = device_parts(self.meeting_speakers, self.speakers.options, chosen)
		self.save("meeting_speakers", self.meeting_speakers)

	def on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
		""" Opens the menu by the icon on a left or a right click, or by the cursor where the system tells no place for the icon. """
		if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.Context):
			icon = self.geometry()
			self.menu.toggle_by(icon if icon.isValid() else QRect(QCursor.pos(), QSize(1, 1)))


# Functions
def tools_of(item: str) -> list[str]:
	""" The tools of a group of actions, or else of an MCP server as far as a session showed them. """
	if names := [action.name for action in actions.ACTIONS if action.group == item]:
		return names
	return actions.SERVERS.get(item, [])


def notch[T: float](value: T, choices: tuple[T, ...]) -> float:
	""" Where a slider across `choices` stands for the one closest to `value`, which the config may hold between two of them.

	>>> notch(1.1, ZOOM_CHOICES), notch(350, BUBBLE_WIDTH_CHOICES), notch(5000, BUBBLE_HEIGHT_CHOICES)
	(0.4, 0.0, 1.0)
	"""
	return min(range(len(choices)), key=lambda index: abs(choices[index] - value)) / (len(choices) - 1)


def notch_text(value: str, choices: tuple[str, ...]) -> float:
	""" Where a slider across `choices` stands for `value`, at its left end for a value it does not list.

	>>> notch_text("60", ("VSync", "30", "60")), notch_text("59", ("VSync", "30", "60"))
	(1.0, 0.0)
	"""
	return choices.index(value) / (len(choices) - 1) if value in choices else 0.0


def picked[T](value: float, choices: tuple[T, ...]) -> T:
	""" The one of `choices` a slider across them was moved to.

	>>> picked(0.4, ZOOM_CHOICES), picked(0.79, BUBBLE_WIDTH_CHOICES)
	(1.0, 800)
	"""
	return choices[round(value * (len(choices) - 1))]


def texts(values: tuple[float, ...], unit: str = "") -> tuple[str, ...]:
	""" The texts of a slider across `values`.

	>>> texts((3.0, 7.5), "s")
	('3s', '7.5s')
	"""
	return tuple(f"{value:g}{unit}" for value in values)


def offered(current: str, known: tuple[tuple[str, str], ...]) -> tuple[tuple[str, ...], tuple[str, ...], int]:
	""" The values a choice offers, their texts, and the index of `current`, added at the end when the menu does not list it,
	as a full model name written in the config.

	>>> offered("opus", MODELS)
	(('sonnet', 'opus', 'haiku'), ('Sonnet', 'Opus', 'Haiku'), 1)
	>>> offered("claude-opus-5-5", MODELS)[1:]
	(('Sonnet', 'Opus', 'Haiku', 'claude-opus-5-5'), 3)
	"""
	values, labels = (tuple(value for value, _ in known), tuple(label for _, label in known))
	if current not in values:
		values, labels = (*values, current), (*labels, current)
	return values, labels, values.index(current)


def literal(value: str | float | bool | tuple[str, ...]) -> str:
	""" `value` as a TOML literal, which `save_setting` writes.

	>>> literal(True), literal(2.0), literal(1431611904), literal("fr"), literal(("Mic (RODE)", "Dock"))
	('true', '2.0', '1431611904', '"fr"', '["Mic (RODE)", "Dock"]')
	"""
	match value:
		case bool():
			return "true" if value else "false"
		case str():
			return json.dumps(value, ensure_ascii=False)
		case tuple():
			return f"[{', '.join(literal(item) for item in value)}]"
		case _:
			return repr(value)


def voice_styles(api: str = API) -> list[tuple[int, str]]:
	""" The styles AivisSpeech offers, each with its voice's name, or none while it is not running. """
	try:
		with urllib.request.urlopen(f"{api}/speakers", timeout=STYLES_TIMEOUT_S) as response:
			speakers: list[JsonDict] = json.loads(response.read())
	except (OSError, ValueError) as error:
		LOG.info("AivisSpeech lists no voices: %s", error)
		return []
	return [(int(style["id"]), f"{speaker['name']} ({style['name']})") for speaker in speakers for style in speaker["styles"]]


def device_names(*, speakers: bool) -> list[str]:
	""" The names Windows gives its speakers, or its microphones, as the meeting transcription matches them. """
	import soundcard as sc

	try:
		return [device.name for device in (sc.all_speakers() if speakers else sc.all_microphones())]
	except Exception as error:
		LOG.warning("No sound devices listed: %s", error)
		return []


def chosen_devices(parts: tuple[str, ...], names: tuple[str, ...]) -> set[int]:
	""" The devices among `names` that one of `parts`, as the config names them, matches, ignoring case.

	>>> sorted(chosen_devices(("rode",), ("Headset", "Microphone (RODE NT-USB)", "RODE Wireless")))
	[1, 2]
	"""
	return {index for index, name in enumerate(names) if any(part.lower() in name.lower() for part in parts)}


def device_parts(parts: tuple[str, ...], names: tuple[str, ...], chosen: tuple[int, ...]) -> tuple[str, ...]:
	""" The `parts` of device names to write once the devices at `chosen` are checked.

	A part that names no device listed now is kept, as for a device unplugged for the day. Another part stays while a device
	it matches stays checked. A device newly checked is named in full.

	>>> device_parts(("RODE", "Dock"), ("Headset", "Microphone (RODE)"), (0,))
	('Dock', 'Headset')
	>>> device_parts(("RODE",), ("Headset", "Microphone (RODE)"), (0, 1))
	('RODE', 'Headset')
	"""
	kept = [part for part in parts if not chosen_devices((part,), names) or chosen_devices((part,), names) & set(chosen)]
	named = [names[index] for index in chosen if not chosen_devices(tuple(kept), (names[index],))]
	return (*kept, *named)


def starts_with_windows() -> bool:
	""" Whether Windows starts her at sign-in, the `Run` key being absent from a profile where nothing ever asked for it. """
	try:
		with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
			winreg.QueryValueEx(key, "ClaireChan")
	except FileNotFoundError:
		return False
	return True


def start_with_windows(enabled: bool) -> None:
	with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_SET_VALUE) as key:
		if enabled:
			winreg.SetValueEx(key, "ClaireChan", 0, winreg.REG_SZ, f'"{LAUNCHER}"')
		else:
			winreg.DeleteValue(key, "ClaireChan")

