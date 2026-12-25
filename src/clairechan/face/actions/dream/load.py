""" What slows the computer down, noted each loaded minute with the session behind it, so that the dream finds the costly habits. """
# Imports
import ctypes
import logging
import threading
import time
from collections import defaultdict
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

import msgspec
import psutil

from clairechan.claude_code import background, terminal
from clairechan.conversations import accounts, registry
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
JOURNAL: Path = APP_DATA / "load.jsonl"
""" A `Minute` a line, emptied once a dream read it. """
EVERY_S: int = 60
BUSY: float = 0.5
FREE_GB: float = 6.0
""" A minute is noted when the processor was busier than `BUSY`, or when less memory than this was free. """
HEAVIEST: int = 8
""" How many programs a minute names, and twice as many the dream is told. """
GB: int = 2**30
PROCESSES: int = 5
""" The `SystemProcessInformation` of `NtQuerySystemInformation`: all in one call of 6 ms, where psutil opens each for a second. """
TICKS: float = 1e7
""" The 100 ns Windows counts processor time in, by second. """
STARTERS: tuple[str, ...] = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID")
""" The variables Claude Code and Codex give the programs a session runs, which hold its id. """


# Classes
class Share(msgspec.Struct, frozen=True):
	""" What a program took, all its processes together. """
	program: str
	session: str
	""" The name of the session that started it, running or not, or the start of its id once nothing names it. Empty for none. """
	cores: float
	memory: float
	""" In GB, what Windows reserved for it, in use or not. """


class Minute(msgspec.Struct, frozen=True):
	at: int
	busy: float
	""" The share of the processor in use, from 0 to 1. """
	free: float
	""" The memory left, in GB. """
	heaviest: list[Share]


class Entry(ctypes.Structure):
	""" The start of Windows' `SYSTEM_PROCESS_INFORMATION`, up to the memory reserved. """
	_fields_ = [
		("Next", wintypes.ULONG), ("Threads", wintypes.ULONG), ("Reserved", ctypes.c_int64 * 3), ("CreateTime", ctypes.c_int64),
		("UserTime", ctypes.c_int64), ("KernelTime", ctypes.c_int64), ("NameLength", wintypes.USHORT), ("NameMax", wintypes.USHORT),
		("Name", ctypes.c_void_p), ("Priority", wintypes.LONG), ("Pid", ctypes.c_size_t), ("Parent", ctypes.c_size_t),
		("Handles", wintypes.ULONG), ("Session", wintypes.ULONG), ("Key", ctypes.c_size_t), ("PeakVirtual", ctypes.c_size_t),
		("Virtual", ctypes.c_size_t), ("PageFaults", wintypes.ULONG), ("Sizes", ctypes.c_size_t * 8), ("Private", ctypes.c_size_t),
	]


@dataclass(frozen=True)
class Process:
	name: str
	parent: int
	born: int
	spent: float
	""" Seconds of processor since it started. """
	memory: int


# Functions
def keep_journal() -> None:
	""" Notes the loaded minutes from now on, on a thread of its own. """
	threading.Thread(target=note_forever, daemon=True, name="load").start()


def note_forever() -> None:
	before, since = processes(), time.monotonic()
	psutil.cpu_percent()
	while True:
		time.sleep(EVERY_S)
		now, at = processes(), time.monotonic()
		busy, free = psutil.cpu_percent() / 100, psutil.virtual_memory().available / GB
		try:
			if busy > BUSY or free < FREE_GB:
				minute = Minute(int(time.time()), busy, round(free, 1), heaviest(before, now, at - since))
				with JOURNAL.open("ab") as file:
					file.write(msgspec.json.encode(minute) + b"\n")
		except Exception:
			LOG.exception("What loads the computer was not noted this minute")
		before, since = now, at


def processes() -> dict[int, Process]:
	""" Every process but the idle one, which stands for the processor at rest. """
	needed = wintypes.ULONG()
	query = ctypes.WinDLL("ntdll").NtQuerySystemInformation
	query(PROCESSES, None, 0, ctypes.byref(needed))
	# Processes may start between the two calls
	buffer = ctypes.create_string_buffer(needed.value + 2**18)
	query(PROCESSES, buffer, len(buffer), ctypes.byref(needed))

	found: dict[int, Process] = {}
	offset = 0
	while True:
		entry = Entry.from_buffer(buffer, offset)
		if entry.Pid:
			name = ctypes.wstring_at(entry.Name, entry.NameLength // 2)
			spent = (entry.UserTime + entry.KernelTime) / TICKS
			found[entry.Pid] = Process(name, entry.Parent, entry.CreateTime, spent, entry.Private)
		if not entry.Next:
			return found
		offset += entry.Next


def heaviest(before: dict[int, Process], now: dict[int, Process], elapsed: float) -> list[Share]:
	""" The programs that took the most of the computer, processor and memory counted alike, over the `elapsed` seconds. """
	sessions = {pid: session_of(pid) for pid, process in now.items() if process.name == "claude.exe"}
	left = {pid: started_by(pid) for pid in now if pid not in sessions and parent_of(pid, now) is None}
	if any(left.values()):
		names = names_by_session()
		sessions |= {pid: names.get(session, session[:8]) for pid, session in left.items() if session}
	cores: defaultdict[tuple[str, str], float] = defaultdict(float)
	memory: defaultdict[tuple[str, str], int] = defaultdict(int)
	for pid, process in now.items():
		key = process.name, starter(pid, now, sessions)
		earlier = before.get(pid)
		cores[key] += (process.spent - (earlier.spent if earlier and earlier.born == process.born else 0)) / elapsed
		memory[key] += process.memory

	shares = [Share(*key, round(cores[key], 2), round(held / GB, 1)) for key, held in memory.items()]
	processors, total = psutil.cpu_count() or 1, psutil.virtual_memory().total / GB
	return sorted(shares, key=lambda share: share.cores / processors + share.memory / total, reverse=True)[:HEAVIEST]


def session_of(pid: int) -> str:
	""" The name of the session a `claude` runs, empty for one started for a single answer, or that ended. """
	try:
		command = psutil.Process(pid).cmdline()
	except psutil.Error:
		return ""
	return next((command[at + 1] for at, word in enumerate(command[:-1]) if word in ("-n", "--remote-control")), "")


def started_by(pid: int) -> str:
	""" The id of the session that left a process running, such as a Minecraft server, empty for none or a process of Windows. """
	try:
		variables = psutil.Process(pid).environ()
	except (psutil.Error, OSError):
		return ""
	return next((variables[name] for name in STARTERS if name in variables), "")


def names_by_session() -> dict[str, str]:
	""" The names `session_of` gives the conversations and the sister sessions, by session id, those that ended among them. """
	jobs = (job for config in accounts.Pool.load(accounts.FILE).configs for job in background.jobs(config).values())
	conversations = registry.names_by_session().items()
	return {job.session_id: job.name for job in jobs} | {session: terminal.session_name(name) for session, name in conversations}


def parent_of(pid: int, now: dict[int, Process]) -> int | None:
	""" The process that started another, None once it ended: Windows may give its number to a later one. """
	parent = now.get(now[pid].parent)
	return now[pid].parent if parent and parent.born < now[pid].born else None


def starter(pid: int, now: dict[int, Process], sessions: dict[int, str]) -> str:
	""" The session a process descends from, empty when none does.

	>>> claude, bash, reused = Process("claude.exe", 1, 10, 0, 0), Process("bash.exe", 2, 20, 0, 0), Process("java.exe", 2, 5, 0, 0)
	>>> [starter(pid, {2: claude, 3: bash, 4: reused}, {2: "MGS review"}) for pid in (2, 3, 4)]
	['MGS review', 'MGS review', '']
	"""
	while not (session := sessions.get(pid, "")):
		if (parent := parent_of(pid, now)) is None:
			return ""
		pid = parent
	return session


def summary() -> list[str]:
	""" What the journal holds, for the dream's report: the programs by the processor time they took, with the most memory of each. """
	minutes = [msgspec.json.decode(line, type=Minute) for line in JOURNAL.read_bytes().splitlines()] if JOURNAL.exists() else []
	hours: defaultdict[tuple[str, str], float] = defaultdict(float)
	most: defaultdict[tuple[str, str], float] = defaultdict(float)
	for share in (share for minute in minutes for share in minute.heaviest):
		key = share.program, share.session
		hours[key] += share.cores * EVERY_S / 3600
		most[key] = max(most[key], share.memory)

	full, short = sum(minute.busy > 0.95 for minute in minutes), sum(minute.free < 4 for minute in minutes)
	return [
		f"Load: {len(minutes)} loaded minutes, {full} with the processor full and {short} with less than 4 GB of memory free.",
		"| Program | Session | Core hours | Most memory |", "|---|---|---|---|",
		*(
			f"| {program} | {session or '-'} | {spent:.1f} | {most[program, session]:.1f} GB |"
			for (program, session), spent in sorted(hours.items(), key=lambda item: -item[1])[:2 * HEAVIEST]
		),
	]

