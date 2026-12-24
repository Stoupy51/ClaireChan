""" Her background agents and sister sessions: how far they are, starting one, and what they used. """
# Imports
from clairechan.claude_code import EFFORTS, REPORTS
from clairechan.face.actions.agents import service as agents
from clairechan.face.actions.agents.children import CHILDREN
from clairechan.face.actions.base import Action, Group, Parameter
from clairechan.i18n import tr

# Constants
GROUP: Group = Group("agents", "Agents and sister sessions")
ACTIONS: list[Action] = [
	Action(
		name="agent_progress",
		description="Where the background agents of this session stand: task, running time, tool calls and the last one.",
		phrases=r"(?:il |elle )?(?:en est|est en) où(?: là)?|où en (?:est|sont)(?: l'agent| les agents| le travail)?"
		r"|(?:agent )?progress|how(?:'s| is) the agent(?: doing)?",
		run=lambda args: agents.progress(args.get("session"), args.get("sisters") or ""),
		threaded=True,
	),
	Action(
		name="child_session",
		description=(
			"Starts a sister session in the same project folder. Use engine=codex for ChatGPT or claude for Claude Code, "
			"for a long job instead of a subagent. The brief must hold the rules a subagent brief holds and the path of a rapport.md "
			f"the session writes when done, in the format of {REPORTS}, outside any git repository. "
			"The user is told when it has finished. Never run claude stop on it. "
			"From a sister session, start one only when the user asks for it, and wait for its rapport.md: you are not told its end."
		),
		run=lambda arguments: CHILDREN.start(
			arguments["name"] or "", arguments["brief"] or "", arguments["folder"] or "",
			arguments.get("model") or "", arguments.get("effort") or "", int(arguments.get("context") or 0),
			wake=arguments.get("wake") == "true", account=arguments.get("account") or "",
		),
		parameters={
			"name": Parameter("Short name of the session, shown in the user's list.", required=True),
			"brief": Parameter("What the session must do, with the rules and the report path.", required=True),
			"folder": Parameter("Project folder the session works in.", required=True),
			"engine": Parameter("Defaults to the selected model's provider.", choices=("claude", "codex")),
			"model": Parameter(
				"Use astra for spoken Astra or GPT-6 Astra to pick the latest available Astra. "
				"Use exact IDs for explicit versions, including gpt-6-astra for the original. Defaults to Agent model when compatible."
			),
			"effort": Parameter("The user's default when left out.", choices=EFFORTS),
			"wake": Parameter(
				"False by default: the user is told its end from its report, and you learn it at your next turn at no cost. "
				"True only when you must act on its result as soon as it ends.",
				choices=("true", "false"),
			),
			"context": Parameter(
				"Tokens before compaction. Defaults to 400000 for Claude and the account setting or 120000 for Codex. "
				"Use 1000000 only for a very long job such as a big refactor. Ask first when in doubt.",
				kind="number",
			),
		},
		child=True,
		threaded=True,
	),
	Action(
		name="tell_assistant",
		description="For a sister session only: writes to the assistant the user talks to, who reads it as a turn of their own. "
		"Use it when asked to send them a message, never SendMessage, whose names do not tell which session is theirs.",
		run=lambda arguments: tell_assistant(arguments["name"] or "", arguments["message"] or ""),
		parameters={
			"name": Parameter("The short name of your session.", required=True),
			"message": Parameter("All they need to act, as they have not read your conversation.", required=True),
		},
		child=True,
	),
	Action(
		name="agent_usage",
		description="What the background agents and the sister sessions used over a period, in all and by model or by conversation: "
		"turns, largest context, tokens read from the cache, written to it, uncached and output.",
		phrases=r"(?:(?:usage|consommation|coûts?) (?:des |de l')?agen(?:ts?|ces?)|agents? (?:usage|costs?))"
		r"(?: (?:sur|depuis|pendant|over|in|for) (?P<period>.+))?",
		run=lambda arguments: agents.usage(
			agents.period_days(arguments.get("period") or arguments.get("days") or ""),
			by_conversation=arguments.get("by") == "conversation",
		),
		parameters={
			"days": Parameter("How many days back, 1 by default: 3, 7 for a week, 30 for a month.", kind="number"),
			"by": Parameter("What the usage is split by, model by default.", choices=("model", "conversation")),
		},
	),
]


# Functions
def tell_assistant(name: str, message: str) -> str:
	""" Has the conversation her voice talks to read what a sister session writes, told it is not the user who speaks. """
	CHILDREN.written.emit(tr(
		f"The sister session {name} writes to you, it is not the user: {message}",
		f"La session sœur {name} t'écrit, ce n'est pas l'utilisateur : {message}",
	))
	return tr("Sent.", "Envoyé.")

