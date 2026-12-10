""" What the repository itself holds: its Markdown files. """
# Imports
import subprocess
from pathlib import Path

# Constants
ROOT: Path = Path(__file__).parents[1]
MARKDOWN: set[str] = {"README.md", "CLAUDE.md", "CODING.md", "CONTRIBUTING.md", "tools/pwa/README.md"}
""" The Markdown files git may track. """


# Functions
def test_markdown_files_are_the_allowed_ones() -> None:
	tracked = subprocess.run(
		["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
	).stdout.split()
	assert set(tracked) == MARKDOWN, (
		"A plan or a note goes in an issue or in the docstring of the module it is about, not in a new Markdown file: "
		f"git tracks {sorted(set(tracked) ^ MARKDOWN)} beyond or short of the allowed list."
	)

