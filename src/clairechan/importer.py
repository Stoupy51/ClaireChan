""" `clairechan-import`: hands the hub the past Claude Code sessions of this PC and of its WSL, which Claire then lists and resumes.

The PC's are resumed in their own folder by the PC's runner. WSL's, whose folders Windows cannot work in, go on from their history.
Its token, from `clairechan-hub pair pc-terminal --role terminal`, is read from `CLAIRECHAN_TERMINAL_TOKEN`
or the file `terminal.token` of `APP_DATA`.
"""
# Imports
import argparse
import contextlib
import json
import os
import urllib.request
from pathlib import Path

import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.claude_code import HOME, PROJECTS, transcripts
from clairechan.conversations.registry import title_of
from clairechan.hub_protocol.settings import SETTINGS, HubSettings
from clairechan.paths import APP_DATA

# Constants
TOKEN_FILE: Path = APP_DATA / "terminal.token"
WSL: Path = Path(r"\\wsl.localhost")
""" Where Windows reaches the WSL distributions, each user of each with the `.claude/projects` of its sessions. """
LXSS: str = r"Software\Microsoft\Windows\CurrentVersion\Lxss"
TEXT_CHARS: int = 4000
""" The most of a prompt or reply the hub keeps of an imported session. """
EVENTS: int = 400
""" The most prompts and replies it keeps of one, the last ones. """
SKIPPED: tuple[str, ...] = (str(HOME), str(Path(os.environ.get("TEMP", "/tmp"))))
""" Folders whose sessions are not imported: her own, already hers, and the temporary ones of tests. """


# Functions
def entries(projects: Path, runner: str, *, resumable: bool) -> list[JsonDict]:
	""" The sessions of a `projects` folder as the hub imports them: held by `runner`, resumed by their id when `resumable`. """
	found: list[JsonDict] = []
	for transcript in sorted(projects.glob("*/*.jsonl")):
		rows = list(transcripts.read_rows(transcript))
		turns = transcripts.exchanges(rows)
		cwd = transcripts.folder_of_session(rows)
		prompts = [text for kind, text in turns if kind == "prompt"]
		if not prompts or any(cwd.lower().startswith(skipped.lower()) for skipped in SKIPPED):
			continue
		found.append({
			"id": transcript.stem, "title": title_of(prompts[0]), "runner": runner, "session": transcript.stem if resumable else "",
			"cwd": cwd if resumable else "", "updated": transcript.stat().st_mtime,
			"events": [{"kind": kind, "text": text[:TEXT_CHARS]} for kind, text in turns[-EVENTS:]],
		})
	return found


def wsl_projects() -> list[Path]:
	""" The `projects` folders of the users of every WSL distribution, none when WSL is not there. """
	try:
		return [folder for name in distributions() for folder in (WSL / name / "home").glob("*/.claude/projects") if folder.is_dir()]
	except OSError:
		return []


def distributions() -> list[str]:
	""" The names of the WSL distributions, as Windows records them: its share lists none of them. None off Windows. """
	try:
		import winreg
	except ImportError:
		return []

	names: list[str] = []
	with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, LXSS) as lxss:
		for index in range(winreg.QueryInfoKey(lxss)[0]):
			with winreg.OpenKey(lxss, winreg.EnumKey(lxss, index)) as distribution:
				names.append(str(winreg.QueryValueEx(distribution, "DistributionName")[0]))
	return names


def send(hub: str, token: str, conversations: list[JsonDict], *, refresh: bool = False) -> int:
	request = urllib.request.Request(
		f"{hub}/api/import", data=json.dumps({"conversations": conversations, "refresh": refresh}).encode(), method="POST",
		headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
	)
	with urllib.request.urlopen(request, timeout=120) as response:
		return int(json.loads(response.read())["added"])


def read_token() -> str:
	return TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else ""


def main() -> None:
	parser = argparse.ArgumentParser(prog="clairechan-import", description=__doc__)
	parser.add_argument("--hub", default=HubSettings.load().url, help=f"The hub's URL, that of {SETTINGS} when not given.")
	parser.add_argument("--dry-run", action="store_true", help="Counts what would be imported, sending nothing.")
	parser.add_argument("--refresh", action="store_true", help="Also completes the history of the sessions imported before.")
	arguments = parser.parse_args()

	conversations = entries(PROJECTS, "pc", resumable=True)
	stp.info(f"PC: {len(conversations)} sessions")
	for projects in wsl_projects():
		found = entries(projects, "wsl", resumable=False)
		stp.info(f"WSL ({projects.parent.parent.name}): {len(found)} sessions")
		conversations += found
	if arguments.dry_run:
		return

	if not arguments.hub:
		raise SystemExit(f"No hub URL in {SETTINGS}: run clairechan-setup --mode hub")
	token = os.environ.get("CLAIRECHAN_TERMINAL_TOKEN") or read_token()
	if not token:
		raise SystemExit(f"No token: set CLAIRECHAN_TERMINAL_TOKEN or write it in {TOKEN_FILE}")
	changed = send(arguments.hub, token, conversations, refresh=arguments.refresh)
	stp.info(f"{'New or completed' if arguments.refresh else 'New'} conversations: {changed}")


if __name__ == "__main__":
	main()

