""" Renders the demo video of Claire from `screenplay.py`.

Nothing runs for real: no microphone, no Claude session, no network call.
The screenplay feeds the real listener what Whisper would hear and the real `Assistant` the hook events Claude Code would post,
and a clock steps the overlay frame by frame, so the same script always gives the same video.
The phone shows the hub's real page in a headless Chrome, its socket mocked by `phone.js`.
Her voice plays the clips of `voice/`, which only a line never said before needs AivisSpeech running to synthesize.

Run with `uv run scripts/demo_video/main.py`, which needs ffmpeg on the PATH and Chrome, and writes `dist/demo.mp4`,
and `dist/demo_small.mp4` under the 10 MB GitHub takes for the README.
`--stills 12 30.5` saves the frames at those seconds as PNG images instead, to check a change in a few seconds.
Rendered off screen (`QT_QPA_PLATFORM=offscreen`), the text shows as squares unless `QT_QPA_FONTDIR=C:/Windows/Fonts` is set.
"""
# Imports
import argparse
import math
import random
import subprocess
import tempfile
from contextlib import ExitStack
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import msgspec
import numpy as np
from camera import Camera, Clock, ClockTimer, Shot
from cards import LEAVE_S, caption, ease, headline, level, title_card
from mouse import Hand
from phone import Handset, shots
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QRegion, QTransform
from PySide6.QtWidgets import QApplication, QWidget
from scenery import CHAT_FRAME, HEIGHT, TASKBAR, WIDTH, chat_text, desktop, wallpaper
from screenplay import (
	WHISPER_S,
	Background,
	Cue,
	Dictate,
	Engines,
	Follow,
	Frame,
	Hook,
	Leave,
	Local,
	Outro,
	Phone,
	Read,
	Scroll,
	Speak,
	Tap,
	Title,
	Words,
	reading_s,
	screenplay,
	speaking_s,
)
from soundtrack import Song, beat_after, mix, write_wav
from spoken import Clip, clips
from words import ENGLISH

import clairechan.config
import clairechan.face.presence
import clairechan.face.turn
import clairechan.voice.listener
from clairechan import i18n
from clairechan.claude_code import hooks
from clairechan.config import DEFAULTS, Config
from clairechan.face import actions, avatar as avatar_module, notices, sounds, tray as tray_module
from clairechan.face.actions import PHRASES
from clairechan.face.assistant import Assistant
from clairechan.face.avatar import Avatar
from clairechan.face.avatar.pill import PILL_SIZE, Pill
from clairechan.face.presence import reading_ms
from clairechan.face.sounds import RATE as CHIME_RATE
from clairechan.link import to_face
from clairechan.paths import ROOT
from clairechan.voice.listener import Listener

# Constants
FPS: int = 60
SMALL_BYTES: int = 9_500_000
""" Size budget of `demo_small.mp4`, which GitHub takes up to 10 MB. """
ZOOM: float = 2.2
""" How many times larger than on a screen the overlay is drawn, at least as much as the camera zooms in on her. """
PILL_ZOOM: float = 2.6
HER_SHOT: float = 1.75
LINGER_S: float = 1.0
""" How long the camera stays on her once she leaves, in case she comes right back. """
SLIDE_S: float = 0.26
SLIDE_PX: float = 40.0
""" Her slide in and out of the screen, as `Avatar.pop_in` animates it. """
BLINK_S: float = 0.13
INTRO_S: float = 3.6
CAPTION_S: float = 0.8
""" How long the user's words stay up once said. """
VOICE_DELAY_S: float = 0.5
""" How long after her reply her voice starts, the time the translator and the engine take to say its first sentence. """
VOICE_LEVEL: float = 0.3
""" Her voice's loudness in the mix, its clips peaking at full scale and `write_wav` doubling the mix. """
EDIT_S: float = 0.35
""" How long the editor takes to show her change. """


# Classes
class Studio:
	""" One video in the making: the app's objects on a desktop, the camera, the phone, and the sounds they make. """

	def __init__(self, words: Words, stack: ExitStack) -> None:
		""" Sets up the face as `face/__main__.py` does, with every I/O it would do replaced for the time of `stack`. """
		self.words = words
		timeline = screenplay(words)
		self.cues = list(timeline.cues)
		self.end = timeline.now
		""" When the video ends, which each `Read` and `Title` pushes back. """
		self.sounds: list[tuple[float, np.ndarray[tuple[int], np.dtype[np.float32]]]] = []
		self.sent: list[str] = []
		self.requests = 0
		self.said: tuple[Speak | Dictate, float] | None = None
		self.titles: list[tuple[Title, float]] = []
		self.outro_at: float | None = None
		self.edited_at: float | None = None
		self.dictated: tuple[Dictate, float] | None = None
		self.slide = (0.0, 0.0, 0.0)
		""" Her opacity at the start of her last slide, the one it goes to, and when it started. """
		self.ducks: list[tuple[float, float]] = []
		""" When her voice starts and stops saying each line, which the music ducks under. """
		self.voice_end = 0.0
		self.frame: Frame | None = None
		Clock.seconds = 0.0
		ClockTimer.deadlines.clear()
		random.seed(7)
		blink = random.Random(7)
		self.blinks = [2.0 + sum(blink.uniform(2.5, 6.0) for _ in range(i)) for i in range(60)]

		stack.enter_context(patch.object(clairechan.config, "USER_CONFIG", DEFAULTS))
		stack.enter_context(patch.object(clairechan.face.presence, "QTimer", ClockTimer))
		stack.enter_context(patch.object(clairechan.face.turn, "QTimer", ClockTimer))
		stack.enter_context(patch.object(clairechan.face.turn, "log_usage", skip_usage_log))
		stack.enter_context(patch.object(avatar_module, "chime", self.chime))
		stack.enter_context(patch.object(clairechan.voice.listener, "time", SimpleNamespace(monotonic=lambda: Clock.seconds)))
		stack.enter_context(patch.object(Avatar, "now", video_time))
		stack.enter_context(patch.object(i18n, "heard", "en"))
		stack.enter_context(patch.object(tray_module, "starts_with_windows", lambda: True))

		config = Config.load()
		self.volume = config.volume
		self.avatar = Avatar(ZOOM, ZOOM)
		self.pill = Pill(PILL_ZOOM)
		for widget in (self.avatar, self.pill):
			widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
		self.avatar.blink.stop()
		self.assistant = Assistant(self.avatar, self.pill, config)
		self.assistant.turn.send.connect(self.keep_command)
		self.assistant.speak.connect(self.say)
		self.tray = tray_module.Tray(config)
		self.tray.menu.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
		self.hand = Hand(self.tray.menu)
		self.listener = Listener(config)
		self.listener.phrases = PHRASES
		# Not `woke`: each request is said in one breath with the wake phrase, so its own bubble would replace her "Yes?" at once
		self.listener.heard.connect(self.on_heard)
		self.listener.answered.connect(self.assistant.permissions.on_verdict)
		self.assistant.permissions.asked.connect(lambda: setattr(self.listener, "asking", True))
		self.assistant.permissions.settled.connect(lambda: setattr(self.listener, "asking", False))

		self.size = QPointF(self.avatar.width(), self.avatar.height()) / ZOOM
		self.spot = QPointF(WIDTH, HEIGHT - TASKBAR) - self.size
		self.camera = Camera()
		self.wallpaper = wallpaper(scale=2.2)
		self.desktop = desktop()
		self.phone = Handset(shots())

	def keep_command(self, command: str, _origin: str) -> None:
		self.sent.append(command)

	def render(self, output: Path) -> None:
		""" Writes the video with its soundtrack, encoded for any player at 1080p and `FPS` frames per second. """
		frames = 0
		with tempfile.TemporaryDirectory(dir=output.parent) as folder:
			video, audio = Path(folder) / "video.mkv", Path(folder) / "audio.wav"
			encoder = subprocess.Popen([
				"ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS),
				"-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-tune", "animation",
				"-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
				"-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", str(video),
			], stdin=subprocess.PIPE)
			assert encoder.stdin
			while frames / FPS < self.end:
				self.step(frames / FPS)
				# Named, since the bits `constBits` points to are freed with an image nothing holds
				frame = self.draw()
				encoder.stdin.write(frame.constBits())
				frames += 1
			encoder.stdin.close()
			encoder.wait()
			song = Song(tuple(at for _, at in self.titles), self.outro_at or self.end, frames / FPS)
			write_wav(audio, mix(song, self.sounds, self.ducks))
			subprocess.run([
				"ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(audio),
				"-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
				"-movflags", "+faststart", "-shortest", str(output),
			], check=True)
		# Same 1080p and frame rate, with the video bitrate capped so that the whole file fits the 9.5 MB under GitHub's 10
		small = output.with_stem(f"{output.stem}_small")
		video_kbps = int(SMALL_BYTES * 8 / 1000 / (frames / FPS)) - 96
		subprocess.run([
			"ffmpeg", "-y", "-loglevel", "error", "-i", str(output),
			"-c:v", "libx264", "-preset", "slow", "-crf", "23", "-maxrate", f"{video_kbps}k", "-bufsize", f"{2 * video_kbps}k",
			"-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(small),
		], check=True)
		print(f"{output}: {frames / FPS:.1f} s at {FPS} fps, {WIDTH}x{HEIGHT}, and {small}: {small.stat().st_size / 1e6:.1f} MB")

	def stills(self, moments: list[float], folder: Path) -> None:
		""" Saves the frames at those seconds, stepping through the others without drawing them. """
		for index in range(round(max(moments) * FPS) + 1):
			self.step(index / FPS)
			if any(round(moment * FPS) == index for moment in moments):
				path = folder / f"demo_{index / FPS:06.2f}.png"
				self.draw().save(str(path))
				print(path)

	def step(self, now: float) -> None:
		""" Moves everything to `now`: the cues due, the timers, her blinks and slides, the mouse and the camera. """
		Clock.seconds = now
		ClockTimer.ring()
		while self.cues and self.cues[0][0] <= now:
			self.play(self.cues.pop(0)[1])
		self.blink()
		self.avatar.tick()
		self.follow_slide()
		self.hand.follow(now)
		self.pill.angle = round(-8 * now / 0.03) % 360
		self.camera.follow(self.shot(), 1 / FPS)

	def play(self, cue: Cue) -> None:
		now = Clock.seconds
		match cue:
			case Speak():
				self.said = (cue, now)
				self.later(speaking_s(cue.text) + WHISPER_S, lambda: self.listener.hear(cue.text, cue.language, ended=True))
			case Dictate():
				self.said = self.dictated = (cue, now)
			case Hook():
				self.post(cue.event)
			case Background():
				notices.tell_background(self.assistant, cue.title, cue.reply, failed=False)
			case Local():
				self.assistant.appear("present", bubble=cue.answer)
				self.assistant.presence.stay(reading_ms(str(cue.answer)))
			case Leave():
				self.assistant.leave()
			case Read():
				self.wait(max(reading_s(self.avatar.bubble.text), self.voice_end - now) + cue.longer_s)
			case Engines():
				self.hand.list_engines(now)
			case Frame():
				self.frame = cue
			case Follow():
				self.frame = None
			case Phone():
				self.phone.show(cue.scene, now)
			case Tap():
				self.phone.taps.append((now, QPointF(*cue.at)))
			case Scroll():
				self.phone.scroll = (cue.by, now, cue.seconds)
			case Title():
				self.wait(beat_after(now) - now)
				self.titles.append((cue, beat_after(now)))
			case Outro():
				self.outro_at = now

	def wait(self, seconds: float) -> None:
		""" Holds the cues still to come back by `seconds`, and the end of the video with them. """
		self.cues = [(at + seconds, later) for at, later in self.cues]
		self.end += seconds

	def post(self, event: hooks.Event) -> None:
		""" Hands the event to her as the hook server does, a prompt being the command she last typed unless the event names one. """
		match event:
			case hooks.UserPromptSubmit(prompt=""):
				self.assistant.turn.on_hook(msgspec.structs.replace(event, prompt=self.sent[-1]))
			case hooks.PermissionRequest(tool_name=tool, tool_input=tool_input):
				self.requests += 1
				self.assistant.permissions.on_request(to_face.Permission(request=self.requests, tool=tool, input=tool_input, title=""))
			case hooks.PreToolUse(tool_name="Edit"):
				self.edited_at = Clock.seconds
				self.assistant.turn.on_hook(event)
			case _:
				self.assistant.turn.on_hook(event)

	def on_heard(self, text: str) -> None:
		""" Sends what she heard on as her ears do, except a request an action answers, whose answer a `Local` cue shows instead of
		the action running for real. """
		if not actions.route(text):
			self.assistant.on_command(text)

	def later(self, seconds: float, callback: object) -> None:
		timer = ClockTimer()
		timer.timeout.connect(callback)
		timer.start(round(seconds * 1000))

	def say(self, text: str, style: int) -> None:
		""" Has her voice say a line of the words' `spoken` as `Voice` does, each sentence moving her mouth as it starts. """
		if (japanese := self.words.spoken.get(text)) is None:
			print(f"Said without a voice: {text}")
			return
		start = at = Clock.seconds + VOICE_DELAY_S
		for clip in clips(japanese, style):
			self.later(at - Clock.seconds, partial(self.speak, clip))
			self.sounds.append((at, clip.sound * np.float32(VOICE_LEVEL * self.volume)))
			at += len(clip.sound) / CHIME_RATE
		self.ducks.append((start, at))
		self.voice_end = at

	def speak(self, clip: Clip) -> None:
		self.avatar.speak(clip.vowels)
		self.assistant.on_speaking(clip.vowels)

	def pill_rect(self) -> QRectF:
		corner = self.spot + self.size
		return QRectF(corner.x() - PILL_SIZE, corner.y() - PILL_SIZE, PILL_SIZE, PILL_SIZE)

	def blink(self) -> None:
		""" Closes her eyes on the precomputed blinks, which a random timer would make different in every video. """
		closed = f"{self.avatar.expression}_blink"
		if self.avatar.frame not in (self.avatar.expression, closed) or closed not in self.avatar.sprites:
			return
		blinking = any(0 <= Clock.seconds - at < BLINK_S for at in self.blinks)
		self.avatar.frame = closed if blinking else self.avatar.expression

	def follow_slide(self) -> None:
		""" Starts her slide when the app pops her in, as `Avatar.pop_in` does, and goes back to hidden once she has vanished. """
		target = 1.0 if self.avatar.isVisible() else 0.0
		if target != self.slide[1]:
			self.slide = (self.opacity(), target, Clock.seconds)

	def opacity(self) -> float:
		start, end, at = self.slide
		return start + (end - start) * ease((Clock.seconds - at) / SLIDE_S)

	def shot(self) -> Shot:
		""" Wide on the desktop, close on her or her pill while either is up, or the view a `Frame` holds.

		The view stays inside the desktop, so that a shot on a corner of it frames that corner.
		"""
		now = Clock.seconds
		if now < INTRO_S - 0.5 or self.outro_at is not None:
			return Shot(QPointF(WIDTH / 2, HEIGHT / 2), 1.0)
		if self.frame:
			return Shot(QPointF(*self.frame.center), self.frame.zoom, self.frame.spring)
		if self.pill.isVisible():
			return Shot(self.pill_rect().center(), HER_SHOT)
		if self.slide[1] == 1.0 or now - self.slide[2] < LINGER_S:
			# The view's bottom-right corner on hers, which leaves room for her bubble on her left
			return Shot(self.spot + self.size - QPointF(WIDTH, HEIGHT) / HER_SHOT / 2, HER_SHOT)
		return Shot(QPointF(WIDTH / 2, HEIGHT / 2), 1.0)

	def draw(self) -> QImage:
		frame = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB32)
		painter = QPainter(frame)
		hints = QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing
		painter.setRenderHints(hints)
		camera = self.camera.transform()
		self.draw_desktop(painter, camera)
		# The closer the shot, the darker the desktop away from her, so that she stands out of it
		depth = min(1.0, max(0.0, (self.camera.zoom() - 1) / (HER_SHOT - 1)))
		shade = QLinearGradient(0, 0, 0.65 * WIDTH, 0)
		shade.setColorAt(0, QColor(8, 6, 14, round(120 * depth)))
		shade.setColorAt(1, QColor(8, 6, 14, 0))
		painter.fillRect(QRectF(0, 0, WIDTH, HEIGHT), shade)

		if self.pill.isVisible():
			corner = self.pill_rect().topLeft()
			painter.setTransform(QTransform().translate(corner.x(), corner.y()).scale(1 / PILL_ZOOM, 1 / PILL_ZOOM) * camera)
			self.pill.render(painter, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
		painter.resetTransform()
		if self.avatar.isVisible():
			self.draw_her(painter, camera, hints)
		self.hand.draw(painter, camera, Clock.seconds)
		self.phone.draw(painter, Clock.seconds)
		self.draw_titles(painter)
		painter.end()
		return frame

	def draw_desktop(self, painter: QPainter, camera: QTransform) -> None:
		""" The wallpaper, the editor as it is before her change and after, the chat once dictated into, and the taskbar. """
		now = Clock.seconds
		painter.setTransform(camera)
		painter.drawImage(QRectF(0, 0, WIDTH, HEIGHT), self.wallpaper)
		edited = ease((now - self.edited_at) / EDIT_S) if self.edited_at is not None else 0.0
		painter.drawPicture(0, 0, self.desktop.broken)
		painter.setOpacity(edited)
		painter.drawPicture(0, 0, self.desktop.fixed)
		if self.dictated is not None:
			opened = ease((now - self.dictated[1] + 0.5) / 0.35)
			painter.setOpacity(opened)
			painter.save()
			painter.translate(CHAT_FRAME.center())
			painter.scale(0.94 + 0.06 * opened, 0.94 + 0.06 * opened)
			painter.translate(-CHAT_FRAME.center())
			painter.drawPicture(0, 0, self.desktop.chat)
			typed = self.typed(now)
			chat_text(painter, typed, caret=math.fmod(now, 1.0) < 0.6 or typed != self.typed(now - 0.3))
			painter.restore()
		painter.setOpacity(1)
		painter.drawPicture(0, 0, self.desktop.taskbar)
		painter.resetTransform()

	def typed(self, now: float) -> str:
		""" What the dictation typed by `now`, a word or two behind what is said, as two of Whisper's hearings must agree on it. """
		if self.dictated is None:
			return ""
		dictation, at = self.dictated
		words = dictation.text.split(" ")
		said = (now - at - 0.6) / speaking_s(dictation.text)
		return " ".join(words[:max(0, min(len(words), math.floor(len(words) * said)))])

	def draw_her(self, painter: QPainter, camera: QTransform, hints: QPainter.RenderHint) -> None:
		""" The overlay on a layer of its own, which then fades as a whole as the window does on the screen. """
		layer = QImage(WIDTH, HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
		layer.fill(0)
		opacity = self.opacity()
		overlay = QPainter(layer)
		overlay.setRenderHints(hints)
		place = QTransform().translate(self.spot.x(), self.spot.y() + SLIDE_PX * (1 - opacity)).scale(1 / ZOOM, 1 / ZOOM)
		overlay.setTransform(place * camera)
		self.avatar.render(overlay, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
		overlay.end()
		painter.setOpacity(opacity)
		painter.drawImage(0, 0, layer)
		painter.setOpacity(1)

	def draw_titles(self, painter: QPainter) -> None:
		""" Everything drawn over the desktop rather than on it: the headlines, the user's words and the title cards. """
		now = Clock.seconds
		landed = [(title, at) for title, at in self.titles if at <= now]
		ends = [at for _, at in landed[1:]] + [self.outro_at if self.outro_at is not None else math.inf]
		for (title, at), until in zip(landed, ends[:len(landed)], strict=True):
			if now < until + LEAVE_S:
				age = now - at if now < until else now - until - LEAVE_S
				headline(painter, (title.number, len(self.words.chapters)), title.chapter.title, title.chapter.subtitle, age)
		if self.said:
			self.draw_caption(painter, *self.said)

		if now < INTRO_S:
			painter.setOpacity(min(1.0, (INTRO_S - now) / 0.35))
			title_card(painter, "hello", (self.words.tagline, self.words.promise), (), appeared=now / 0.9)
		if self.outro_at is not None:
			painter.setOpacity(min(1.0, (now - self.outro_at) / 0.35))
			footer = ("git clone https://github.com/Stoupy51/ClaireChan", "uv run clairechan-setup")
			title_card(painter, "happy", (self.words.outro,), footer, appeared=(now - self.outro_at) / 0.9)
		black = max(1 - now / 0.4, 1 - (self.end - now) / 0.5, 0.0)
		painter.setOpacity(1)
		painter.fillRect(QRectF(0, 0, WIDTH, HEIGHT), QColor(0, 0, 0, round(255 * black)))

	def draw_caption(self, painter: QPainter, said: Speak | Dictate, at: float) -> None:
		""" What the user says, rising in as they start and fading out a while after they stop. """
		age, speech = Clock.seconds - at, speaking_s(said.text)
		if age >= speech + CAPTION_S:
			return
		painter.save()
		painter.setOpacity(min(1.0, age / 0.15, (speech + CAPTION_S - age) / 0.3))
		painter.translate(0, 14 * (1 - ease(age / 0.3)))
		badges = (said.language.upper(), self.words.held) if isinstance(said, Dictate) else (said.language.upper(),)
		caption(painter, self.words.you, badges, said.text, age / speech, level(Clock.seconds) if age < speech else 0.0)
		painter.restore()

	def chime(self, cue: str) -> None:
		self.sounds.append((Clock.seconds, sounds.load(sounds.DEFAULT).sounds[cue].samples.ravel()))


# Functions
def skip_usage_log(_session_transcript: str, _agent_id: str) -> None:
	pass


def video_time(_avatar: Avatar) -> float:
	return Clock.seconds


def main() -> None:
	parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
	parser.add_argument("--stills", nargs="+", type=float, help="seconds of the frames to save as images, instead of the video")
	args = parser.parse_args()
	folder = ROOT / "dist"
	folder.mkdir(exist_ok=True)

	app = QApplication([])
	app.setQuitOnLastWindowClosed(False)
	with ExitStack() as stack:
		studio = Studio(ENGLISH, stack)
		if args.stills:
			studio.stills(args.stills, folder)
		else:
			studio.render(folder / "demo.mp4")


if __name__ == "__main__":
	main()

