""" Resolve desktop conversations to engines and relay their events to the avatar, voice and hub. """
import logging
from typing import TYPE_CHECKING

from clairechan.app.sessions.session import Session
from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import hooks as claude_hooks, stream, transcripts
from clairechan.conversations.accounts import Account
from clairechan.conversations.registry import Conversation
from clairechan.engines.codex_process import CodexProcess
from clairechan.engines.engine import Engine, Told
from clairechan.hub_protocol import to_hub

if TYPE_CHECKING:
	from clairechan.app.core import Core

LOG = logging.getLogger("clairechan")


def account_for(core: Core, conversation: Conversation) -> Account:
	""" A sister stays on Codex. Ordinary conversations can change accounts at their limits. """
	if conversation.parent:
		if not any(entry.engine == "codex" for entry in core.pool.accounts):
			raise ValueError("This sister needs a ChatGPT account")
		return core.pool.choose(conversation.account, engines=("codex",))
	if conversation.session:
		return core.pool.choose(conversation.account)
	return core.pool.for_model(core.pool.preferred or conversation.account, conversation.model)


def session_of(core: Core, conversation: Conversation) -> Session:
	""" The conversation's Claude Code, started on the account the pool chooses when it does not run. """
	live = core.sessions.get(conversation.id)
	# A model or effort picked on the hub since it started applies once it runs nothing
	if live and (live.occupied or (live.choice == conversation.choice and live.account.name == conversation.account)):
		return live
	if live:
		core.drop(live)

	account = account_for(core, conversation)
	if account.name != conversation.account:
		move(core, conversation, account)

	url = core.tools.urls["child"] if conversation.parent else core.tools.for_session(conversation.id)
	engine = StreamSession if core.engine.terminal and account.engine == "codex" else core.engine
	session = engine(conversation, account, core.hooks.url, url, core.listener.config)
	session.hub_listens = core.hub is not None
	session.happened.connect(core.on_happened)
	session.stopped.connect(core.on_stopped)
	session.stuck.connect(core.on_stuck)
	core.sessions[conversation.id] = session
	return session


def move(core: Core, conversation: Conversation, account: Account) -> None:
	""" Has the conversation go on with another account, its transcript copied to that account's folder. """
	LOG.info("Conversation %s moves from the account %s to %s", conversation.id[:8], conversation.account, account.name)
	if conversation.session:
		previous = core.pool.find(conversation.account)
		if previous.engine == account.engine == "claude":
			transcripts.carry(conversation.session, previous.projects, account.projects)
		else:
			conversation.session = ""
	conversation.account = account.name
	core.registry.save()
	# One without a session yet is told with its first hook, once the hub adopted it
	if core.hub and conversation.session:
		core.hub.on_session(conversation)


def on_told(core: Core, engine: Engine[stream.Event] | CodexProcess, told: Told) -> None:
	""" Hands what an engine told on the loop to its session, unless a restart or another account replaced it since. """
	session = core.sessions.get(engine.conversation)
	if not isinstance(session, StreamSession) or session.process is not engine:
		return
	if isinstance(engine, CodexProcess):
		if isinstance(told, to_hub.Session):
			session.model = engine.model
			session.conversation.session = told.session
			core.registry.save()
			if core.hub:
				core.hub.tell_accounts()
		if event := desktop_event(engine, told):
			core.on_hook(engine.conversation, event)
			if isinstance(event, claude_hooks.Stop):
				told = to_hub.Reply(text=event.text)
		if isinstance(told, to_hub.Prompt):
			return
	session.on_told(told)


def desktop_event(engine: CodexProcess, told: Told) -> claude_hooks.Event | None:
	""" Drive the same turn, avatar and voice events for a Codex session, without a Claude transcript. """
	fields = {"session_id": engine.session, "transcript_path": "", "cwd": str(engine.cwd)}
	match told:
		case to_hub.Prompt(text=text):
			return claude_hooks.UserPromptSubmit(prompt=text, **fields)
		case to_hub.Tool(tool=tool, input=data):
			return claude_hooks.PreToolUse(tool_name=tool, tool_input=dict(data), **fields)
		case to_hub.Reply(text=text):
			reply, marker, speech = text.rstrip().rpartition("<spoken-ja>")
			if marker and reply.strip() and speech.endswith("</spoken-ja>"):
				spoken = speech.removesuffix("</spoken-ja>").strip()
				return claude_hooks.Stop(last_assistant_message=reply.rstrip(), spoken=spoken, **fields)
			return claude_hooks.Stop(last_assistant_message=text, **fields)
		case to_hub.Failed(text=text):
			return claude_hooks.StopFailure(error=text, **fields)
		case _:
			return None

