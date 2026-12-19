""" Start a Codex sister in the project chosen by the parent and return its report to that conversation. """
import time
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from clairechan.claude_code import Choice, is_claude
from clairechan.conversations import usage_log
from clairechan.conversations.registry import Conversation
from clairechan.engines.engine import Told
from clairechan.hub_protocol import to_hub

if TYPE_CHECKING:
	from clairechan.app.core import Core


class Sisters:
	def __init__(self, core: Core) -> None:
		self.core = core
		self.waiting_sisters: set[str] = set()
		self.reports: dict[str, list[str]] = {}
		self.tools: dict[str, tuple[int, str]] = {}

	def resolve(self, arguments: dict[str, object]) -> dict[str, object]:
		""" An explicit provider without a matching default uses its own model. """
		default = self.core.listener.config.agent_model
		model = str(arguments.get("model") or default)
		engine = "claude" if is_claude(model) else "codex"
		if arguments.get("engine", engine) != engine:
			if arguments.get("model"):
				raise ValueError("The model belongs to the other provider")
			return arguments
		return arguments | {"engine": engine, "model": model}

	def launch_sister(self, parent: str, arguments: Mapping[str, object]) -> str:
		""" A headless Codex conversation with the child's tool set, without changing focus or the preferred account. """
		if parent not in self.core.sessions or not any(a.engine == "codex" for a in self.core.pool.accounts):
			raise ValueError("Add a ChatGPT account on this PC and use a live parent session")

		folder = Path(str(arguments.get("folder") or ""))
		brief, title = str(arguments.get("brief") or "").strip(), str(arguments.get("name") or "").strip()
		account = self.core.pool.choose(self.core.pool.preferred, engines=("codex",))
		model = account.sister_model(str(arguments.get("model") or ""))
		effort = str(arguments.get("effort") or "")
		choice = Choice.offered(model, effort, "auto_review", autocompact=int(str(arguments.get("context") or 0)))

		if not folder.is_absolute() or not folder.is_dir() or not brief or not title:
			raise ValueError("Supply the name, brief and absolute path of an existing project")
		if choice.model != model or is_claude(model) or choice.effort != effort:
			raise ValueError("Invalid Codex model or effort")
		if arguments.get("advisor"):
			raise ValueError("A Codex session takes no advisor")

		child = self.core.registry.adopt(str(uuid.uuid4()), title, "", str(folder.resolve()))
		child.parent = parent
		child.account = account.name
		child.choice = choice
		self.core.registry.save()
		self.waiting_sisters.add(child.id)
		if self.core.hub:
			self.core.hub.expect(child, brief, "child")
		self.core.session_of(child).send(brief)
		return (
			f"Started Codex sister {child.title} ({child.id}) on {model or 'account default'}. "
			"Wait for its report before editing the same files."
		)

	def observe(self, child: Conversation, told: Told) -> None:
		if isinstance(told, to_hub.Tool):
			count, _ = self.tools.get(child.id, (0, ""))
			self.tools[child.id] = (count + 1, told.tool)
		elif isinstance(told, to_hub.Usage):
			self.log_usage(child, told)
			if self.core.hub:
				self.core.hub.tell_agent_usage()

	@staticmethod
	def log_usage(child: Conversation, turn: to_hub.Usage) -> None:
		by_agent = {row["agent"]: row for row in usage_log.last_lines()}
		agent = child.session
		if agent in by_agent and by_agent[agent]["model"] != turn.model:
			agent = f"{agent}:{turn.model}"
		previous = by_agent.get(agent, {})
		usage_log.append(usage_log.USAGE_LOG, {
			"agent": agent, "description": child.title, "session": child.session, "model": turn.model,
			"turns": previous.get("turns", 0) + 1, "peak_context": max(previous.get("peak_context", 0), turn.context),
			"input_tokens": previous.get("input_tokens", 0) + turn.input,
			"output_tokens": previous.get("output_tokens", 0) + turn.output,
			"cache_read_input_tokens": previous.get("cache_read_input_tokens", 0) + turn.cache_read,
			"cache_creation_input_tokens": previous.get("cache_creation_input_tokens", 0) + turn.cache_write,
		})

	def progress(self, parent: str) -> str:
		lines: list[str] = []
		for child in self.core.registry.conversations:
			if child.parent != parent:
				continue
			live = self.core.sessions.get(child.id)
			status = "running" if live and live.occupied else "finished"
			count, last = self.tools.get(child.id, (0, ""))
			age = f", {int(time.monotonic() - live.started_at)} s" if live and live.occupied else ""
			detail = f", {count} tool calls, last: {last}" if last else ""
			lines.append(f"{child.title} ({child.model}): {status}{age}{detail}")
		return "\n".join(lines)

	def finish_sister(self, child: Conversation, text: str) -> None:
		self.waiting_sisters.discard(child.id)
		if self.core.registry.get(child.parent):
			report = f"Sister session {child.title} ({child.id}) ended. Review its report and the working tree.\n{text[:12000]}"
			self.reports.setdefault(child.parent, []).append(report)
			self.deliver_reports(child.parent)

	def deliver_reports(self, parent: str) -> None:
		if not self.reports.get(parent) or not (conversation := self.core.registry.get(parent)):
			return
		if (live := self.core.sessions.get(parent)) and live.occupied:
			return
		report = "\n".join(self.reports.pop(parent))
		if self.core.hub:
			self.core.hub.expect(conversation, report, "child")
		self.core.session_of(conversation).send(report)

