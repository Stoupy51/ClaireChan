""" Copies of the conversations' transcripts kept on another machine, so that a machine that fails loses nothing and another resumes
its conversations: never by git, the transcripts being large and holding what the sessions read.

The machine that holds a conversation sends after each turn what its session's files gained (`copy`: `conversation`, `session`,
`cwd`, `file`, `offset`, `size` of the whole file as the sender read it, `data` in base64, `restart` when the file shrank),
in pieces under the WebSockets' message size.
The keeper answers `copied` (`conversation`, `file`, `size`) when a piece does not follow what it holds,
and the sender goes on from there.
A copy holds the files of one machine, the last one that sent it a piece or the one it was given to with its conversation:
the pieces of another machine start it over.
It tells the sizes it holds of a machine's conversations each time that machine connects (`copies`: `held`).
A conversation the rules keep on its machine is never sent, and `uncopy` has the keeper delete what it held of it.
"""
# Imports
import base64
import gzip
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import cast

from stouputils.typing import JsonDict, is_generic_instance

from clairechan.claude_code import NO_WINDOW, transcripts

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.copies")
PIECE_BYTES: int = 512 * 1024
""" The most of a file one message carries, which base64 makes a third larger, under the 1 MiB WebSockets accept by default. """
SCAN_BYTES: int = 8 * 1024 * 1024
""" How much of a transcript is read at once to find its folders and the patterns of `Rules.private_tools`. """
CONVERSATION: re.Pattern[str] = re.compile(r"[\w-]{1,100}")
""" What a conversation's id may be to name its copy's folder. """
FILE: re.Pattern[str] = re.compile(r"[\w.-]{1,200}(?:/[\w.-]{1,200}){0,6}")
""" What a file of a copy may be called: a path within its folder, never one that climbs out of it. """
META: str = "copy.json"
FILES: str = "files"
PACK_AFTER_S: float = 86400.0
""" How long a file of a copy stays as it is once it stops growing, before it is compressed. """
TIDY_EVERY_S: float = 3600.0
DELETE_TRIES: int = 20
DELETE_WAIT_S: float = 0.05
""" How long a deletion waits before trying again, while Windows keeps a file of the copy open. """
THREAD_MODE_BACKGROUND_BEGIN: int = 0x00010000
""" What has a Windows thread run at the lowest priority, for the processor as for the disk. """


# Classes
@dataclass(frozen=True)
class Rules:
	""" Which conversations stay on the machine that holds them. """
	own_remotes: tuple[str, ...] = ()
	never_copied: tuple[str, ...] = ()
	private_tools: tuple[str, ...] = ()

	def refusal(self, folders: Iterable[str], data: bytes) -> str:
		""" Why a conversation that worked in `folders`, and whose transcript gained `data`, stays on its machine,
		empty when it does not.

		>>> rules = Rules(never_copied=("D:/work",), private_tools=("mcp__tracker__",))
		>>> rules.refusal(["D:\\\\work\\\\client"], b""), rules.refusal(["D:/workshop"], b'{"name":"mcp__tracker__read"}')
		('D:\\\\work\\\\client is never copied', 'its transcript holds mcp__tracker__')
		>>> rules.refusal(["D:/workshop"], b"")
		''
		"""
		for folder in folders:
			if reason := self.folder_refusal(folder):
				return reason
		found = next((pattern for pattern in self.private_tools if re.search(pattern.encode(), data)), None)
		return f"its transcript holds {found}" if found else ""

	def folder_refusal(self, folder: str) -> str:
		""" Why a conversation that works in a folder stays on its machine, empty when it does not. """
		normal = normalized(folder)
		if any(normal == kept or normal.startswith(f"{kept}/") for kept in map(normalized, self.never_copied)):
			return f"{folder} is never copied"

		# Only the user's own repositories leave the machine, once their remotes were read here
		if not self.own_remotes:
			return ""
		if not Path(folder).is_dir():
			return f"{folder} cannot be checked on this machine"
		remotes = remotes_of(folder)
		if remotes is not None and not any(re.search(pattern, remote) for pattern in self.own_remotes for remote in remotes):
			return f"{folder} is not in one of your own repositories"
		return ""


# Grows as the keeper reports sizes and as the transcript is scanned
@dataclass
class Sent:
	""" What a sender knows of a conversation's copy on the keeper. """
	sizes: dict[str, int] = field(default_factory=dict[str, int])
	""" The size the keeper holds of each file, by its path from the session's project folder. """
	scanned: int = 0
	""" How much of the session's transcript was read for its folders and patterns. """
	folders: set[str] = field(default_factory=set[str])
	refused: str = ""
	""" Why the conversation stays on this machine, empty while it may be copied. """


class Copier:
	""" Sends the keeper what the transcripts of the conversations this machine holds gained, as `Rules` allow. """

	def __init__(self, rules: Rules) -> None:
		self.rules = rules
		self.sent: dict[str, Sent] = {}
		self.known = threading.Event()
		""" Set once the keeper told the sizes it holds, before which nothing is sent: it would be sent again from the start. """

	def on_message(self, message: dict[str, object]) -> bool:
		""" Takes the keeper's `copies` or `copied`, and says whether the message was one of them. """
		if message.get("kind") == "copies":
			held = cast(dict[str, dict[str, int]], message.get("held") or {})
			for conversation, sizes in held.items():
				self.state(conversation).sizes = {str(name): int(size) for name, size in sizes.items()}
			self.known.set()
			return True
		if message.get("kind") == "copied":
			self.state(str(message["conversation"])).sizes[str(message["file"])] = int(cast(int, message["size"]))
			return True
		return False

	def lost(self) -> None:
		""" The keeper went away: what it holds is told again when it is back. """
		self.known.clear()
		for sent in self.sent.values():
			sent.sizes = {}

	def state(self, conversation: str) -> Sent:
		return self.sent.setdefault(conversation, Sent())

	def pieces(self, conversation: str, transcript: Path, cwd: str = "") -> Iterator[JsonDict]:
		""" The messages that bring the keeper's copy of a conversation up to its session's files, `uncopy` alone once the rules
		keep it here. Each piece counts as held once given: the keeper's `copied` corrects that. """
		sent = self.state(conversation)
		if sent.refused or not transcript.is_file():
			return
		sent.folders |= {cwd} if cwd else set()
		if reason := self.scan(sent, transcript):
			sent.refused = reason
			LOG.warning("Conversation %s stays on this machine: %s", conversation[:8], reason)
			yield {"kind": "uncopy", "conversation": conversation}
			return
		for name, path in transcripts.session_files(transcript):
			yield from self.file_pieces(conversation, transcript.stem, cwd, name, path)

	def scan(self, sent: Sent, transcript: Path) -> str:
		""" Reads what the transcript gained, up to its last whole line, and says why the rules keep it here,
		empty when they do not. """
		if transcript.stat().st_size < sent.scanned:
			sent.scanned = 0
		with transcript.open("rb") as file:
			file.seek(sent.scanned)
			while data := file.read(SCAN_BYTES):
				whole = data[:data.rfind(b"\n") + 1]
				if not whole:
					break
				sent.scanned += len(whole)
				file.seek(sent.scanned)
				sent.folders |= transcripts.folders_in(whole)
				if reason := self.rules.refusal(sent.folders, whole):
					return reason
		return self.rules.refusal(sent.folders, b"")

	def file_pieces(self, conversation: str, session: str, cwd: str, name: str, path: Path) -> Iterator[JsonDict]:
		sent = self.state(conversation)
		size, held = path.stat().st_size, sent.sizes.get(name, 0)
		restart = size < held
		held = 0 if restart else held
		with path.open("rb") as file:
			file.seek(held)
			while held < size and (data := file.read(min(PIECE_BYTES, size - held))):
				yield {
					"kind": "copy", "conversation": conversation, "session": session, "cwd": cwd, "file": name, "offset": held,
					"size": size, "data": base64.b64encode(data).decode(), **({"restart": True} if restart and not held else {}),
				}
				held += len(data)
				sent.sizes[name] = held


class Copies:
	""" The copies a machine keeps of the conversations other machines hold: a folder each, readable by its user only,
	its files compressed once they stop growing, and the copies of conversations idle too long deleted. """

	def __init__(self, root: Path) -> None:
		self.root = root
		self.lock = threading.RLock()

	def folder(self, conversation: str) -> Path:
		if not CONVERSATION.fullmatch(conversation):
			raise ValueError(f"Not a conversation: {conversation}")
		return self.root / conversation

	def meta(self, conversation: str) -> JsonDict:
		""" What is known of a copy: `session`, `cwd`, the `runner` whose files it holds, the `sizes` of its files,
		those `cut` short of the size their sender read, and when it was last `updated`. """
		path = self.folder(conversation) / META
		# Windows refuses to open a file another thread is replacing
		try:
			with self.lock:
				meta = json.loads(path.read_text(encoding="utf-8"))
			if not is_generic_instance(meta, JsonDict):
				raise ValueError(f"{path} holds no JSON object")
			return meta
		except FileNotFoundError:
			# No copy, or one deleted as it is read
			return {"sizes": {}}

	def conversations(self) -> list[str]:
		""" The conversations this machine keeps a copy of. """
		return sorted(path.parent.name for path in self.root.glob(f"*/{META}")) if self.root.is_dir() else []

	def has(self, conversation: str) -> bool:
		return bool(self.meta(conversation).get("sizes"))

	def sizes(self, conversation: str) -> dict[str, int]:
		return dict(cast(dict[str, int], self.meta(conversation)["sizes"]))

	def held(self, conversations: Iterable[str]) -> dict[str, dict[str, int]]:
		""" The sizes of the files held of each conversation that has a copy. """
		return {conversation: sizes for conversation in conversations if (sizes := self.sizes(conversation))}

	def write(self, runner: str, message: JsonDict) -> int | None:
		""" Adds a piece of a `copy` message to a copy, and returns None, or the size the copy holds of that file
		when the piece does not follow it, so that the sender goes on from there: 0 while it holds another machine's files.

		Raises:
			ValueError: The message names no conversation or file a copy may hold.
		"""
		conversation, name = str(message["conversation"]), str(message["file"])
		if not FILE.fullmatch(name) or ".." in name.split("/"):
			raise ValueError(f"Not a file of a copy: {name}")
		folder = self.folder(conversation)
		data, offset = base64.b64decode(str(message["data"])), int(message["offset"])
		with self.lock:
			meta: JsonDict = self.meta(conversation)
			if meta.get("runner", runner) != runner:
				meta = {"sizes": {}}
			sizes = cast(dict[str, int], meta["sizes"])
			held = sizes.get(name, 0)
			if offset != held and not (offset == 0 and message.get("restart")):
				return held

			path = folder / FILES / name
			private_folder(path.parent)
			unpack(path)
			flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0) | (os.O_TRUNC if offset == 0 else os.O_APPEND)
			with os.fdopen(os.open(path, flags, 0o600), "wb") as file:
				file.write(data)

			sizes[name] = offset + len(data)
			cut = [file for file in meta.get("cut", []) if file != name] + ([name] if sizes[name] < int(message["size"]) else [])
			session, cwd = (str(message.get(key) or meta.get(key) or "") for key in ("session", "cwd"))
			meta |= {"session": session, "cwd": cwd, "runner": runner, "sizes": sizes, "cut": cut, "updated": time.time()}
			write_private(folder / META, json.dumps(meta))
		return None

	def hand(self, conversation: str, runner: str) -> bool:
		""" Has a whole copy, none of its files cut short, follow its conversation to `runner`, which goes on from it,
		and says whether it did. """
		with self.lock:
			meta = self.meta(conversation)
			if not meta["sizes"] or meta.get("cut"):
				return False
			write_private(self.folder(conversation) / META, json.dumps(meta | {"runner": runner}))
		return True

	def files(self, conversation: str) -> Path | None:
		""" The folder of a copy's files, laid out as `transcripts.session_files` names them, each unpacked, None without a copy. """
		if not self.has(conversation):
			return None
		folder = self.folder(conversation) / FILES
		with self.lock:
			for packed in list(folder.rglob("*.gz")):
				unpack(packed.with_suffix(""))
		return folder

	def transcript(self, conversation: str) -> Path | None:
		""" The copy of the session's transcript, unpacked, None without a copy. """
		meta = self.meta(conversation)
		folder = self.folder(conversation) / FILES
		path = folder / f"{meta.get('session', '')}.jsonl"
		if not meta.get("session"):
			return None
		with self.lock:
			unpack(path)
		return path if path.is_file() else None

	def delete(self, conversation: str) -> None:
		""" Deletes a copy, trying again for a moment while Windows refuses to delete one of its files that is still open,
		as an antivirus or a reader keeps a file just written. """
		folder = self.folder(conversation)
		with self.lock:
			for _attempt in range(DELETE_TRIES):
				shutil.rmtree(folder, ignore_errors=True)
				if not folder.exists():
					return
				time.sleep(DELETE_WAIT_S)
		LOG.warning("The copy of conversation %s could not be deleted", conversation[:8])

	def tidy(self, days: float, total_bytes: float, now: float | None = None) -> None:
		""" Compresses the files that stopped growing, deletes the copies idle for `days`, then those idle the longest
		while the copies take more than `total_bytes`. """
		now = now or time.time()
		copies: list[tuple[float, int, str]] = []
		kept: list[Path] = list(self.root.glob(f"*/{META}")) if self.root.is_dir() else []
		for meta_path in kept:
			conversation = meta_path.parent.name
			updated = float(self.meta(conversation).get("updated") or 0)
			if now - updated > days * 86400:
				self.delete(conversation)
				continue
			with self.lock:
				for path in (meta_path.parent / FILES).rglob("*"):
					if path.is_file() and path.suffix != ".gz" and now - path.stat().st_mtime > PACK_AFTER_S:
						pack(path)
			size = sum(path.stat().st_size for path in meta_path.parent.rglob("*") if path.is_file())
			copies.append((updated, size, conversation))
		total = sum(size for _updated, size, _conversation in copies)
		for _updated, size, conversation in sorted(copies):
			if total <= total_bytes:
				break
			LOG.warning("The copy of conversation %s is deleted: the copies take more than %d bytes", conversation[:8], total_bytes)
			self.delete(conversation)
			total -= size


# Functions
def normalized(folder: str) -> str:
	r""" A folder as the rules compare it: forward slashes, no trailing one, in lower case.

	>>> normalized("D:\\Work\\"), normalized("/home/me/")
	('d:/work', '/home/me')
	"""
	return folder.replace("\\", "/").rstrip("/").lower()


@cache
def remotes_of(folder: str) -> tuple[str, ...] | None:
	""" The URLs of the remotes of the git repository a folder is in, None when it is in none. """
	def git(*arguments: str) -> subprocess.CompletedProcess[str]:
		return subprocess.run(
			["git", "-C", folder, *arguments], capture_output=True, text=True, encoding="utf-8", errors="replace",
			timeout=20, creationflags=NO_WINDOW, check=False,
		)
	try:
		if git("rev-parse", "--git-dir").returncode:
			return None
		listed = git("config", "--get-regexp", r"^remote\..*\.url$").stdout
	except (OSError, subprocess.TimeoutExpired):
		return None
	return tuple(line.split(" ", 1)[1] for line in listed.splitlines() if " " in line)


def private_folder(folder: Path) -> None:
	""" Makes a folder and those missing above it, readable by their user only. """
	for path in reversed([path for path in (folder, *folder.parents) if not path.exists()]):
		path.mkdir(mode=0o700)


def write_private(path: Path, text: str) -> None:
	""" Replaces a file by one readable by its user only, whole even when the machine stops while it is written. """
	partial = path.with_suffix(".tmp")
	with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
		file.write(text)
	partial.replace(path)


def pack(path: Path) -> None:
	""" Compresses a file of a copy next to it, readable by its user only, and removes it. """
	flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
	raw = os.fdopen(os.open(path.with_name(f"{path.name}.gz"), flags, 0o600), "wb")
	with path.open("rb") as source, raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as target:
		shutil.copyfileobj(source, target)
	path.unlink()


def unpack(path: Path) -> None:
	""" Brings back a file of a copy that was compressed, when it was. """
	packed = path.with_name(f"{path.name}.gz")
	if not packed.is_file():
		return
	flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
	with gzip.open(packed, "rb") as source, os.fdopen(os.open(path, flags, 0o600), "wb") as target:
		shutil.copyfileobj(source, target)
	packed.unlink()


def lower_priority() -> None:
	""" Has the thread that calls it give way to everything else, its reads and writes included on Windows. """
	if os.name == "nt":
		import ctypes
		kernel = ctypes.WinDLL("kernel32")
		kernel.SetThreadPriority(kernel.GetCurrentThread(), THREAD_MODE_BACKGROUND_BEGIN)
		return
	setpriority = getattr(os, "setpriority", None)
	if setpriority:
		with suppress(OSError):
			setpriority(getattr(os, "PRIO_PROCESS", 0), threading.get_native_id(), 10)

