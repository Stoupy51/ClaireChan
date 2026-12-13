""" Start a Codex sister in the project chosen by the parent and return its report to that conversation. """
import concurrent.futures
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal

from clairechan.claude_code import Choice, is_claude
from clairechan.conversations.registry import Conversation

if TYPE_CHECKING:
	from clairechan.app.core import Core


class Sisters(QObject):
	requested = Signal(str, object, object)

	def __init__(self, core: Core) -> None:
		super().__init__(core)
		self.core = core
		self.requested.connect(self.start_sister)
		self.waiting_sisters: set[str] = set()
		self.reports: dict[str, list[str]] = {}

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

	def request_sister(self, parent: str, arguments: Mapping[str, object]) -> str:
		""" Called by the MCP server thread. Session and registry changes run on the Qt thread. """
		result: concurrent.futures.Future[str] = concurrent.futures.Future()
		self.requested.emit(parent, arguments, result)
		return result.result(30)

	def start_sister(self, parent: str, arguments: Mapping[str, object], result: concurrent.futures.Future[str]) -> None:
		try:
			result.set_result(self.launch_sister(parent, arguments))
		except (OSError, ValueError, RuntimeError) as error:
			result.set_exception(ValueError(str(error)))

	def launch_sister(self, parent: str, arguments: Mapping[str, object]) -> str:
		""" A headless Codex conversation with the child's tool set, without changing focus or the preferred account. """
		if parent not in self.core.sessions or not any(a.engine == "codex" for a in self.core.pool.accounts):
			raise ValueError("Add a ChatGPT account on this PC and use a live parent session")

		folder = Path(str(arguments.get("folder") or ""))
		brief, title = str(arguments.get("brief") or "").strip(), str(arguments.get("name") or "").strip()
		model, effort = str(arguments.get("model") or ""), str(arguments.get("effort") or "")
		choice = Choice.offered(model, effort, "auto_review")
		if not folder.is_absolute() or not folder.is_dir() or not brief or not title:
			raise ValueError("Supply the name, brief and absolute path of an existing project")
		if choice.model != model or is_claude(model) or choice.effort != effort:
			raise ValueError("Invalid Codex model or effort")

		child = self.core.registry.adopt(str(uuid.uuid4()), title, "", str(folder.resolve()))
		child.parent = parent
		child.account = self.core.pool.choose(self.core.pool.preferred, engines=("codex",)).name
		child.model, child.effort, child.reviewer = model, effort, choice.reviewer
		self.core.registry.save()
		self.waiting_sisters.add(child.id)
		if self.core.hub:
			self.core.hub.expect(child, brief, "child")
		self.core.session_of(child).send(brief)
		return f"Started Codex sister {child.title} ({child.id}). Wait for its report before editing the same files."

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

