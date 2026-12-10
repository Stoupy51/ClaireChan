""" What the repository itself holds: its Markdown files, and the tables of actions in docs/actions.md. """
# Imports
import re
import subprocess
from importlib import import_module
from pathlib import Path

from clairechan.face.actions import BUILT_IN

# Constants
ROOT: Path = Path(__file__).parents[1]
MARKDOWN: set[str] = {
	"README.md", "CLAUDE.md", "CODING.md", "CONTRIBUTING.md", "tools/pwa/README.md",
	*(f"docs/{page}.md" for page in ("talking", "actions", "accounts", "hub", "configuration", "development")),
}
""" The Markdown files git may track. """
NAMES: re.Pattern[str] = re.compile(r"`(\w+)`")


# Functions
def test_markdown_files_are_the_allowed_ones() -> None:
	tracked = subprocess.run(
		["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
	).stdout.split()
	assert set(tracked) == MARKDOWN, (
		"A plan or a note goes in an issue or in the docstring of the module it is about, not in a new Markdown file: "
		f"git tracks {sorted(set(tracked) ^ MARKDOWN)} beyond or short of the allowed list."
	)


def test_every_group_and_action_has_its_row_in_the_docs() -> None:
	page: str = (ROOT / "docs" / "actions.md").read_text(encoding="utf-8")
	rows = [line.split("|")[1] for line in page.splitlines() if line.startswith("| `")]
	named = {name for cell in rows for name in NAMES.findall(cell)}
	modules = [import_module(f"clairechan.face.actions.{name}") for name in BUILT_IN]
	wanted = {module.GROUP.id for module in modules} | {action.name for module in modules for action in module.ACTIONS}
	assert not wanted - named, f"The tables of groups and actions in docs/actions.md lack a row for {sorted(wanted - named)}."

