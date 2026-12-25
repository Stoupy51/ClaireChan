""" What a machine does to one of its sister sessions when the hub asks, the same on the PC and on a runner.
Each function blocks for seconds, on a thread of its caller's, and raises `RefusedError` with what the user is told. """
# Imports
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from clairechan.claude_code import Choice, attached, background, environment, is_claude, run, terminal, transcripts, trust
from clairechan.conversations import accounts
from clairechan.conversations.registry import folder_of
from clairechan.hub_protocol import sister_asks, to_runner
from clairechan.hub_protocol.sisters import CHILD_PREFIX, Made, job_of, keep_made, made
from clairechan.i18n import tr

# Constants
CHANGING: threading.RLock = threading.RLock()
""" Held while a sister session restarts or is typed into: no watch reads a restart, and two terminals would mix their words. """


# Classes
class RefusedError(Exception):
	""" A sister session did not take what was asked of it: what the user is told. """


@dataclass(frozen=True)
class Listed:
	""" A background session as `claude agents` lists it, with the folder of the account that lists it. """
	config: Path | None
	name: str
	waiting: bool
	""" Whether it waits for a permission. """
	awake: bool
	shell: bool = False
	""" Whether a command it left in the background still runs, its turn ended or not. """


# Functions
def listed(pool: accounts.Pool, *, ended: bool = False) -> dict[str, Listed]:
	""" Every background session of the default login and of each Claude account's folder, by id: those that have a process,
	and the others too when `ended`. """
	rows_of = background.sessions if ended else background.live
	return {
		child_id: Listed(config, row.name or child_id, row.status == "waiting", background.awake(row), row.status == "shell")
		for config in pool.configs for child_id, row in rows_of(config).items()
	}


def tell(child_id: str, text: str, pool: accounts.Pool) -> Listed:
	""" Types the user's message into the sister session, which starts it again when its process ended, and gives what it was. """
	with CHANGING:
		child = listed(pool, ended=True).get(child_id)
		if child and child_id not in listed(pool) and child_id in background.jobs(child.config):
			background.change_flags(child_id, environment(child.config), Choice(), sister_asks.settings())
		# Enter would answer the permission dialog of a session that waits for one
		if child and not child.waiting and attached.type_into(child_id, text, child.config):
			return child
	raise RefusedError(tr(
		"Your message did not reach the sister session: it waits for a permission, or its terminal did not open.",
		"Ton message n'a pas atteint la session sœur : elle attend une permission, ou son terminal ne s'est pas ouvert.",
	))


def press(child_id: str, key: str, pool: accounts.Pool) -> None:
	""" Presses a key in the terminal of a sister session at work, which one at rest has no use for.
	`terminal.ESCAPE` stops its turn, in the dialog it waits in too, and `terminal.BACKGROUND` has the commands its turn waits for
	go on in the background. """
	with CHANGING:
		child = listed(pool).get(child_id)
		if not child or not child.awake:
			return
		ready = terminal.asks if child.waiting else terminal.takes_input
		if (child.waiting and key != terminal.ESCAPE) or not attached.press(child_id, key, child.config, ready):
			raise RefusedError(tr(
				"The sister session did not take it: it waits for a permission, or its terminal did not open.",
				"La session sœur ne l'a pas pris : elle attend une permission, ou son terminal ne s'est pas ouvert.",
			))


def answer(child_id: str, request: str, pool: accounts.Pool, *, allowed: bool, answers: dict[str, str] | None) -> None:
	""" Gives the user's answer to a request the sister session waits on, only while it still waits on that one. """
	with CHANGING:
		live = ((config, background.live(config).get(child_id)) for config in pool.configs)
		config, row = next(((config, row) for config, row in live if row), (None, background.Row("done")))
		if sister_asks.settle(row.session_id, request, allowed=allowed, answers=answers):
			return
		if row.status != "waiting" or (asked := sister_asks.asked_in(row, background.dialog(child_id, config))).request != request:
			raise RefusedError(tr(
				"The sister session does not wait on this request any more.", "La session sœur n'attend plus cette demande.",
			))

		words = sister_asks.in_words(asked.tool, allowed=allowed, answers=answers)
		if not words:
			taken = attached.press(child_id, "1", config, terminal.offers_yes)
		else:
			taken = attached.press(child_id, terminal.ESCAPE, config, terminal.asks) and attached.type_into(child_id, words, config)
		if not taken:
			raise RefusedError(tr(
				"The sister session did not take your answer: give it in its terminal.",
				"La session sœur n'a pas pris ta réponse : donne-la dans son terminal.",
			))


def restart(child_id: str, choice: Choice, pool: accounts.Pool) -> Listed:
	""" Restarts the sister session on its conversation with the choice, which a running one never takes, has it go on,
	and gives what it was. """
	with CHANGING:
		child = listed(pool, ended=True).get(child_id)
		# A restart would drop the permission request it waits on
		if not child or child.waiting:
			raise RefusedError(tr(
				"The sister session did not take its new settings: it waits for a permission, or it is gone.",
				"La session sœur n'a pas pris ses nouveaux réglages : elle attend une permission, ou elle n'existe plus.",
			))

		env = environment(child.config)
		background.change_flags(child_id, env, choice, sister_asks.settings())
		if run("respawn", child_id, env=env).returncode:
			raise RefusedError(tr("The sister session did not restart.", "La session sœur n'a pas redémarré."))
		go_on(child_id, child)
	return child


def move(child_id: str, name: str, pool: accounts.Pool, choice: Choice) -> tuple[str, Listed]:
	""" Has the sister session go on with the Claude account called `name`, and gives its id there and what it was.
	It is stopped where it runs, its transcript carried, and started again there with the options it had and the choice. """
	with CHANGING:
		child = listed(pool, ended=True).get(child_id)
		account = next((each for each in pool.accounts if each.name == name and each.engine == "claude"), None)
		if not child or child.waiting or not account:
			raise RefusedError(tr(
				"The sister session did not change account: it waits for a permission, or its machine has no such Claude account.",
				"La session sœur n'a pas changé de compte : elle attend une permission, ou sa machine n'a pas ce compte Claude.",
			))
		if child.config == account.config:
			return child_id, child

		env = environment(child.config)
		background.change_flags(child_id, env, choice, sister_asks.settings())
		job, flags = background.jobs(child.config)[child_id], background.flags_of(child_id, env)
		session = (background.live(child.config).get(child_id) or job).session_id
		for command in ("stop", "rm"):
			run(command, child_id, env=env)
		if background.job_file(child_id, env).exists():
			raise RefusedError(tr("The sister session did not stop.", "La session sœur ne s'est pas arrêtée."))

		before = made().get(child_id)
		lines = before.lines if before and before.session == session else 0
		entry = Made(before.conversation if before else CHILD_PREFIX + child_id, session, lines)
		claude = (each for each in pool.accounts if each.engine == "claude" and each.config == child.config)
		source = next(claude, accounts.Account(accounts.DEFAULT))
		transcripts.carry(session, source.projects, account.projects)
		try:
			moved = resumed(session, flags, job.cwd, account)
		except RefusedError:
			keep_made(resumed(session, flags, job.cwd, source), entry)
			raise
		keep_made(moved, entry)
		go_on(moved, Listed(account.config, child.name, waiting=False, awake=child.awake))
	return moved, child


def go_on(child_id: str, child: Listed) -> None:
	""" Tells a sister session that was at work, started again since, to take up what it was doing. """
	told = tr(
		"You were restarted to change your settings: go on with what you were doing.",
		"Tu as été relancée pour changer tes réglages : reprends ce que tu faisais.",
	)
	if child.awake and not attached.type_into(child_id, told, child.config):
		raise RefusedError(tr(
			"The sister session restarted, but was not told to go on: write to it.",
			"La session sœur a redémarré, mais n'a pas été relancée : écris-lui.",
		))


def release(child_id: str, pool: accounts.Pool) -> None:
	""" Ends the process of a sister session at rest, for its machine to resume its session as one of its conversations. """
	with CHANGING:
		child = listed(pool).get(child_id)
		if child and (child.awake or child.shell):
			raise RefusedError(tr(
				"The sister session did not become a conversation: it still works, or a command it left in the background runs.",
				"La session sœur n'est pas devenue une conversation : elle travaille encore, ou une commande en arrière-plan tourne.",
			))
		if child and run("stop", child_id, env=environment(child.config)).returncode:
			raise RefusedError(tr("The sister session did not stop.", "La session sœur ne s'est pas arrêtée."))
		keep_made(child_id, None)


def start(conversation: to_runner.Listed, pool: accounts.Pool, options: Sequence[str]) -> str:
	""" Starts a sister session on the session of a conversation of this machine, with `options`, and gives its id:
	a conversation made one, or a sister session whose job is gone. Nothing else may hold that session.
	The hub keeps the history it has of a conversation: only what the transcript gains from now on follows it. """
	account = pool.find(conversation.account)
	if not conversation.session or account.engine != "claude":
		raise RefusedError(tr(
			"Only a conversation that ran a turn on a Claude account becomes a sister session.",
			"Seule une conversation qui a fait un tour sur un compte Claude devient une session sœur.",
		))

	with CHANGING:
		for each in pool.accounts:
			if each.engine == "claude":
				transcripts.carry(conversation.session, each.projects, account.projects)
		if not (paths := transcripts.sessions(conversation.session, account.projects)):
			raise RefusedError(tr("This machine does not hold the conversation.", "Cette machine n'a pas la conversation."))
		before = made().get(job_of(conversation.id))
		if conversation.child:
			lines = before.lines if before and before.session == conversation.session else 0
		else:
			with paths[0].open("rb") as file:
				lines = sum(1 for _ in file)

		# A job kept from when it was a sister session would start a copy of the session
		run("rm", conversation.session[:8], env=environment(account.config, account.token))
		choice = Choice.offered(conversation.model, conversation.effort)
		flags = ["-n", conversation.title or conversation.id, *options]
		flags += ["--model", choice.model] if choice.model and is_claude(choice.model) else []
		flags += ["--effort", choice.effort] if choice.effort else []
		child_id = resumed(conversation.session, flags, folder_of(conversation.cwd), account)
		keep_made(child_id, Made(conversation.id, conversation.session, lines))
	return child_id


def resumed(session: str, flags: Sequence[str], folder: str | Path, account: accounts.Account) -> str:
	""" Starts a background session on a session none runs, on the account, and gives its id. """
	trust.prepare(account.config)
	result = run("--bg", "--resume", session, *flags, cwd=folder, env=environment(account.config, account.token, folder))
	if child_id := background.started_id(result.stdout):
		return child_id
	failure = f"{result.stdout} {result.stderr}".strip()
	raise RefusedError(tr(f"The sister session did not start: {failure}", f"La session sœur n'a pas démarré : {failure}"))

