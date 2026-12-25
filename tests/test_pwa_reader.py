""" A page a reply names, read in the hub's own page, in a real browser. """
# Imports
from pathlib import Path

import pytest
from pwa_pages import Devtools
from test_pwa_videos import BUTTONS, SHOWN, reading
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
PAGE: str = """<!doctype html><meta charset="utf-8"><h1>Décisions</h1><script>
const kept = decodeURIComponent(location.hash.replace("#kept=", ""));
const blocked = (reach) => { try { reach(); return false; } catch { return true; } };
const alone = blocked(() => parent.document) && blocked(() => localStorage);
if (!kept) parent.postMessage({ keep: "2A, été" }, "*");
else fetch("/api/token", { method: "POST" }).then(() => "reached", () => "refused").then((hub) => {
	parent.postMessage({ answer: `${kept}, alone: ${alone}, hub: ${hub}` }, "*");
});
</script>"""
""" It keeps an answer the first time it opens, then sends it the second time, with what it could reach. """
READER: str = "document.querySelector('dialog.reader[open] iframe')"


# Functions
def test_a_page_keeps_its_answers_and_puts_them_in_the_message_box_with_no_access_to_the_hub(chrome: Devtools, tmp_path: Path) -> None:
	(tmp_path / "choix.html").write_text(PAGE, encoding="utf-8")
	with reading(chrome, tmp_path, [("reply", {"text": "Ta page : `choix.html`, pas `absente.html`."})]) as page:
		eventually(lambda: page.run(SHOWN) == ["Open choix.html"], "the button of the page the machine has")
		page.press(f"{BUTTONS}[0]")
		eventually(lambda: page.run("localStorage.getItem('page:choix.html')") == "2A, été", "the answer to be kept")
		assert page.run(f"{READER}.clientWidth === innerWidth && {READER}.clientHeight > innerHeight * 0.85"), "it fills the screen"

		page.press("document.querySelector('dialog.reader button')")
		eventually(lambda: page.run("!document.querySelector('dialog.reader')"), "the page to close")
		page.run("document.getElementById('text').value = 'Voilà :'")
		page.press(f"{BUTTONS}[0]")
		written = "Voilà :\n2A, été, alone: true, hub: refused"
		eventually(lambda: page.run("document.getElementById('text').value") == written, "the answers in the message box")
		eventually(lambda: page.run("!document.querySelector('dialog.reader')"), "the page to close by itself")

