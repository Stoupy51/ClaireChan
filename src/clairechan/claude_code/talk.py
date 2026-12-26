""" A `claude` kept open to talk aloud: its words come as it writes them, and an answer nobody listens to any more is cut short. """
# Imports
import asyncio
import contextlib
import subprocess
import tempfile
from collections.abc import AsyncGenerator

import msgspec
import stouputils as stp

from clairechan.claude_code import NO_WINDOW, stream

# Constants
MODEL: str = "sonnet"
""" Its first words come in 0.5 to 1.5 s, as soon as Haiku's, and it keeps better to what it was told. """
LINE_BYTES: int = 2**24
CUT_S: float = 0.3
""" How long an answer may take to end once cut, before it is cut again: a cut that reaches `claude` before the prompt is lost. """


# Classes
class Delta(msgspec.Struct, frozen=True):
	text: str = ""


class Written(msgspec.Struct, frozen=True):
	""" A piece of the answer as the API streams it, whose `delta` holds words when it is one of text. """
	delta: Delta = Delta()


class Line(msgspec.Struct, frozen=True):
	""" What a line tells of the answer: words it gained, or how it ended. """
	type: str
	event: Written = Written()
	is_error: bool = False
	result: str = ""


class Talker:
	""" One `claude` and what was said to it, driven by a single task at a time. """

	def __init__(self, system_prompt: str, env: dict[str, str]) -> None:
		self.system_prompt, self.env = system_prompt, env
		self.process: asyncio.subprocess.Process | None = None
		self.answering = False
		""" Whether it still writes the answer to a prompt. """

	async def start(self) -> None:
		await self.close()
		self.answering = False
		self.process = await asyncio.create_subprocess_exec(
			*stream.helper(self.system_prompt, MODEL), "--include-partial-messages", cwd=tempfile.gettempdir(), env=self.env,
			stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, limit=LINE_BYTES, creationflags=NO_WINDOW,
		)

	async def ask(self, prompt: str) -> AsyncGenerator[str]:
		""" The words of its answer as it writes them. An answer that is not read to its end is cut short.

		Raises:
			ConnectionError: It ended, or Claude refused to answer, for the reason given.
		"""
		await self.settle()
		self.write(stream.prompt(prompt))
		self.answering = True
		try:
			while self.answering:
				line = await self.read()
				if line.event.delta.text:
					yield line.event.delta.text
				elif line.is_error:
					raise ConnectionError(line.result)
		finally:
			if self.answering:
				self.write(stream.control("cut", "interrupt"))

	async def settle(self) -> None:
		""" Waits for the end of an answer that was cut. """
		while self.answering:
			with contextlib.suppress(TimeoutError):
				async with asyncio.timeout(CUT_S):
					while self.answering:
						await self.read()
			if self.answering:
				self.write(stream.control("cut", "interrupt"))

	async def read(self) -> Line:
		assert self.process
		assert self.process.stdout
		if not (written := await self.process.stdout.readline()):
			self.answering = False
			raise ConnectionError("claude stopped")
		line = msgspec.json.decode(written, type=Line)
		self.answering = line.type != "result"
		return line

	def write(self, line: str) -> None:
		assert self.process
		assert self.process.stdin
		self.process.stdin.write(line.encode())

	async def close(self) -> None:
		if self.process and self.process.returncode is None:
			await asyncio.to_thread(stp.kill_process_tree, self.process.pid)
			await self.process.wait()

