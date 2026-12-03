""" The phone page speaks English or French: its two dictionaries carry the same keys, and no text is left outside them. """
# Imports
import json
import re
from pathlib import Path

# Constants
STATIC: Path = Path(__file__).parent.parent / "src" / "clairechan" / "hub" / "static"
ENTRY: re.Pattern[str] = re.compile(r'^\t\t(\w+): (".*"),$', re.MULTILINE)
FRENCH: re.Pattern[str] = re.compile(r"[àâçéèêëîïôùûœÀÉ]|\b(?:Nouvelle|Supprimer|Écris|Claire demande)\b")


# Functions
def dictionaries() -> dict[str, dict[str, str]]:
	""" The `en` and `fr` blocks of the `TEXT` of `app.js`, by language. """
	source = (STATIC / "app.js").read_text(encoding="utf-8")
	english, french = source.split("\tfr: {\n", 1)
	return {
		"en": {key: json.loads(text) for key, text in ENTRY.findall(english.split("\ten: {\n", 1)[1])},
		"fr": {key: json.loads(text) for key, text in ENTRY.findall(french.split("\n\t},\n};", 1)[0])},
	}


def placeholders(text: str) -> list[str]:
	return sorted(re.findall(r"\{\d\}", text))


def used_keys() -> set[str]:
	""" The keys `app.js` asks for with `t(...)`, and the ones `index.html` names in its `data-i18n` attributes. """
	source = (STATIC / "app.js").read_text(encoding="utf-8")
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


def test_no_french_is_left_outside_the_french_dictionary() -> None:
	for name in ("app.js", "index.html"):
		for number, line in enumerate((STATIC / name).read_text(encoding="utf-8").splitlines(), start=1):
			if FRENCH.search(line) and not ENTRY.match(line) and "Arrêté" not in line:
				raise AssertionError(f"{name}:{number}: {line.strip()}")


def test_the_english_dictionary_is_english() -> None:
	for key, text in dictionaries()["en"].items():
		assert not FRENCH.search(text), key


def test_the_service_worker_words_a_permission_in_both_languages() -> None:
	worker = (STATIC / "sw.js").read_text(encoding="utf-8")
	assert "Asks for a permission: {0}" in worker
	assert "Demande une permission : {0}" in worker
	assert re.search(r'const SHELL = "claire-v\d+"', worker)

