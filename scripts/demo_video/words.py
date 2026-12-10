""" The words of the demo video. """
# Imports
from screenplay import Chapter, Words

from clairechan.face.assistant import FILLERS

# Constants
FIXED: str = "Fixed: an export without a file name crashed it. The 128 tests pass, and it's pushed."
TRANSLATED: str = "The docs are in French: all 14 pages, in docs/fr."
ENGLISH: Words = Words(
	language="en",
	tagline="Talk to Claude Code. It does the work.",
	promise="On your PC and your phone, while you do something else.",
	outro="Runs on your Claude subscription.",
	you="You",
	held="Ctrl + push to talk",
	chapters=(
		Chapter(
			title="Say it.\nClaude Code does it.",
			subtitle="Files, tests, git: real work on your PC,\nits permissions answered out loud.",
		),
		Chapter(
			title="Hand it off.\nKeep doing yours.",
			subtitle="Long jobs go to agents and other conversations.\nShe tells you as each one ends.",
		),
		Chapter(
			title="Follow it all\nfrom your phone.",
			subtitle="Every conversation, live. Answer her there,\nand your server takes over while the PC is off.",
		),
		Chapter(
			title="See what\nit costs you.",
			subtitle="Your plan's limits, and every turn's tokens\nby day, model and conversation.",
		),
		Chapter(
			title="It learns\nhow you work.",
			subtitle="Each night, the dream reads what your sessions did\nand proposes memory, rules and skills. You decide.",
		),
		Chapter(
			title="Your voice,\neverywhere.",
			subtitle="Dictate into any app, in any language.\nTimers and meeting transcripts run at once.",
		),
		Chapter(
			title="Make her yours.",
			subtitle="Name, skin, voice and chimes are folders\nanyone can drop in, picked from her menu.",
		),
	),
	fix="Hey Claire, the export button crashes. Fix it and push, over.",
	push="Push the fix to GitHub",
	yes="Yes.",
	fixed=FIXED,
	translate="Hey Claire, translate the docs to French in the background, over.",
	translating="Translate the docs to French",
	translated=TRANSLATED,
	trip="Plan of the trip to Japan",
	trip_done="Your 9-day plan is in trip.md, from Tokyo to Kyoto.",
	usage="Hey Claire, my usage.",
	proposals="Hey Claire, show me the proposals.",
	proposed=(
		"Proposal 1: memory: this project's tests run with `uv run pytest -x`.\n\n"
		"Proposal 2: rule: never commit or push unless I ask.\n\n"
		"Proposal 3: skill: check a UI change on a screenshot before saying it works."
	),
	apply="Hey Claire, apply proposal 2.",
	applied="Proposal 2 is in the memory.",
	dictation="J'ai dix minutes de retard, commencez sans moi !",
	dictation_language="fr",
	timer="Hey Claire, set a timer for 10 minutes.",
	timer_set="10 min timer started.",
	meeting="Hey Claire, transcribe the meeting.",
	meeting_started="Transcribing the PC's sound and your microphone into "
	r"C:\Users\you\Documents\Transcriptions\Meeting_2026-12-10_14-32.txt.",
	spoken={
		FIXED: "直したよ!テストも全部通って、プッシュもしたよ。",
		TRANSLATED: "ドキュメント、14ページ全部フランス語にしたよ!",
		"I need your OK: say yes or no.": "これ、やってもいい?",
		FILLERS[2][0]: "オッケー、裏で進めておくね!",
		"Plan of the trip to Japan is done.": "日本旅行のプラン、できたよ!",
	},
)

