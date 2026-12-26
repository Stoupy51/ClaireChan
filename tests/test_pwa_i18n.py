""" The phone page speaks English or French: its two dictionaries carry the same keys, and no text is left outside them. """
# Imports
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

# Constants
STATIC: Path = Path(__file__).parent.parent / "src" / "clairechan" / "hub" / "static"
SCRIPTS: Path = STATIC / "js"
ENTRY: re.Pattern[str] = re.compile(r'^\t(\w+): (".*"),$', re.MULTILINE)
FRENCH: re.Pattern[str] = re.compile(r"[àâçéèêëîïôùûœÀÉ]|\b(?:Nouvelle|Supprimer|Écris|Claire demande)\b")


# Functions
def dictionaries() -> dict[str, dict[str, str]]:
	""" The texts of `i18n/en.js` and `i18n/fr.js`, by language. """
	files = {language: (SCRIPTS / "i18n" / f"{language}.js").read_text(encoding="utf-8") for language in ("en", "fr")}
	return {language: {key: json.loads(text) for key, text in ENTRY.findall(file)} for language, file in files.items()}


def placeholders(text: str) -> list[str]:
	return sorted(re.findall(r"\{\d\}", text))


def source_of(*patterns: str) -> str:
	""" The code the regular expressions match in the modules of `js/`, which the tests run alone in node, `export` left out. """
	sources = [path.read_text(encoding="utf-8") for path in sorted(SCRIPTS.glob("*.js"))]
	matches = [re.search(pattern, source, re.MULTILINE | re.DOTALL) for pattern in patterns for source in sources]
	parts = [match.group(0) for match in matches if match]
	assert len(parts) == len(patterns), patterns
	return "\n".join(parts).replace("export ", "")


def scripts() -> dict[str, str]:
	""" Every module of `js/` with the language files, by name. """
	return {path.relative_to(STATIC).as_posix(): path.read_text(encoding="utf-8") for path in sorted(SCRIPTS.rglob("*.js"))}


def used_keys() -> set[str]:
	""" The keys the modules ask for with `t(...)`, and the ones `index.html` names in its `data-i18n` attributes. """
	source = "\n".join(scripts().values())
	page = (STATIC / "index.html").read_text(encoding="utf-8")
	keys = set(re.findall(r'\bt\("(\w+)"', source)) | set(re.findall(r'data-i18n(?:-[\w-]+)?="(\w+)"', page))
	return keys | set(re.findall(r'^\t"[^"]+": "(\w+)",$', source, re.MULTILINE))


# Tests
def test_both_languages_have_the_same_keys_and_placeholders() -> None:
	texts = dictionaries()
	assert len(texts["en"]) > 50
	assert texts["en"].keys() == texts["fr"].keys()
	for key, english in texts["en"].items():
		assert placeholders(english) == placeholders(texts["fr"][key]), key


def test_every_key_the_page_uses_exists() -> None:
	assert used_keys() <= dictionaries()["en"].keys()


def test_every_fixed_error_the_hub_shows_is_worded_in_the_language_of_the_page() -> None:
	worded = set(re.findall(r'^\t"([^"]+)": "\w+",$', (SCRIPTS / "i18n.js").read_text(encoding="utf-8"), re.MULTILINE))
	hub = "\n".join(path.read_text(encoding="utf-8") for path in sorted(STATIC.parent.rglob("*.py")))
	shown = set(re.findall(r'\bto_client\.Error\([^"]*text="([^"]+)"', hub)) | set(re.findall(r'"error": "([A-Z][^"]+)"', hub))
	assert len(shown) > 5
	assert shown <= worded


def test_no_french_is_left_outside_the_french_dictionary() -> None:
	for name, text in {**scripts(), "index.html": (STATIC / "index.html").read_text(encoding="utf-8")}.items():
		for number, line in enumerate(text.splitlines(), start=1):
			if FRENCH.search(line) and not ENTRY.match(line) and "Arrêté" not in line:
				raise AssertionError(f"{name}:{number}: {line.strip()}")


def test_the_english_dictionary_is_english() -> None:
	for key, text in dictionaries()["en"].items():
		assert not FRENCH.search(text), key


def test_the_context_panel_is_open_by_default_where_it_fits_and_keeps_its_person_choice() -> None:
	""" The header's button acts on the open conversation only, the device keeping the choice, and a page hides the panel. """
	node = shutil.which("node")
	if node is None:
		pytest.skip("node is not installed")
	patterns = (
		r"^(?:export )?const contextOpen = .*?;$", r"^(?:export )?function placeContext\(.*?^}$",
		r"^(?:export )?function toggleContext\(.*?^}$",
	)
	script = source_of(*patterns) + """
const nodes = { context: { hidden: true }, "toggle-context": { setAttribute(name, value) { this[name] = value; } } };
const $ = (id) => nodes[id];
const saved = {};
const save = (key, value) => { saved[key] = value; };
const CONTEXT_KEY = "claire.context-choice";
const ROOMY = { matches: true };
let asked = 0;
const refreshContext = () => { asked += 1; };
const state = { current: "a", page: "", contextChoice: {} };
const seen = [];
const look = () => seen.push([nodes.context.hidden, nodes["toggle-context"]["aria-pressed"]]);
placeContext(); look();
toggleContext(); look();
state.current = "b"; placeContext(); look();
state.current = "a"; placeContext(); look();
state.page = "consumption"; state.current = "b"; placeContext(); look();
state.page = ""; ROOMY.matches = false; placeContext(); look();
toggleContext(); look();
console.log(JSON.stringify({ seen, saved, asked }));
"""
	assert len(script.split("function ")) == 3
	result = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
	assert json.loads(result.stdout) == {
		"seen": [[False, "true"], [True, "false"], [False, "true"], [True, "false"], [True, "true"], [True, "false"], [False, "true"]],
		"saved": {"claire.context-choice": '{"a":false,"b":true}'},
		"asked": 1,
	}


def test_the_context_rows_add_up_to_what_is_used() -> None:
	""" The gain since the measure before is shown apart, taken out of the messages, so that the rows add up to what is used. """
	node = shutil.which("node")
	if node is None:
		pytest.skip("node is not installed")
	patterns = (r"^const CATEGORY_ORDER = \[.*?^\];$", r"^const rank = .*?;$", r"^(?:export )?function contextRows\(.*?^}$")
	script = source_of(*patterns) + """
const categories = [
	{ id: "system_tools", tokens: 40, kind: "used" },
	{ id: "messages", tokens: 50, kind: "used" },
	{ id: "free_space", tokens: 910, kind: "free" },
];
const shown = (added) => contextRows({ categories, added }).map((row) => [row.id, row.tokens]);
console.log(JSON.stringify([shown(30), shown(80), shown(-20)]));
"""
	result = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
	assert json.loads(result.stdout) == [
		[["messages", 20], ["system_tools", 40], ["since_last_update", 30], ["free_space", 910]],
		[["messages", 0], ["system_tools", 40], ["since_last_update", 50], ["free_space", 910]],
		[["messages", 50], ["system_tools", 40], ["free_space", 910]],
	]


def test_finished_sister_sessions_are_folded_even_when_unread() -> None:
	""" Only a running (or the open) sister session stays in the list while its section is folded, an unread one included. """
	node = shutil.which("node")
	if node is None:
		pytest.skip("node is not installed")
	script = source_of(r"^(?:export )?function childShown\(.*?^}$") + """
const shown = (child, open, current) => childShown(child, open, current);
console.log(JSON.stringify([
	shown({ id: "a", child: "running" }, false, ""),
	shown({ id: "b", child: "done" }, false, ""),
	shown({ id: "c", child: "failed" }, false, ""),
	shown({ id: "b", child: "done" }, false, "b"),
	shown({ id: "b", child: "done" }, true, ""),
]));
"""
	result = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
	assert json.loads(result.stdout) == [True, False, False, True, True]

