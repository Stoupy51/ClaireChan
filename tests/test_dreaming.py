""" Her night while the dream runs, and the morning when the user keeps or drops what it proposed, on a real memory. """
# Imports
from pathlib import Path

from test_dream import TESTS_MEMORY, committed, memory, propose
from waiting import eventually

from clairechan.face import dreaming
from clairechan.face.actions import find
from clairechan.face.actions.agents.ending import Ending
from clairechan.face.actions.dream import proposals
from clairechan.face.assistant import Assistant
from clairechan.face.bubble.choices import Keeping
from clairechan.face.dreaming.morning import Kept
from clairechan.face.dreaming.night import Night

__all__ = ["committed", "memory"]


# Functions
def dream_ending(*, failed: bool = False) -> Ending:
	return Ending(name="Rêve", id="d1", asked="", status="", to_do=(), decisions=(), failed=failed, quiet=False, wake=True, dream=True)


def test_she_sleeps_while_the_dream_runs_and_keeps_to_her_pill_after(assistant: Assistant) -> None:
	dreams = dreaming.Dreams(assistant)
	dreams.on_started()
	dreams.fall_asleep()
	assert assistant.avatar.expression == "idle_blink"
	assert isinstance(assistant.avatar.scene, Night)

	assistant.leave()
	assert assistant.pill.isVisible()


def test_the_morning_asks_to_keep_the_proposals_and_keep_applies_them(assistant: Assistant, memory: Path) -> None:
	find("dream_digest").run({})
	propose("Remember how to run the tests", TESTS_MEMORY)
	dreams = dreaming.Dreams(assistant)
	applied: list[tuple[str, str]] = []

	def keep_outcome(shown: str, outcome: str) -> None:
		applied.append((shown, outcome))

	dreams.decided.connect(keep_outcome)
	dreams.on_started()
	dreams.on_ended(dream_ending())
	eventually(lambda: "Remember how to run the tests" in assistant.avatar.bubble.text, "her morning")
	assert not assistant.presence.dreaming
	keep, drop = assistant.avatar.bubble.choices
	assert isinstance(keep.picked, Keeping) and keep.picked.kept
	assert isinstance(drop.picked, Keeping) and not drop.picked.kept

	dreams.decide(keep.picked)
	assert isinstance(assistant.avatar.scene, Kept)
	eventually(lambda: applied, "the proposals to be applied")
	assert (memory / "tests.md").is_file()
	assert not proposals.pending()
	# Her conversation learns it with its next turn, no model having run for the button
	assert len(assistant.turn.notes) == 1 and "1" in assistant.turn.notes[0]


def test_a_dream_that_ends_while_she_is_asked_something_waits_for_her_to_be_free(assistant: Assistant) -> None:
	dreams = dreaming.Dreams(assistant)
	assistant.presence.listening = True
	dreams.on_dawn({1: "Remember the cache"})
	assert "Remember the cache" not in assistant.avatar.bubble.text

	assistant.presence.listening = False
	assistant.free.emit()
	assert "Remember the cache" in assistant.avatar.bubble.text

