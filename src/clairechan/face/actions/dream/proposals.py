""" The dream's proposals: recorded as commits on a branch of the memory, then applied or refused on the user's word. """
# Imports
import json
from pathlib import Path

import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.face.actions.dream.memory import REPO, STATE, git, read_state
from clairechan.i18n import tr
from clairechan.paths import APP_DATA

# Constants
PROPOSED: tuple[str, ...] = ("memory", "skills", "rules", "CLAUDE.md")
""" The parts of the repository a proposal may change. """
INDEX: str = "memory/MEMORY.md"
PROPOSALS: Path = APP_DATA / "dream_memory"
""" A worktree of `REPO` on the branch `dream`, where the proposals are written and committed. """
CONFLICT: str = "The memory changed before it was applied: make it again from the memory as it is now, if it still holds."
""" Why a proposal that does not apply was set aside, as the next dream reads it. """


# Functions
def propose(summary: str, reason: str, sessions: str, files: str) -> str:
	""" Commits a change on the branch of proposals, and leaves each new file outside `memory/` in place.

	Args:
		files: JSON list of a `path` from the root of the repository and its `content`, a file without content being deleted.
	"""
	changes: list[JsonDict] = json.loads(files)
	parts = [(PROPOSALS / part).resolve() for part in PROPOSED]
	if outside := [
		change["path"] for change in changes if not any((PROPOSALS / change["path"]).resolve().is_relative_to(part) for part in parts)
	]:
		return f"Refused: a proposal only changes files of {', '.join(PROPOSED)}, not {', '.join(outside)}."

	for change in changes:
		if change.get("content") is None:
			(PROPOSALS / change["path"]).unlink(missing_ok=True)
		else:
			content = change["content"] if change["path"] != INDEX else with_index_change(change["content"])
			write(PROPOSALS / change["path"], content)

	git(PROPOSALS, "add", "--all", ".")
	commit = git(PROPOSALS, "commit", "-m", f"{summary}\n\n{reason}\n\nSessions: {sessions}")
	if commit.returncode:
		git(PROPOSALS, "reset", "--hard")
		return f"Not recorded, git refused the commit: {commit.stdout}{commit.stderr}"

	for change in changes:
		target = REPO / change["path"]
		if change.get("content") is not None and not change["path"].startswith("memory/") and not target.exists():
			write(target, change["content"])
	return f"Proposal {len(proposals())} recorded."


def write(path: Path, content: str) -> None:
	""" Writes a file of the memory, a `.md` one ending with exactly two newlines. """
	path.parent.mkdir(parents=True, exist_ok=True)
	text = content.rstrip("\n") + "\n\n" if path.suffix == ".md" else content
	path.write_text(text, encoding="utf-8", newline="\n")


def with_index_change(content: str) -> str:
	""" The index of the proposals so far, changed only by the lines `content` adds to or takes from the one of `main`.

	The dream writes the index of `main` with its own change, which would otherwise take out the lines of its earlier proposals.
	"""
	main = git(PROPOSALS, "show", f"main:{INDEX}").stdout
	index = PROPOSALS / INDEX
	return changed_index(index.read_text(encoding="utf-8") if index.exists() else "", before=main, after=content)


def changed_index(index: str, before: str, after: str) -> str:
	""" `index` with the lines `after` adds to `before` and without those it takes out, each added one under the line it follows,
	after the lines of the list there that `after` does not hold.

	>>> changed_index("- a\\n- b\\n- t\\n", before="- a\\n- b\\n", after="- A\\n- b\\n")
	'- A\\n- b\\n- t\\n'
	>>> changed_index("", before="", after="# Index\\n\\n- a\\n")
	'# Index\\n\\n- a\\n'
	"""
	if index == before:
		return after
	old, new = before.splitlines(), after.splitlines()
	lines = [line for line in index.splitlines() if line in new or line not in old]
	for position, line in enumerate(new):
		if line in lines or line in old:
			continue
		anchor = next((above for above in reversed(new[:position]) if above.strip() and above in lines), None)
		at = lines.index(anchor) + 1 if anchor else 0
		while at < len(lines) and lines[at].startswith("- ") and lines[at] not in new:
			at += 1
		lines.insert(at, line)
	return "\n".join(lines) + "\n"


def summaries() -> dict[int, str]:
	""" The first line of each proposal waiting for the user's word, by its number. """
	return {number: git(REPO, "log", "-1", "--format=%s", commit).stdout.strip() for number, commit in pending().items()}


def review() -> str:
	""" The proposals waiting for the user's word, each with its number, its reason, its sessions and its diff. """
	shown = [
		f"{tr('Proposal', 'Proposition')} {number}: {git(REPO, 'show', '--format=%B', commit).stdout.strip()}"
		for number, commit in pending().items()
	]
	return "\n\n".join(shown) or tr("No proposal is waiting.", "Aucune proposition en attente.")


def apply(number: str) -> str:
	""" Carries a proposal onto the memory every session reads, or sets it aside when the memory changed under it. """
	if not (commit := pending().get(int(number))):
		return tr(f"No proposal {number} is waiting.", f"Aucune proposition {number} en attente.")
	# A change a session staged would be committed with the proposal, or thrown away by `reset --merge` on a conflict
	if git(REPO, "diff", "--cached", "--quiet").returncode:
		return tr(
			"A session is saving the memory right now: ask me again in a moment.",
			"Une session enregistre la mémoire en ce moment : redemande-moi dans un instant.",
		)
	remove_copies(commit)
	if not picked(commit):
		# Undoes the proposal's changes alone, keeping what sessions left uncommitted in the memory
		git(REPO, "reset", "--merge")
		set_aside(commit, CONFLICT)
		return tr(
			f"The memory changed since proposal {number} was made: I left it out, the next dream makes it again.",
			f"La mémoire a changé depuis la proposition {number} : je l'ai laissée de côté, le prochain rêve la refera.",
		)
	git(REPO, "push")
	return tr(f"Proposal {number} is in the memory.", f"La proposition {number} est dans la mémoire.")


def picked(commit: str) -> bool:
	""" Commits a proposal onto the memory, and says whether it could.
	A conflict on the index alone is no conflict: the index is made again from the lines this proposal changes,
	so that it never brings in those of another one. """
	index = git(REPO, "show", f"HEAD:{INDEX}").stdout
	picking = git(REPO, "cherry-pick", "--no-commit", commit)
	conflicts = git(REPO, "diff", "--name-only", "--diff-filter=U").stdout.split()
	changes_index = bool(git(REPO, "diff", "--name-only", f"{commit}^", commit, "--", INDEX).stdout.strip())
	if changes_index and (not picking.returncode or conflicts == [INDEX]):
		before, after = (git(REPO, "show", f"{revision}:{INDEX}").stdout for revision in (f"{commit}^", commit))
		write(REPO / INDEX, changed_index(index, before=before, after=after))
		git(REPO, "add", INDEX)
	elif picking.returncode:
		return False
	message = git(REPO, "log", "-1", "--format=%B", commit).stdout.strip()
	return not git(REPO, "commit", "--allow-empty", "-m", f"{message}\n\n(cherry picked from commit {commit})").returncode


def reject(number: str, reason: str) -> str:
	if not (commit := pending().get(int(number))):
		return tr(f"No proposal {number} is waiting.", f"Aucune proposition {number} en attente.")
	set_aside(commit, reason)
	return tr(
		f"Proposal {number} refused: the next dream knows why.",
		f"Proposition {number} refusée, le prochain rêve saura pourquoi.",
	)


def set_aside(commit: str, reason: str) -> None:
	""" Takes a proposal out of those waiting, and keeps why for the dreams to come. """
	remove_copies(commit)
	state = read_state()
	summary = git(REPO, "log", "-1", "--format=%s", commit).stdout.strip()
	state.setdefault("rejected", []).append({"commit": commit, "summary": summary, "reason": reason})
	with stp.super_open(STATE, "w") as file:
		file.write(json.dumps(state))


def remove_copies(commit: str) -> None:
	""" Takes away the files `propose` left in place for the user to read: the proposal brings them itself, or is set aside. """
	added = git(REPO, "diff-tree", "--no-commit-id", "--name-only", "--diff-filter=A", "-r", commit).stdout.split()
	for name in added:
		if not name.startswith("memory/") and git(REPO, "ls-files", "--error-unmatch", name).returncode:
			(REPO / name).unlink(missing_ok=True)


def pending() -> dict[int, str]:
	""" The commits of the proposals neither applied nor set aside, by their number. """
	# `cherry-pick -x` wrote the commit of an applied proposal in the message of its copy on `main`
	applied = git(REPO, "log", "--format=%b", "dream..main").stdout
	rejected = {refusal["commit"] for refusal in read_state().get("rejected", [])}
	return {number: commit for number, commit in enumerate(proposals(), 1) if commit not in applied and commit not in rejected}


def has_main() -> bool:
	return git(REPO, "rev-parse", "--verify", "--quiet", "main").returncode == 0


def proposals() -> list[str]:
	""" The commits of the last dream, oldest first: proposal N is the Nth, whatever was decided about the others. """
	return git(REPO, "rev-list", "--reverse", "main..dream").stdout.split()

