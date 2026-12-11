""" The Windows app's switches, and what it needs before it starts: Whisper, her voice and Claude Code's sign-in. """
# Imports
import json
import shutil
import subprocess

import stouputils as stp

from clairechan import config, setup
from clairechan.claude_code import HOME, trust
from clairechan.config import Config, save_setting
from clairechan.setup import accounts

# Constants
CLAUDE_DESKTOP: str = "claude.exe"
""" The program of the Claude Desktop app, whose Code conversations she may write in through its window, as the user would. """


# Functions
def set_up_app(choices: setup.Choices) -> None:
	""" The Windows app's choices, then what it downloads and Claude Code's sign-in. """
	current = Config.load()
	remote = choices.decide(
		"remote_control", "Run each conversation as a claude --remote-control session, which claude.ai and the Claude app list "
		"(n for a plan without Remote Control)", current=current.remote_control,
	)
	set_switch("remote_control", value=remote, current=current.remote_control, label="Remote control mode")
	allow_claude_desktop(choices)
	question = "Say her replies aloud on this PC, in Japanese, translated by Claude Haiku and said by AivisSpeech"
	set_switch("voice", value=choices.decide("voice", question, current=current.voice), current=current.voice, label="Her voice")
	question = f'Listen for the wake phrase "Hey {current.name}" (y), or only for the push to talk keys her tray menu records (n)'
	wake = choices.decide("wake_phrase", question, current=current.wake_phrase)
	set_switch("wake_phrase", value=wake, current=current.wake_phrase, label="The wake phrase")
	follow_branch(choices)
	if not remote:
		accounts.guide_accounts(asking=choices.asking)
	prepare_voice()
	prepare_claude()


def set_switch(key: str, *, value: bool, current: bool, label: str) -> None:
	if value != current:
		save_setting(key, "true" if value else "false", config.USER_CONFIG)
		stp.info(f"{label}: {'on' if value else 'off'}")


def allow_claude_desktop(choices: setup.Choices) -> None:
	""" Lets her fill and send the prompt of a Claude Desktop conversation, the only way in, as Desktop has no API nor sync.
	She still asks before each send, as for any button that sends. """
	apps = dict(Config.load().apps)
	question = "Let her write in the Claude Desktop app's conversations, by its window"
	acting = apps.get(CLAUDE_DESKTOP) == "act"
	allowed = choices.decide("claude_desktop", question, current=acting)
	if allowed == acting:
		return
	if allowed:
		apps[CLAUDE_DESKTOP] = "act"
	else:
		apps.pop(CLAUDE_DESKTOP, None)
	table = ", ".join(f"{json.dumps(program)} = {json.dumps(level)}" for program, level in apps.items())
	save_setting("apps", f"{{ {table} }}", config.USER_CONFIG)
	stp.info(f"Claude Desktop: she {'may' if allowed else 'may no longer'} write in its conversations")


def follow_branch(choices: setup.Choices) -> None:
	""" Has the app update itself from a git branch of this repository, off by default. A machine that only serves the hub
	keeps its branch in the hub's settings. """
	current = Config.load().update_branch
	chosen = choices.branch(current)
	if chosen == current:
		return
	save_setting("update_branch", json.dumps(chosen), config.USER_CONFIG)
	stp.info(f"Updates: she follows {chosen}" if chosen else "Updates: she no longer updates herself")


def prepare_voice() -> None:
	import numpy as np

	from clairechan.voice.audio import GPU, RATE, load_whisper
	from clairechan.voice.engines.aivisspeech import MODEL, RUN, install_engine
	from clairechan.voice.wake import load_spotter

	device = "GPU" if GPU else "CPU, as no NVIDIA GPU was found"
	stp.progress(f"Downloading Whisper ({'1.6' if GPU else '0.5'} GB the first time) and running it once on the {device}...")
	segments, _ = load_whisper().transcribe(np.zeros(RATE, np.float32), language="en")
	list(segments)
	stp.progress("Downloading the wake phrase spotter (18 MB the first time)...")
	load_spotter()
	stp.info(f"Whisper runs on the {device}")
	config = Config.load()
	if config.voice and config.voice_engine in ("", "aivisspeech") and not (RUN.exists() and MODEL.exists()):
		stp.progress("Downloading AivisSpeech, her Japanese voice (0.5 GB), which voice = false in the config turns off...")
		install_engine()


def prepare_claude() -> None:
	if not shutil.which("claude"):
		stp.warning(f"Install Claude Code, then run this setup again: {stp.CYAN}https://code.claude.com/docs/en/setup")
		return
	if not signed_in():
		stp.progress("Claude Code opens its sign-in page: sign in with your Claude Pro or Max account.")
		subprocess.run(["claude", "auth", "login"], check=False)
	# The decision stays with the user: Claude Code shows its own dialog, and records the answer in a file it keeps rewriting
	if not trust.is_trusted(HOME):
		stp.progress('Claude Code opens in her folder and asks if you trust it: pick "Yes, I trust this folder", then type /exit')
		HOME.mkdir(parents=True, exist_ok=True)
		subprocess.run(["claude"], cwd=HOME, check=False)

	if signed_in() and trust.is_trusted(HOME):
		stp.info(f"Claude Code is ready. Start the app with: {stp.CYAN}uv run clairechan")
	else:
		stp.warning("Claude Code is not signed in or does not trust this folder yet: run this setup again.")


def signed_in() -> bool:
	""" Whether Claude Code is signed in with a Claude subscription, which the app needs instead of an API key. """
	status = json.loads(subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, check=False).stdout)
	return status.get("authMethod") == "claude.ai"

