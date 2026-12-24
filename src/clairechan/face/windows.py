""" Her avatar, pill and tray icon, wired to what they act on. """
# Imports
import ctypes
from ctypes import windll
from dataclasses import replace

import stouputils as stp
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QWidget

from clairechan.config import Config, save_setting
from clairechan.face import actions, avatar as avatar_module, sounds, tray as tray_module
from clairechan.face.actions.desktop.presence import full_screen
from clairechan.face.assistant import Assistant
from clairechan.face.avatar.pill import Pill
from clairechan.face.bubble.choices import Keeping, Option, Permit, Picked
from clairechan.face.dreaming import Dreams
from clairechan.i18n import tr
from clairechan.link import PEER, to_core
from clairechan.modules import skins
from clairechan.parts import part
from clairechan.voice.push_to_talk import CLOSE_KEY_SLOT, POLL_S, held

# Constants
GWL_EXSTYLE: int = -20
WS_EX_TRANSPARENT: int = 0x20
""" Extended style that lets the clicks on a window go to the one under it. """
FULL_SCREEN_CHECK_MS: int = 500
CLOSE_KEY_POLL_MS: int = round(POLL_S * 1000)


# Classes
@stp.inheritable
class Windows:
	def __init__(self, config: Config) -> None:
		skins.use(config.skin)
		sounds.use(config.sounds)
		avatar = part("avatar", avatar_module.Avatar)
		self.avatar = avatar(config.avatar_zoom, config.text_zoom, config.bubble_width, config.bubble_height)
		self.pill = part("pill", Pill)(config.avatar_zoom)
		self.avatar.bubble.name = config.name
		self.tray = part("tray", tray_module.Tray)(config)
		self.tray.show()
		self.full_screen_check = QTimer(self.avatar)
		self.full_screen_check.setInterval(FULL_SCREEN_CHECK_MS)
		self.full_screen_check.timeout.connect(self.pass_clicks_through_in_full_screen)
		self.full_screen_check.start()
		self.close_key_down = False
		self.close_key_check = QTimer(self.avatar)
		self.close_key_check.setInterval(CLOSE_KEY_POLL_MS)
		self.close_key_check.timeout.connect(self.close_on_key)

	def wire(self, assistant: Assistant) -> None:
		""" Connects the windows to her reactions and, through the link, to the session, her ears and her voice. """
		self.assistant = assistant
		self.dreams = Dreams(assistant)
		self.avatar.chosen.connect(self.on_choice)
		self.tray.quit_requested.connect(self.quit)
		self.tray.action_requested.connect(self.announce)
		self.tray.open_session.connect(self.open_session)
		self.tray.volume_changed.connect(self.set_volume)
		self.tray.fps_changed.connect(self.set_fps)
		self.tray.zoom_changed.connect(self.set_zoom)
		self.tray.bubble_width_changed.connect(self.set_bubble_width)
		self.tray.bubble_height_changed.connect(self.set_bubble_height)
		self.tray.push_to_talk_changed.connect(self.set_push_to_talk)
		self.tray.close_key_changed.connect(self.set_close_key)
		self.tray.click_changed.connect(self.set_click)
		self.tray.setting_changed.connect(self.save_now)
		self.close_key_check.start()
		self.tray.next_screen.connect(self.next_screen)
		self.tray.menu.closed.connect(self.save_settings)
		self.avatar.set_fps(assistant.config.fps)
		self.pill.set_fps(assistant.config.fps)
		self.avatar.clicked.connect(self.on_click)
		self.pill.clicked.connect(self.on_click)
		self.pill.menu_requested.connect(self.toggle_menu)
		self.avatar.read.connect(assistant.on_read)
		self.avatar.heard_marked.connect(assistant.on_heard_mark)
		self.avatar.reskinned.connect(self.follow_skin)
		self.avatar.closed.connect(lambda: PEER.send(to_core.Cancel()))
		for dismissed in (self.avatar.closed, self.avatar.hidden):
			dismissed.connect(assistant.leave)
			dismissed.connect(lambda: PEER.send(to_core.Hush()))

	def toggle_menu(self) -> None:
		self.tray.menu.toggle_by(self.pill.geometry())

	@stp.overridable
	def on_click(self) -> None:
		""" Asks an open permission request again, or shows her night when she dreams behind her pill,
		else does what the config's `click` asks of a click on her or on her pill. """
		if self.assistant.permissions.reask():
			return
		if self.assistant.presence.dreaming and self.pill.isVisible() and not self.dreams.busy:
			self.dreams.fall_asleep()
			return
		match self.assistant.config.click:
			case "agent_usage":
				self.announce("agent_usage")
			case "conversation_usage":
				self.announce("agent_usage", by="conversation")
			case "close":
				self.avatar.closed.emit()
			case _:
				self.open_session()

	def on_choice(self, picked: Picked) -> None:
		""" A button of her bubble was clicked: she stops saying what it asked, and does what it picks. """
		self.assistant.hush.emit()
		match picked:
			case Permit(request=request, allowed=allowed):
				self.assistant.permissions.on_click(request, allowed=allowed)
			case Option(request=request, place=place):
				self.assistant.permissions.on_option(request, place)
			case Keeping():
				self.dreams.decide(picked)

	def follow_skin(self) -> None:
		""" Has her pill and her tray icon show the face of the skin she now wears. """
		self.pill.set_zoom(self.pill.zoom)
		self.pill.update()
		self.tray.setIcon(QIcon(avatar_module.face(64)))

	def open_session(self) -> None:
		""" Opens the Remote Control session her voice talks to, or lists the conversations of the headless mode, which has none. """
		if self.assistant.turn.terminal:
			PEER.send(to_core.OpenSession())
		else:
			self.announce("conversations")

	def announce(self, action: str, **arguments: str) -> None:
		self.assistant.announce(actions.find(action), arguments)

	def quit(self) -> None:
		self.tray.hide()
		PEER.send(to_core.Quit())

	def set_volume(self, volume: float) -> None:
		""" Applies a volume picked in the tray to her voice, and to the config she holds so that saving it announces nothing. """
		PEER.send(to_core.Volume(value=volume))
		self.assistant.config = replace(self.assistant.config, volume=volume)

	def set_fps(self, fps: str) -> None:
		self.assistant.config = replace(self.assistant.config, fps=fps)
		self.avatar.set_fps(fps)
		self.pill.set_fps(fps)

	def set_zoom(self, zoom: float) -> None:
		self.assistant.config = replace(self.assistant.config, avatar_zoom=zoom)
		self.avatar.set_zoom(zoom, self.assistant.config.text_zoom)
		self.pill.set_zoom(zoom)

	def set_bubble_width(self, width: int) -> None:
		self.assistant.config = replace(self.assistant.config, bubble_width=width)
		self.avatar.set_bubble_size(width, self.assistant.config.bubble_height)

	def set_bubble_height(self, height: int) -> None:
		self.assistant.config = replace(self.assistant.config, bubble_height=height)
		self.avatar.set_bubble_size(self.assistant.config.bubble_width, height)

	def set_push_to_talk(self, keys: tuple[int, ...]) -> None:
		self.assistant.config = replace(self.assistant.config, push_to_talk=keys)

	def set_close_key(self, keys: tuple[int, ...]) -> None:
		self.assistant.config = replace(self.assistant.config, close_key=keys)

	def set_click(self, click: str) -> None:
		self.assistant.config = replace(self.assistant.config, click=click)

	def save_now(self, key: str, value: str) -> None:
		""" Saves a setting picked in the menu, which the config's reload applies to her face, her ears and her voice,
		without her telling the change she was just shown. """
		self.assistant.quiet.add(key)
		save_setting(key, value)

	def close_on_key(self) -> None:
		""" Does what the cross of her bubble does once per press of the close key, read from any window,
		but not while her menu records a shortcut, which may be the close key itself. """
		down = held(self.assistant.config.close_key, CLOSE_KEY_SLOT)
		if down and not self.close_key_down and not self.tray.menu.chain()[-1].recording:
			self.avatar.closed.emit()
		self.close_key_down = down

	def next_screen(self) -> None:
		""" Has her stand on the next screen, and shows her there for a moment. """
		screen = self.avatar.screen_number() % len(QGuiApplication.screens()) + 1
		self.avatar.move_to_screen(screen)
		self.assistant.on_announce(tr(f"I'm on screen {screen}.", f"Je suis sur l'écran {screen}."))

	def save_settings(self) -> None:
		""" Saves what the tray changed, which her ears read again from the file: the push to talk keys apply as the menu closes. """
		save_setting("volume", f"{self.assistant.config.volume:.2f}")
		save_setting("fps", f'"{self.assistant.config.fps}"')
		save_setting("avatar_zoom", f"{self.assistant.config.avatar_zoom}")
		save_setting("bubble_width", f"{self.assistant.config.bubble_width}")
		save_setting("bubble_height", f"{self.assistant.config.bubble_height}")
		save_setting("push_to_talk", f"[{', '.join(map(str, self.assistant.config.push_to_talk))}]")
		save_setting("close_key", f"[{', '.join(map(str, self.assistant.config.close_key))}]")
		save_setting("click", f'"{self.assistant.config.click}"')

	def pass_clicks_through_in_full_screen(self) -> None:
		""" Lets the clicks reach a full screen game under her, which her translucent windows would catch. """
		for window in (self.avatar, self.pill):
			set_clicks_through(window, through=full_screen())


# Functions
def set_clicks_through(window: QWidget, *, through: bool) -> None:
	hwnd = int(window.winId())
	style: int = windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
	wanted = style | WS_EX_TRANSPARENT if through else style & ~WS_EX_TRANSPARENT
	if wanted != style:
		windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ctypes.c_long(wanted))

