""" What happens in the demo video and when. """
# Imports
from dataclasses import dataclass, field
from unittest.mock import patch

import msgspec

from clairechan.claude_code import hooks
from clairechan.claude_code.panels import Limit, PlanUsage
from clairechan.face.actions.report import Answer
from clairechan.face.actions.session import claude
from clairechan.face.bubble import TYPING_S, TYPING_SPEED

# Constants
WHISPER_S: float = 0.2
""" How long after the end of a sentence Whisper hands it over. """
USAGE: PlanUsage = PlanUsage(Limit(42, "6:30pm (Europe/Paris)"), Limit(68, "Dec 14, 12am (Europe/Paris)"))
""" What `/usage` tells in the video. """


# Classes
@dataclass(frozen=True)
class Chapter:
	title: str
	""" What the viewer gains, in a few words, on one or two lines split by a new line. """
	subtitle: str


@dataclass(frozen=True)
class Words:
	""" Everything the user says and the video writes. """
	language: str
	""" Whisper's code of the language, which her own lines follow. """
	tagline: str
	promise: str
	outro: str
	you: str
	""" The caption's name for the user. """
	held: str
	""" The caption's badge while the push to talk keys type what is said. """
	chapters: tuple[Chapter, ...]
	fix: str
	push: str
	yes: str
	fixed: str
	translate: str
	translating: str
	translated: str
	trip: str
	trip_done: str
	usage: str
	proposals: str
	proposed: str
	apply: str
	applied: str
	dictation: str
	dictation_language: str
	timer: str
	timer_set: str
	meeting: str
	meeting_started: str
	spoken: dict[str, str]
	""" Each line she says aloud, in the spoken Japanese her translator gives. """


@dataclass(frozen=True)
class Speak:
	""" The user says the text, which Whisper hears in `language` once it is said. """
	text: str
	language: str


@dataclass(frozen=True)
class Dictate:
	""" The user holds Ctrl and the push to talk keys, and what they say is typed into the chat window as they say it. """
	text: str
	language: str


@dataclass(frozen=True)
class Hook:
	""" The hidden session posts a hook event, as Claude Code does while it works. """
	event: hooks.Event


@dataclass(frozen=True)
class Background:
	""" A conversation her voice does not talk to ended its turn. """
	title: str
	reply: str


@dataclass(frozen=True)
class Local:
	""" What an action the app carries out itself answers, the request having matched its phrase. """
	answer: Answer


@dataclass(frozen=True)
class Leave:
	""" Her dismiss timer runs out, cut short where the video would otherwise wait for the whole reading time. """


@dataclass(frozen=True)
class Read:
	""" The video holds still while the viewer reads the bubble she shows, for `reading_s` of it, and while her voice speaks. """
	longer_s: float = 0.0


@dataclass(frozen=True)
class Engines:
	""" The mouse opens her tray menu, its Appearance then its Voice submenu, lists the voice engines, and clicks away. """


@dataclass(frozen=True)
class Frame:
	""" The camera eases to this view of the desktop and holds it, whatever moves in it, until `Follow`. """
	center: tuple[float, float]
	zoom: float
	spring: float = 3.2


@dataclass(frozen=True)
class Follow:
	""" The camera follows her again, wide while she is away. """


@dataclass(frozen=True)
class Phone:
	""" The phone shows a scene of `phone.SCENES`, sliding in when it was away, or leaves for an empty one. """
	scene: str


@dataclass(frozen=True)
class Tap:
	""" A finger taps the phone's screen, at a point in its CSS pixels. """
	at: tuple[float, float]


@dataclass(frozen=True)
class Scroll:
	""" The phone's page scrolls down by `by` CSS pixels in `seconds`. """
	by: float
	seconds: float


@dataclass(frozen=True)
class Title:
	""" The chapter's headline, numbered from 1, which waits for the next beat of the music. """
	number: int
	chapter: Chapter


@dataclass(frozen=True)
class Outro:
	pass


type Cue = Speak | Dictate | Hook | Background | Local | Leave | Read | Engines | Frame | Follow | Phone | Tap | Scroll | Title | Outro


# Grows as the screenplay adds its cues and moves `now` on
@dataclass
class Timeline:
	""" The cues in order, each one `now` seconds into the video.

	`say` moves `now` forward, and each `Read` or `Title` played pushes the cues after it back. """
	now: float = 0.0
	cues: list[tuple[float, Cue]] = field(default_factory=list[tuple[float, Cue]])

	def cue(self, cue: Cue, then: float = 0.0) -> None:
		self.cues.append((self.now, cue))
		self.now += then

	def say(self, text: str, language: str, then: float = 0.3) -> None:
		""" The user says the text, and the next cue comes once Whisper has handed it over and `then` more seconds. """
		self.cue(Speak(text, language), then=speaking_s(text) + WHISPER_S + then)

	def hook(self, name: str, then: float, **fields: object) -> None:
		payload = {"hook_event_name": name, "session_id": "demo", "transcript_path": "", **fields}
		self.cue(Hook(hooks.decode(msgspec.json.encode(payload))), then=then)

	def tool(self, name: str, then: float, **tool_input: object) -> None:
		self.hook("PreToolUse", then=then, tool_name=name, tool_input=tool_input)


# Functions
def speaking_s(text: str) -> float:
	""" How long the user takes to say the text, a little faster than most people speak.

	>>> round(speaking_s("Hey Claire."), 2)
	0.42
	"""
	return 0.2 + 0.02 * length(text)


def reading_s(text: str) -> float:
	""" How long a bubble stays up: the time it takes to type, then 24 characters a second, 2.6 s at most for the gist of a long one.

	Viewers keep up with subtitles to about 20 characters a second, and pause a video they want to read in full.

	>>> round(reading_s("Thanks!"), 2), reading_s(200 * "a")
	(0.58, 2.6)
	"""
	return min(2.6, min(TYPING_S, length(text) / TYPING_SPEED) + 0.2 + length(text) / 24)


def length(text: str) -> int:
	""" The text's length, a Japanese character taking as long as two Latin ones to say or to read. """
	return sum(2 if ord(char) > 0x3000 else 1 for char in text)


def screenplay(words: Words) -> Timeline:
	""" The cues of the whole video, which ends at its `now`: an intro, a chapter per gain, and the outro. """
	play = Timeline(now=3.6)
	for number, chapter in enumerate((real_work, hand_off, phone, spending, memory, everywhere, yours), start=1):
		play.cue(Title(number, words.chapters[number - 1]), then=0.5)
		chapter(play, words)
	play.cue(Leave(), then=0.3)
	play.cue(Outro(), then=3.4)
	return play


def real_work(play: Timeline, words: Words) -> None:
	""" A spoken request edits, tests and pushes, the push asked and allowed by voice, the editor in sight. """
	play.cue(Frame(center=(1010.0, 540.0), zoom=1.1))
	ask(play, words.fix, words.language)
	play.tool("Read", then=0.75, file_path="D:/dev/app/src/export.py")
	play.tool("Edit", then=0.75, file_path="D:/dev/app/src/export.py", old_string="", new_string="")
	play.tool("Bash", then=0.9, command="uv run pytest", description="Run the 128 tests")
	play.hook("PermissionRequest", then=0.0, tool_name="Bash", tool_input={"command": "git push", "description": words.push})
	play.cue(Read())
	play.say(words.yes, words.language, then=0.5)
	play.hook("Stop", then=0.0, last_assistant_message=words.fixed)
	play.cue(Read())


def hand_off(play: Timeline, words: Words) -> None:
	""" A long task goes to an agent while she waits as the pill, and another conversation ends its turn meanwhile. """
	play.cue(Leave())
	play.cue(Follow())
	ask(play, words.translate, words.language)
	play.tool("Agent", then=0.5, description=words.translating, prompt="", subagent_type="worker")
	play.hook("SubagentStart", then=2.2, agent_id="docs", agent_type="worker")
	play.cue(Leave(), then=0.9)
	play.cue(Background(words.trip, words.trip_done))
	play.cue(Read())
	play.cue(Leave(), then=0.8)
	play.hook("SubagentStop", then=0.1, agent_id="docs", agent_type="worker", last_assistant_message=words.translated)
	play.hook("UserPromptSubmit", then=0.3, prompt="<task-notification>")
	play.hook("Stop", then=0.0, last_assistant_message=words.translated)
	play.cue(Read())


def phone(play: Timeline, _words: Words) -> None:
	""" The phone lists the conversations at work, opens one that waits for a permission, and allows it. """
	play.cue(Frame(center=(960.0, 540.0), zoom=1.0))
	play.cue(Phone("list"), then=1.9)
	play.cue(Tap((110.0, 216.0)), then=0.25)
	play.cue(Phone("thread"), then=2.2)
	play.cue(Tap((112.0, 435.0)), then=0.25)
	play.cue(Phone("allowed"), then=2.4)


def spending(play: Timeline, words: Words) -> None:
	""" The phone's consumption page scrolls by, then her bubble shows the plan's limits. """
	play.cue(Phone("usage"), then=0.9)
	play.cue(Scroll(by=760.0, seconds=1.8), then=2.4)
	play.cue(Phone(""), then=0.2)
	play.cue(Follow(), then=0.3)
	play.say(words.usage, words.language, then=0.0)
	with patch.object(claude.panels, "plan_usage", lambda: USAGE):
		play.cue(Local(claude.plan_usage()))
	play.cue(Read(longer_s=0.4))


def memory(play: Timeline, words: Words) -> None:
	""" The proposals of last night's dream, one of them accepted by voice. """
	play.say(words.proposals, words.language, then=0.0)
	play.cue(Local(words.proposed))
	play.cue(Read(longer_s=0.6))
	play.say(words.apply, words.language, then=0.0)
	play.cue(Local(words.applied))
	play.cue(Read())


def everywhere(play: Timeline, words: Words) -> None:
	""" A dictation into a chat, then a timer and a meeting's transcription, which the app does at once without the session. """
	play.cue(Leave())
	play.cue(Frame(center=(1490.0, 330.0), zoom=1.9))
	play.cue(Dictate(words.dictation, words.dictation_language), then=speaking_s(words.dictation) + 1.0)
	play.cue(Follow(), then=0.2)
	play.say(words.timer, words.language, then=0.0)
	play.cue(Local(words.timer_set))
	play.cue(Read())
	play.say(words.meeting, words.language, then=0.0)
	play.cue(Local(words.meeting_started))
	play.cue(Read())


def yours(play: Timeline, _words: Words) -> None:
	""" Her tray menu, whose Appearance and Voice submenus pick who she is, how she looks, sounds and rings. """
	play.cue(Leave())
	play.cue(Frame(center=(1500.0, 700.0), zoom=1.55), then=0.4)
	play.cue(Engines(), then=4.6)
	play.cue(Follow())


def ask(play: Timeline, request: str, language: str) -> None:
	""" The user asks, and the session takes the prompt as soon as Whisper hands it over. """
	play.say(request, language, then=0.0)
	play.hook("UserPromptSubmit", then=0.6, prompt="")

