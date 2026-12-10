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
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import msgspec
import stouputils as stp

from clairechan.conversations.disk import pack, private_folder, unpack, write_private

if TYPE_CHECKING:
	from clairechan.hub_protocol import to_runner

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.copies")
PIECE_BYTES: int = 512 * 1024
""" The most of a file one message carries, which base64 makes a third larger, under the 1 MiB WebSockets accept by default. """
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


# Classes
class Meta(msgspec.Struct, frozen=True):
	""" What is known of a copy: the `session` and `cwd` of its conversation, the `runner` whose files it holds,
	the `sizes` of its files, those `cut` short of the size their sender read, and when it was last `updated`. """
	session: str = ""
	cwd: str = ""
	runner: str = ""
	sizes: dict[str, int] = {}
	cut: list[str] = []
	updated: float = 0.0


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

	def meta(self, conversation: str) -> Meta:
		""" What is known of a copy, nothing when it has none.

		Raises:
			ValueError: The file of the copy's meta is not what `Meta` holds, the path of the field named.
		"""
		path = self.folder(conversation) / META
		# Windows refuses to open a file another thread is replacing
		try:
			with self.lock:
				data = path.read_bytes()
		except FileNotFoundError:
			# No copy, or one deleted as it is read
			return Meta()
		try:
			return msgspec.json.decode(data, type=Meta)
		except msgspec.DecodeError as error:
			raise ValueError(f"{path} holds no copy: {error}") from error

	def conversations(self) -> list[str]:
		""" The conversations this machine keeps a copy of. """
		return sorted(path.parent.name for path in self.root.glob(f"*/{META}")) if self.root.is_dir() else []

	def has(self, conversation: str) -> bool:
		return bool(self.meta(conversation).sizes)

	def sizes(self, conversation: str) -> dict[str, int]:
		return dict(self.meta(conversation).sizes)

	def held(self, conversations: Iterable[str]) -> dict[str, dict[str, int]]:
		""" The sizes of the files held of each conversation that has a copy. """
		return {conversation: sizes for conversation in conversations if (sizes := self.sizes(conversation))}

	def write(self, runner: str, message: to_runner.Piece) -> int | None:
		""" Adds a piece of a `copy` message to a copy, and returns None, or the size the copy holds of that file
		when the piece does not follow it, so that the sender goes on from there: 0 while it holds another machine's files.

		Raises:
			ValueError: The message names no conversation or file a copy may hold.
		"""
		conversation, name = message.conversation, message.file
		if not FILE.fullmatch(name) or ".." in name.split("/"):
			raise ValueError(f"Not a file of a copy: {name}")
		folder = self.folder(conversation)
		data, offset = base64.b64decode(message.data), message.offset
		with self.lock:
			meta = self.meta(conversation)
			if meta.runner not in ("", runner):
				meta = Meta()
			sizes = dict(meta.sizes)
			held = sizes.get(name, 0)
			if offset != held and not (offset == 0 and message.restart):
				return held

			path = folder / FILES / name
			private_folder(path.parent)
			unpack(path)
			flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0) | (os.O_TRUNC if offset == 0 else os.O_APPEND)
			with os.fdopen(os.open(path, flags, 0o600), "wb") as file:
				file.write(data)

			sizes[name] = offset + len(data)
			cut = [file for file in meta.cut if file != name] + ([name] if sizes[name] < message.size else [])
			meta = Meta(
				session=message.session or meta.session, cwd=message.cwd or meta.cwd, runner=runner, sizes=sizes, cut=cut,
				updated=time.time(),
			)
			write_private(folder / META, msgspec.json.encode(meta).decode())
		return None

	def hand(self, conversation: str, runner: str) -> bool:
		""" Has a whole copy, none of its files cut short, follow its conversation to `runner`, which goes on from it,
		and says whether it did. """
		with self.lock:
			meta = self.meta(conversation)
			if not meta.sizes or meta.cut:
				return False
			write_private(self.folder(conversation) / META, msgspec.json.encode(msgspec.structs.replace(meta, runner=runner)).decode())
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
		path = folder / f"{meta.session}.jsonl"
		if not meta.session:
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
			updated = self.meta(conversation).updated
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
	""" The URLs of the remotes of the git repository a folder is in, none when it has none, None when it is in none. """
	try:
		stp.run_git_command(["rev-parse", "--git-dir"], folder, 20)
	except (OSError, RuntimeError, subprocess.TimeoutExpired):
		return None
	try:
		listed = stp.run_git_command(["config", "--get-regexp", r"^remote\..*\.url$"], folder, 20)
	except RuntimeError:
		return ()
	except (OSError, subprocess.TimeoutExpired):
		return None
	return tuple(line.split(" ", 1)[1] for line in listed.splitlines() if " " in line)

