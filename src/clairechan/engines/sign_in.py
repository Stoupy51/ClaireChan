""" Provider sign-in on the machine that owns the account. Only the short-lived challenge reaches its requesting client. """
import asyncio
import json
import re
import shutil
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urlsplit

import msgspec

from clairechan.claude_code import NO_WINDOW, environment
from clairechan.codex import protocol
from clairechan.conversations.accounts import DEFAULT, FILE, Account, AccountsFile, Pool
from clairechan.engines.codex_process import CodexProcess, account_list, offered_models
from clairechan.engines.engine import Engine, Told
from clairechan.hub_protocol import to_hub, to_runner

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,47}")
ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")
CODE = re.compile(r"\b[A-Z0-9]{4}-[A-Z0-9]{4,5}\b")
LOGIN_S = 600
type Notify = Callable[[to_hub.SignInStatus | to_hub.Accounts], Awaitable[None]]


def challenge(output: str, engine: str) -> tuple[str, str]:
	""" Match only the provider's own login link. Never echo CLI diagnostics, access or refresh tokens. """
	text = ANSI.sub("", output)
	for match in re.finditer(r"https://[^\s\x1b]+", text):
		url = match[0]
		parsed = urlsplit(url)
		if engine == "codex" and parsed.netloc in ("auth.openai.com", "chatgpt.com") and (code := CODE.search(text)):
			return url, code[0]
		if engine == "claude" and parsed.netloc in ("claude.ai", "console.anthropic.com", "platform.claude.com"):
			return url, ""
	return "", ""


def register(pool: Pool, account: Account, file: Path = FILE) -> None:
	""" Preserve manual entries and the implicit default, adding only after a successful login. """
	if not account.config or any(row.name == account.name for row in pool.accounts):
		raise ValueError("Duplicate account")

	before = file.read_text(encoding="utf-8") if file.exists() else ""
	entries = msgspec.toml.decode(before, type=AccountsFile).account
	if any(row.name == account.name for row in entries):
		raise ValueError("Duplicate account")
	if not entries:
		before += f'\n[[account]]\nname = "{DEFAULT}"\n'

	added = {"name": account.name, "engine": account.engine, "config": account.config.as_posix()}
	if account.reviewer:
		added["reviewer"] = account.reviewer
	text = before + "\n[[account]]\n" + "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in added.items())
	msgspec.toml.decode(text, type=AccountsFile)
	temp = file.with_suffix(f".{uuid.uuid4().hex}.tmp")
	temp.write_text(text, encoding="utf-8")
	temp.replace(file)
	pool.accounts.append(account)


async def warm_catalog(account: Account) -> None:
	""" Ask Codex to populate the plan catalog immediately after sign-in, without creating a conversation. """
	async def ignore(_agent: Engine[protocol.Message], _event: Told) -> None:
		pass

	probe = CodexProcess("catalog", "", account, "", ignore)
	try:
		async with asyncio.timeout(15):
			await probe.initialize()
			await probe.call("model/list", {})
	except (TimeoutError, OSError):
		pass
	finally:
		await probe.close()


class SignIns:
	""" One login at a time per machine. A code can only be submitted to the matching pending Claude login. """

	def __init__(self) -> None:
		self.task: asyncio.Task[None] | None = None
		self.pending = ""
		self.process: asyncio.subprocess.Process | None = None

	async def handle(self, request: to_runner.SignIn, pool: Pool, notify: Notify) -> None:
		if request.code:
			valid = re.fullmatch(r"[!-~]{1,2048}", request.code)
			if self.pending == request.request and self.process and self.process.stdin and valid:
				self.process.stdin.write((request.code + "\n").encode())
				self.pending = ""
			return
		if self.task and not self.task.done():
			await notify(to_hub.SignInStatus(request=request.request, status="busy"))
			return
		self.task = asyncio.create_task(self.login(request, pool, notify))

	async def login(self, request: to_runner.SignIn, pool: Pool, notify: Notify) -> None:
		status = "failed"
		try:
			async with asyncio.timeout(LOGIN_S):
				if await self.authenticate(request, pool, notify):
					await notify(account_list(pool))
					status = "done"
		except (OSError, ValueError, TimeoutError, msgspec.DecodeError):
			pass
		finally:
			if self.process and self.process.returncode is None:
				self.process.kill()
				await self.process.wait()
			self.process, self.pending = None, ""
		await notify(to_hub.SignInStatus(request=request.request, status=status))

	async def authenticate(self, request: to_runner.SignIn, pool: Pool, notify: Notify) -> bool:
		name, engine = request.name, request.engine
		if engine not in ("codex", "claude") or not NAME.fullmatch(name) or name != name.strip():
			return False
		if any(account.name == name for account in pool.accounts):
			return False

		home = FILE.parent / "logins" / uuid.uuid4().hex
		home.mkdir(mode=0o700, parents=True)
		account = Account(name, home, engine=engine)
		env = environment()
		for key in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY"):
			env.pop(key, None)
		env["CODEX_HOME" if engine == "codex" else "CLAUDE_CONFIG_DIR"] = str(home)
		args = ["login", "--device-auth"] if engine == "codex" else ["auth", "login", "--claudeai"]
		self.process = process = await asyncio.create_subprocess_exec(
			shutil.which(engine) or engine, *args, cwd=home, env=env, creationflags=NO_WINDOW,
			stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
		)

		await self.send_challenge(process, request, notify)
		if await process.wait():
			return False
		if account.engine == "codex" and not offered_models(account):
			await warm_catalog(account)
		account.share_config()
		register(pool, account)
		return True

	async def send_challenge(self, process: asyncio.subprocess.Process, request: to_runner.SignIn, notify: Notify) -> None:
		engine = request.engine
		assert process.stdout
		output, sent = "", False
		while data := await process.stdout.readline():
			if sent:
				continue
			output = (output + data.decode(errors="replace"))[-16384:]
			url, code = challenge(output, engine)
			if url:
				self.pending = request.request if engine == "claude" else ""
				await notify(to_hub.SignInStatus(request=request.request, status="waiting", url=url, code=code))
				sent = True

