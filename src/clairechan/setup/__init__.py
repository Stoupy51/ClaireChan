""" Setup, run with `uv run clairechan-setup` and again whenever you want another mode: the Windows app, the hub, or both,
the machines that run her conversations, how she runs Claude Code, her voice, how you speak to her and her accounts.
It also prepares Whisper, the CPU's wake phrase spotter, her voice and Claude Code.

Without arguments in a terminal, it asks. With `--mode` or without a terminal, as an agent runs it, it asks nothing.
"""
# Imports
import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from clairechan.console import enable_colors
from clairechan.hub_protocol.settings import SETTINGS, HubSettings
from clairechan.setup import app, hub

# Constants
MODES: dict[str, str] = {
	"app": "Windows app: her voice and her avatar on this PC, nothing reachable from elsewhere.",
	"both": "Windows app and hub: the same, followed and driven from another device too, through a hub here or on a server.",
	"hub": "Hub only: this machine serves the hub to your devices, and may run conversations, without her voice app.",
}


# Classes
@dataclass(frozen=True)
class Choices:
	""" The flags of the command line, and whether the setup asks the user for those left out. """
	parser: argparse.ArgumentParser
	arguments: argparse.Namespace
	asking: bool

	def decide(self, flag: str, question: str, *, current: bool) -> bool:
		""" The switch `flag` given on the command line, else the answer to `question` when asking, else what it is now. """
		given: bool | None = getattr(self.arguments, flag)
		if given is not None:
			return given
		if self.asking:
			return ask(f"{question} (y/n)?", "y" if current else "n").lower().startswith("y")
		return current

	def branch(self, current: str) -> str:
		""" The branch to follow: the one given, else the answer when asking, else the current one, empty for none. """
		given: str | None = self.arguments.update_branch
		if given is None and self.asking:
			answer = ask("Follow a git branch to update herself every minute, such as main (empty: no)", current or "no")
			given = "" if answer.lower() in ("n", "no") else answer
		return current if given is None else given.strip()


# Functions
def main() -> None:
	enable_colors()
	choices = parse()
	mode = choices.arguments.mode or (choose_mode() if choices.asking else current_mode())
	if mode == "hub":
		hub.set_up_server(choices)
		return
	if mode == "both":
		hub.set_up_hub(choices, server=False)
	else:
		hub.pause_hub()
	app.set_up_app(choices)


def parse() -> Choices:
	parser = argparse.ArgumentParser("clairechan-setup", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("--mode", choices=MODES, help="The mode to switch to, kept as it is when not given without a terminal.")
	parser.add_argument(
		"--url", help="Where this machine reaches the hub, such as https://claire.example.org:8443, needed without a terminal "
		"until one is set. A hub served here goes on being served under a new URL on the same host, while a URL on another host "
		"without --listen means the hub now runs on that host.",
	)
	parser.add_argument("--listen", action="append", help="An address the hub listens on, when it runs here, repeated for several.")
	parser.add_argument(
		"--network", action="append", help="A network the hub answers, such as 10.8.0.0/24. Repeat it for several. "
		"Without it, the /24 of each private address it listens on.",
	)
	parser.add_argument(
		"--allow-public-network", action="store_true",
		help="Accepts a --network outside the private ranges without asking, which other hosts of the Internet may be on.",
	)
	parser.add_argument("--tls", type=Path, help="The folder of the hub's certificate, fullchain.pem and privkey.pem.")
	switches = {
		"--runner": "With --mode hub, runs conversations on this machine too, with its own accounts.",
		"--wsl": "With --mode both, has the app start a runner in WSL beside itself.",
		"--phone-voice": "With a hub here, says her replies in Japanese on the phone, through an AivisSpeech Engine on this machine.",
		"--remote-control": "Runs each conversation as a claude --remote-control, which claude.ai lists, not a headless one.",
		"--claude-desktop": "Lets her write in Claude Desktop's conversations through its window.",
		"--voice": "Says her replies aloud on this PC, in Japanese.",
		"--wake-phrase": "Listens for the wake phrase besides the push to talk keys.",
	}
	for switch, help_text in switches.items():
		parser.add_argument(switch, action=argparse.BooleanOptionalAction, help=f"{help_text} Kept as it is when not given.")
	parser.add_argument(
		"--update-branch", metavar="BRANCH",
		help="The git branch to follow to update itself every minute, such as main, or an empty string to follow none. "
		"With --mode hub, the hub's folder follows it and restarts its service. Kept as it is when not given.",
	)
	arguments = parser.parse_args()
	return Choices(parser, arguments, asking=arguments.mode is None and sys.stdin.isatty())


def current_mode() -> str:
	""" The mode the files show: a hub's settings mean the app and the hub, or the hub alone off Windows, where the app cannot run. """
	if not HubSettings.load(SETTINGS).url:
		return "app"
	return "both" if sys.platform == "win32" else "hub"


def choose_mode() -> str:
	current = current_mode()
	for number, (mode, description) in enumerate(MODES.items(), 1):
		print(f"  {number}. {description}{' (current)' if mode == current else ''}")
	answer = ask("Mode", str(list(MODES).index(current) + 1))
	return list(MODES)[int(answer) - 1] if answer.isdigit() and 0 < int(answer) <= len(MODES) else current


def ask(question: str, default: str) -> str:
	return input(f"{question} [{default}]: ").strip() or default


def ask_list(question: str, default: tuple[str, ...]) -> tuple[str, ...]:
	return tuple(item.strip() for item in ask(f"{question}, separated by commas", ", ".join(default)).split(",") if item.strip())

