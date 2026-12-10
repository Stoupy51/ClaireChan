""" Ratchets on the source: counts frozen at today's value in `ratchets.toml`, which can only go down. """
# Imports
import os
import re
import tomllib
from pathlib import Path

import pytest

# Constants
ROOT: Path = Path(__file__).parents[1]
RATCHETS: Path = Path(__file__).with_name("ratchets.toml")
""" The ceilings by kind and file, which `CLAIRECHAN_SNAPSHOT=1` writes again from the code: the diff shows which counts moved. """
FLOORS: dict[str, int] = {"lines": 300}
""" What a file may have without a ceiling of its own: no new file passes 300 lines, and every other count starts at 0. """
PATTERNS: dict[str, str] = {
	"cast": r"\bcast\(",
	"Any": r"\bAny\b",
	"JsonDict": r"\bJsonDict\b",
	"taskkill": r'"taskkill"',
	"git_command": r'\["git"',
	"write_text_json": r"write_text\(json\.dumps\(",
}
""" What stouputils replaces or the types say better, counted in each file. """


# Functions
@pytest.fixture(scope="module")
def counts() -> dict[str, dict[str, int]]:
	found: dict[str, dict[str, int]] = {kind: {} for kind in ["lines", *PATTERNS]}
	for path in sorted((ROOT / "src").rglob("*.py")):
		text = path.read_text(encoding="utf-8")
		name = path.relative_to(ROOT).as_posix()
		found["lines"][name] = max(len(text.splitlines()), FLOORS["lines"])
		for kind, pattern in PATTERNS.items():
			found[kind][name] = len(re.findall(pattern, text))

	if os.environ.get("CLAIRECHAN_SNAPSHOT"):
		sections = (
			f"[{kind}]\n" + "".join(f'"{name}" = {n}\n' for name, n in sorted(files.items()) if n > FLOORS.get(kind, 0))
			for kind, files in found.items()
		)
		RATCHETS.write_text("\n".join(sections), encoding="utf-8", newline="\n")
	return found


@pytest.mark.parametrize("kind", ["lines", *PATTERNS])
def test_a_count_never_goes_above_its_ceiling_and_its_ceiling_follows_it_down(kind: str, counts: dict[str, dict[str, int]]) -> None:
	ceilings: dict[str, int] = tomllib.loads(RATCHETS.read_text(encoding="utf-8"))[kind]
	floor = FLOORS.get(kind, 0)
	problems: list[str] = []
	for name in sorted(counts[kind].keys() | ceilings.keys()):
		now, ceiling = counts[kind].get(name, floor), ceilings.get(name, floor)
		if now > ceiling:
			problems.append(f"{name}: {now} {kind}, above its ceiling of {ceiling}. Split the file or type the value, never raise it")
		elif now < ceiling:
			problems.append(f"{name}: {now} {kind}, below its ceiling of {ceiling}: lower it to {now} in tests/ratchets.toml")
	assert not problems, "\n".join(problems)

