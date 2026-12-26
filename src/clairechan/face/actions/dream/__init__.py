""" The dream of the shared memory: started, its digest and proposals for the dream session, and the user's word on them. """
# Imports
from clairechan.claude_code import EFFORTS, MODELS
from clairechan.face.actions.base import Action, Group, Parameter
from clairechan.face.actions.dream import proposals, replay, service as dream

# Constants
GROUP: Group = Group("dream", "Dream of the shared memory")
ACTIONS: list[Action] = [
	Action(
		name="dream",
		description="Starts the dream: a sister session that reads what every session did since the last dream and proposes changes "
		r"to the shared memory, numbered in the rapport.md of %APPDATA%\ClaireChan\dream. Only if the user asks.",
		phrases=r"(?:lance|démarre|commence|start|run) (?:le |un |the |a )?(?:rêve|dream)",
		run=lambda arguments: dream.launch(
			arguments.get("model") or "", arguments.get("effort") or "high",
			arguments.get("readers") or "sonnet", arguments.get("readers_effort") or "high",
			account=arguments.get("account") or "",
		),
		parameters={
			"model": Parameter(f"{', '.join(MODELS)}, or a full Claude id. The user's default when left out."),
			"effort": Parameter("high when left out.", choices=EFFORTS),
			"readers": Parameter("Model of its reader agents, for this dream only. sonnet when left out.", choices=MODELS),
			"readers_effort": Parameter("Effort of its reader agents, for this dream only. high when left out.", choices=EFFORTS),
		},
		threaded=True,
	),
	Action(
		name="dream_digest",
		description="For the dream session only: writes the digest files of what the sessions did since the last dream, and answers "
		"with their paths, the size of MEMORY.md and the proposals the user refused before.",
		run=lambda _: dream.digest(),
		threaded=True,
		child=True,
	),
	Action(
		name="dream_done",
		description="For the dream session only, called last: the next dream starts where this one stopped reading the transcripts, "
		"and a repair session starts when problems are left open.",
		run=lambda arguments: dream.done(int(arguments["problems"] or 0)),
		parameters={
			"problems": Parameter("How many open problems of the report a change of code can settle.", kind="integer", required=True),
		},
		threaded=True,
		child=True,
	),
	Action(
		name="dream_replay",
		description="For the dream session only: replays at most 5 recorded past errors on a fresh Sonnet session, each without "
		"and with the memory that should prevent it, and answers per memory: works, ignored, or not reproduced. "
		"Takes minutes, and costs two sessions a case.",
		run=lambda _: replay.replay(),
		threaded=True,
		child=True,
	),
	Action(
		name="dream_propose",
		description="For the dream session only: records one change to the shared memory, CLAUDE.md, rules or skills, "
		"as a proposal the user accepts or refuses. A new file outside memory/ is also left in place, uncommitted.",
		run=lambda arguments: proposals.propose(
			arguments["summary"] or "", arguments["reason"] or "", arguments["sessions"] or "", arguments["files"] or "[]",
		),
		parameters={
			"summary": Parameter("The change in one line, as the user reads it first.", required=True),
			"reason": Parameter("Why it is worth making, and how often what calls for it was seen.", required=True),
			"sessions": Parameter("Ids of the sessions that show it, separated by commas.", required=True),
			"files": Parameter(
				'One {"path": "memory/name.md", "content": "its whole new text"} per file written, '
				'one {"path": "memory/name.md"} per file deleted. A path is in memory/, skills/, rules/ or CLAUDE.md.',
				kind="array", required=True,
			),
		},
		threaded=True,
		child=True,
	),
	Action(
		name="dream_review",
		description="Lists the proposals of the last dream that wait for the user's word, each with its number, reason and diff.",
		phrases=r"(?:(?:montre(?:-moi)?|affiche|liste|show(?: me)?|list) )?(?:les |the )?"
		r"(?:propositions(?: du rêve)?|(?:dream )?proposals)",
		run=lambda _: proposals.review(),
		threaded=True,
	),
	Action(
		name="dream_apply",
		description="Puts a proposal of the dream into the shared memory, and pushes it. Only when the user accepts that proposal.",
		phrases=r"(?:applique|accepte|apply|accept) (?:la |the )?(?:proposition|proposal) (?:numéro |number )?(?P<number>\d+)",
		run=lambda arguments: proposals.apply(arguments["number"] or "0"),
		parameters={"number": Parameter("Its number in dream_review.", kind="integer", required=True)},
		threaded=True,
	),
	Action(
		name="dream_reject",
		description="Refuses a proposal of the dream, with a reason the next dream reads. Only when the user refuses that proposal.",
		phrases=r"(?:refuse|rejette|reject) (?:la |the )?(?:proposition|proposal) (?:numéro |number )?(?P<number>\d+)"
		r"(?:\W+(?:parce que |parce qu'|car |because )?(?P<reason>.+))?",
		run=lambda arguments: proposals.reject(arguments["number"] or "0", arguments.get("reason") or ""),
		parameters={
			"number": Parameter("Its number in dream_review.", kind="integer", required=True),
			"reason": Parameter("Why the user refuses it, in their words."),
		},
		threaded=True,
	),
]

