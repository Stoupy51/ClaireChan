""" The tray icon: its menu, and starting the app with Windows. """
# Imports
import os
import sys
import winreg
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Signal
from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import QSystemTrayIcon

from clairechan.config import (
	APP_DATA,
	BUBBLE_HEIGHT_CHOICES,
	BUBBLE_WIDTH_CHOICES,
	CLICK_CHOICES,
	FPS_CHOICES,
	LOG_FILE,
	USER_CONFIG,
	ZOOM_CHOICES,
)
from clairechan.overlay.avatar import face
from clairechan.overlay.menu import Choice, Entry, KeyPicker, Menu, Slider, Switch

# Constants
SIZES: tuple[str, ...] = tuple(f"{choice:.0%}" for choice in ZOOM_CHOICES)
""" The texts of the size slider. """
WIDTHS: tuple[str, ...] = tuple(map(str, BUBBLE_WIDTH_CHOICES))
HEIGHTS: tuple[str, ...] = tuple(map(str, BUBBLE_HEIGHT_CHOICES))
""" The texts of the sliders of her bubble's width and height, in pixels. """
CLICKS: tuple[str, ...] = ("Conversations", "Agent usage", "Usage by conversation", "Close")
""" The texts of `CLICK_CHOICES` in the menu. """
RUN_KEY: str = r"Software\Microsoft\Windows\CurrentVersion\Run"
""" Registry key, under HKEY_CURRENT_USER, of the programs Windows starts at logon. """
LAUNCHER: Path = Path(sys.prefix) / "Scripts" / "clairechan.exe"
""" Entry point that `uv sync` installs in the project environment, which starts the app in the background. """


# Classes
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

	def __init__(
		self,
		volume: float,
		fps: str,
		zoom: float,
		bubble_size: tuple[int, int],
		push_to_talk: tuple[int, ...],
		close_key: tuple[int, ...],
		click: str,
	) -> None:
		super().__init__(QIcon(face(64)))
		self.setToolTip("Claire")
		self.menu = Menu([
			[
				Entry("Open the session", "\ue8a7", self.open_session.emit),
				Entry("Conversations", "\ue8bd", lambda: self.action_requested.emit("conversations")),
				Entry("Session context", "\ue9d2", lambda: self.action_requested.emit("context")),
				Entry("Plan usage", "\uec4a", lambda: self.action_requested.emit("plan_usage")),
			],
			[
				Slider("Volume", "\ue767", volume, self.volume_changed.emit),
				Slider("Frame rate", "\ue916", FPS_CHOICES.index(fps) / (len(FPS_CHOICES) - 1), self.pick_fps, FPS_CHOICES),
				Slider("Size", "\ue799", notch(zoom, ZOOM_CHOICES), self.pick_zoom, SIZES),
				Slider("Bubble width", "\ue9a6", notch(bubble_size[0], BUBBLE_WIDTH_CHOICES), self.pick_width, WIDTHS),
				Slider("Bubble height", "\ue9a7", notch(bubble_size[1], BUBBLE_HEIGHT_CHOICES), self.pick_height, HEIGHTS),
				KeyPicker("Push to talk", "\ue720", push_to_talk, self.push_to_talk_changed.emit),
				KeyPicker("Close key", "\ue711", close_key, self.close_key_changed.emit),
				Choice("On click", "\ue962", CLICKS, CLICK_CHOICES.index(click), self.pick_click),
				Entry("Next screen", "\ue7f4", self.next_screen.emit),
			],
			[
				Entry("Open the config", "\ue713", lambda: os.startfile(USER_CONFIG)),
				Entry("View the log", "\ue8a5", lambda: os.startfile(LOG_FILE)),
				Entry("Open the folder", "\ue838", lambda: os.startfile(APP_DATA)),
				Switch("Start with Windows", "\ue770", starts_with_windows(), start_with_windows),
			],
			[Entry("Quit", "\ue7e8", self.quit_requested.emit)],
		])
		self.activated.connect(self.on_activated)

	def pick_fps(self, value: float) -> None:
		self.fps_changed.emit(FPS_CHOICES[round(value * (len(FPS_CHOICES) - 1))])

	def pick_zoom(self, value: float) -> None:
		self.zoom_changed.emit(picked(value, ZOOM_CHOICES))

	def pick_width(self, value: float) -> None:
		self.bubble_width_changed.emit(picked(value, BUBBLE_WIDTH_CHOICES))

	def pick_height(self, value: float) -> None:
		self.bubble_height_changed.emit(picked(value, BUBBLE_HEIGHT_CHOICES))

	def pick_click(self, index: int) -> None:
		self.click_changed.emit(CLICK_CHOICES[index])

	def on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
		""" Opens the menu by the icon on a left or a right click, or by the cursor where the system tells no place for the icon. """
		if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.Context):
			icon = self.geometry()
			self.menu.toggle_by(icon if icon.isValid() else QRect(QCursor.pos(), QSize(1, 1)))


# Functions
def notch[T: float](value: T, choices: tuple[T, ...]) -> float:
	""" Where a slider across `choices` stands for the one closest to `value`, which the config may hold between two of them.

	>>> notch(1.1, ZOOM_CHOICES), notch(350, BUBBLE_WIDTH_CHOICES), notch(5000, BUBBLE_HEIGHT_CHOICES)
	(0.4, 0.0, 1.0)
	"""
	return min(range(len(choices)), key=lambda index: abs(choices[index] - value)) / (len(choices) - 1)


def picked[T: float](value: float, choices: tuple[T, ...]) -> T:
	""" The one of `choices` a slider across them was moved to.

	>>> picked(0.4, ZOOM_CHOICES), picked(0.79, BUBBLE_WIDTH_CHOICES)
	(1.0, 800)
	"""
	return choices[round(value * (len(choices) - 1))]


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

