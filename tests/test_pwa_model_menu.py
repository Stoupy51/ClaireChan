""" The model menu of the hub's page, in a headless Chrome: the sheet of a phone, the panels of a desktop, what a pick sends. """
# Imports
import json

import pytest
from pwa_pages import EVENTS, Devtools
from test_pwa_gestures import CONTEXT, Gestures, driven, tell
from test_pwa_interface import C1, box
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
ROW: str = "[...document.querySelectorAll('#where .model-menu {} .menu-item')].find((each) => each.textContent.includes('{}'))"
""" A row of the model menu, by the panel it is in and part of what it reads. """
SHEET: str = """[...document.querySelectorAll('#where .menu-panel')].filter((panel) => panel.offsetParent)
	.map((panel) => panel.classList[1] || 'models')"""
""" The panels of the model menu that show. """
PICKS: str = "JSON.stringify((window.__sent || []).filter((each) => each.kind === 'model'))"
""" The picks of a model the page sent to the hub. """


def pick(page: Gestures, label: str) -> None:
	""" Taps the row of the model menu which reads `label`. """
	page.press(f"""[...document.querySelectorAll('#where .model-menu button')]
		.find((row) => row.offsetParent && row.textContent.includes('{label}'))""")


def test_the_model_menu_of_a_phone_is_a_sheet_asking_one_thing_at_a_time(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=True) as phone:
		phone.press("document.querySelector('#where .model-button')")
		eventually(lambda: phone.run(SHEET) == ["models"], "the models alone")
		sheet = box(phone, "document.querySelector('#where .model-menu')")
		assert (sheet["x"], sheet["width"], sheet["bottom"]) == (0, 390, 844)

		pick(phone, "Opus 5.5")
		assert phone.run(SHEET) == ["efforts"]
		# News of the hub leaves the sheet under the finger
		tell(phone, {
			"kind": "conversation", "id": "c1", "title": "Missions", "runner": "pc", "account": "", "updated": 3,
			"cwd": "", "session": "s1", "child": "",
		})
		assert phone.run(SHEET) == ["efforts"]

		pick(phone, "Claude · Opus 5.5")
		assert phone.run(SHEET) == ["models"]

		# The sheet stays on the efforts, sending nothing until it is left
		pick(phone, "Opus 5.5")
		pick(phone, "High")
		assert phone.run(SHEET) == ["efforts"]
		assert json.loads(str(phone.run(PICKS))) == []
		phone.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": 195, "y": 40}]})
		phone.release()
		eventually(lambda: phone.run(SHEET) == [], "the sheet to close")
		eventually(lambda: json.loads(str(phone.run(PICKS))), "the pick to be sent")
		assert [(each["model"], each["effort"]) for each in json.loads(str(phone.run(PICKS)))] == [("opus", "high")]


def test_a_sister_session_takes_its_model_and_effort_from_one_opening_of_the_menu(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".msg", touch=False) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 900, "height": 760, "deviceScaleFactor": 1, "mobile": False})
		tell(page, {
			"kind": "conversation", "id": "child-1", "title": "Reve", "runner": "pc", "child": "running", "updated": 3, "cwd": "",
			"session": "s2", "account": "", "model": "opus", "effort": "max",
		})
		tell(page, CONTEXT | {"conversation": "child-1"})
		eventually(lambda: page.run("!!document.querySelector('.item.child')"), "the sister session in the list")
		page.press("document.querySelector('.item.child')")
		eventually(lambda: page.run("!!document.querySelector('#where .model-button')"), "the model button")
		assert page.run("document.querySelector('#where .model-button').textContent") == "Opus 5.5 · Max"
		page.press("document.querySelector('#where .model-button')")
		menu = "document.querySelector('#where .model-menu{}')"
		eventually(lambda: page.run(menu.format(":popover-open .efforts:not([hidden])") + " !== null"), "the menu")
		assert page.run(menu.format(" .efforts") + ".getBoundingClientRect().right <= innerWidth")

		# Picking leaves the menu open, and nothing is sent until it closes
		page.press(ROW.format("", "Sonnet"))
		page.press(ROW.format(".efforts", "High"))
		assert page.run(menu.format(":popover-open") + " !== null")
		assert page.run(menu.format(" .efforts [aria-checked=true]") + ".textContent") == "High"
		assert not page.run("window.__sent.some((each) => each.kind === 'prompt' || each.kind === 'model')")

		# Its session restarts to take them, asked first, and nothing is typed into it
		page.press("document.querySelector('#where .model-button')")
		asked = "document.querySelector('dialog[open] p')?.textContent"
		eventually(lambda: "Restart this sister session with the new setting?" in str(page.run(asked)), "the restart to be asked")
		page.press("document.querySelector('dialog[open] input[type=checkbox]')")
		page.press("document.querySelector('dialog[open] button[type=submit]')")
		sent ="""window.__sent.filter((each) => each.kind === 'model' || each.kind === 'prompt')
			.map((each) => `${each.kind} ${each.conversation} ${each.model} ${each.effort}`).join()"""
		eventually(lambda: page.run(sent) == "model child-1 sonnet high", "the pick to be sent to the sister session")

		# Asked no more on this device, it is asked again from the settings
		page.run("document.querySelector('[data-view=settings]').click()")
		skipped = "[...document.querySelectorAll('#confirmations input:not(:checked)')].map((box) => box.id)"
		assert page.run(skipped) == ["confirm-restartSister"]
		assert page.run("window.__errors") == []


def test_a_new_conversation_goes_back_to_the_pc_as_it_returns_unless_the_user_picked_another_machine(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".msg", touch=False) as page:
		page.run("document.querySelector('#new').click()")
		picked = "document.querySelector('.launch input:checked')?.parentElement.textContent"
		for runners, machine in ((["server"], "server"), (["server", "pc"], "PC")):
			tell(page, {"kind": "runners", "runners": runners})
			assert page.run(picked) == machine

		page.run("[...document.querySelectorAll('.launch .machine')].find((each) => each.textContent === 'server').click()")
		tell(page, {"kind": "runners", "runners": ["server", "pc", "wsl"]})
		assert page.run(picked) == "server"
		tell(page, {"kind": "runners", "runners": ["pc", "wsl"]})
		assert page.run(picked) == "PC"
		assert page.run("window.__errors") == []


def test_the_click_on_send_that_closes_the_model_menu_takes_its_pick_along(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".msg", touch=False) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 1600, "height": 900, "deviceScaleFactor": 1, "mobile": False})
		page.run("document.getElementById('text').value = 'Salut'")
		page.press("document.querySelector('#where .model-button')")
		page.press(ROW.format("", "Sonnet"))
		page.press(ROW.format(".efforts", "High"))
		page.press("document.getElementById('send')")

		sent = """window.__sent.filter((each) => ['model', 'prompt'].includes(each.kind))
			.map((each) => each.kind === 'model' ? `${each.model} ${each.effort}` : each.kind).join()"""
		eventually(lambda: page.run(sent) == "sonnet high,prompt", "the pick sent before the prompt")

