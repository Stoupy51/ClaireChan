""" The account button of a conversation, at the left of its model, in a headless Chrome: a phone's sheet and a PC's menu. """
# Imports
import json

import pytest
from pwa_pages import EVENTS, QUESTIONS_MOCK, Devtools
from stouputils.typing import JsonDict
from test_pwa_gestures import CONTEXT, Gestures, driven, tell
from test_pwa_interface import C1, box, hub_page
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
BUTTON: str = "document.querySelector('#where .account-button')"
MODEL: str = "document.querySelector('#where .model-button')"
MENU: str = "document.querySelector('#where .account-menu:popover-open')"
ROW: str = f"[...{MENU}.querySelectorAll('.menu-item')].find((row) => row.textContent.includes('{{}}'))"
""" A row of the open menu, by part of what it reads. """
PICKS: str = "JSON.stringify((window.__sent || []).filter((each) => each.kind === 'model'))"
CONVERSATION: JsonDict = {
	"kind": "conversation", "id": "c1", "title": "Missions", "runner": "pc", "account": "default", "updated": 3, "cwd": "",
	"session": "s1", "child": "", "model": "opus", "effort": "high",
}
ACCOUNTS: JsonDict = {
	"kind": "accounts", "names": ["default", "Fabien", "chatgpt"], "preferred": "",
	"by_runner": {"pc": ["default", "Fabien", "chatgpt"]}, "models": {"pc": {"chatgpt": ["gpt-6.3-astra"]}},
	"labels": {"default": "Claude Pro", "Fabien": "Claude Max", "chatgpt": "ChatGPT Plus"},
	"versions": {"pc": {"opus": "5.5"}},
}


# Functions
def started(page: Gestures) -> None:
	""" Has the hub tell the machine's three accounts, how full one is, and the conversation, which runs on Claude Pro. """
	tell(page, ACCOUNTS)
	tell(page, CONVERSATION)
	limits = {"id": 0, "kind": "limits", "account": "Fabien", "used": {"five_hour": 0.41}, "resets": {}, "at": 1}
	tell(page, {"kind": "event", "conversation": "c1", "event": limits})


def picks(page: Gestures) -> list[JsonDict]:
	return json.loads(str(page.run(PICKS)))


def test_a_tap_at_the_left_of_the_model_picks_the_account_of_the_conversation_on_a_phone(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=True) as phone:
		started(phone)
		button, model = box(phone, BUTTON), box(phone, MODEL)
		assert phone.run(f"{BUTTON}.textContent") == "Claude Pro"
		assert button["right"] <= model["left"] and button["right"] <= 390

		phone.press(BUTTON)
		eventually(lambda: phone.run(f"{MENU} !== null"), "the accounts to open")
		sheet = box(phone, MENU)
		assert (sheet["x"], sheet["width"], sheet["bottom"]) == (0, 390, 844)
		rows = f"[...{MENU}.querySelectorAll('.menu-item')].map((row) => `${{row.ariaChecked}} ${{row.textContent}}`)"
		assert phone.run(rows) == ["true Claude Pro", "false Claude Max5h 41 %", "false ChatGPT Plus"]
		assert box(phone, ROW.format("Claude Max"))["height"] >= 44
		# News of the hub leaves the sheet under the finger
		tell(phone, CONVERSATION | {"updated": 4})
		assert phone.run(f"{MENU} !== null")

		phone.press(ROW.format("Claude Max"))
		eventually(lambda: phone.run(f"{MENU} === null"), "the sheet to close")
		sent = [(each["conversation"], each["account"], each["model"], each["effort"]) for each in picks(phone)]
		assert sent == [("c1", "Fabien", "opus", "high")]

		tell(phone, CONVERSATION | {"account": "Fabien"})
		assert phone.run(f"{BUTTON}.textContent") == "Claude Max"
		assert phone.run("window.__errors") == []


def test_picking_chatgpt_on_a_pc_asks_first_and_shows_no_model_of_claude(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".msg", touch=False) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 1600, "height": 900, "deviceScaleFactor": 1, "mobile": False})
		started(page)
		tell(page, {"kind": "event", "conversation": "c1", "event": {
			"id": 0, "kind": "place", "at": 1, "cwd": "", "branch": "", "model": "claude-opus-5-5", "effort": "high",
		}})
		page.press(BUTTON)
		eventually(lambda: page.run(f"{MENU} !== null"), "the accounts to open")
		button, menu = box(page, BUTTON), box(page, MENU)
		assert (menu["left"], menu["top"]) == (button["left"], button["bottom"] + 6)

		page.press(ROW.format("ChatGPT"))
		asked = "document.querySelector('dialog[open] p')?.textContent"
		question = "Send the full history to ChatGPT and continue with ChatGPT Plus on the next message?"
		eventually(lambda: page.run(asked) == question, "the change of provider to be asked")
		assert picks(page) == []
		page.press("document.querySelector('dialog[open] button[type=submit]')")
		eventually(lambda: [each["account"] for each in picks(page)] == ["chatgpt"], "the pick to be sent")

		tell(page, CONVERSATION | {"account": "chatgpt", "model": ""})
		assert page.run(f"{MODEL}.textContent") == "Default model · High"
		assert page.run("window.__errors") == []


@pytest.mark.parametrize(("language", "title"), [
	("en", "Account: Claude Pro, held until it refuses a message"),
	("fr", "Compte\xa0: Claude Pro, tenu jusqu'à ce qu'il refuse un message"),
])
@pytest.mark.parametrize(("width", "height"), [(390, 844), (820, 1180), (1180, 820)])
def test_a_tap_on_the_account_ticked_holds_it_with_a_pin_and_another_lets_go_of_it(
	chrome: Devtools, language: str, title: str, width: int, height: int,
) -> None:
	mock = QUESTIONS_MOCK + f'localStorage.setItem("claire.lang", "{language}");'
	with hub_page(chrome, {}, mock=mock) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": True})
		started(page)
		pin = f"{BUTTON}.querySelector('svg.pin')"
		assert page.run(f"{pin} === null")

		page.press(BUTTON)
		eventually(lambda: page.run(f"{MENU} !== null"), "the accounts to open")
		page.press(ROW.format("Claude Pro"))
		eventually(lambda: [each["account"] for each in picks(page)] == ["default"], "the pick to be sent")

		tell(page, CONVERSATION | {"account_picked": True})
		button, drawn, bar = box(page, BUTTON), box(page, pin), box(page, "document.getElementById('where')")
		assert min(drawn["width"], drawn["height"]) >= 12
		# The end of a phone's bar fades out over 20 pixels
		assert bar["left"] <= button["left"] < drawn["left"] and drawn["right"] < button["right"] <= bar["right"] - 20
		assert page.run(f"[{BUTTON}.title, {BUTTON}.ariaLabel]") == [title, title]

		page.press(BUTTON)
		eventually(lambda: page.run(f"{MENU} !== null"), "the accounts to open again")
		menu = box(page, MENU)
		assert menu["left"] >= 0 and menu["right"] <= width and menu["bottom"] <= height
		page.press(ROW.format("Claude Pro"))
		eventually(lambda: len(picks(page)) == 2, "the release to be sent")
		released = picks(page)[1]
		assert (released["release"], released["model"], "account" in released) == (True, "opus", False)

		tell(page, CONVERSATION | {"account_picked": False})
		assert page.run(f"{pin} === null")
		assert page.run("window.__errors") == []


@pytest.mark.parametrize(("width", "height"), [(390, 844), (820, 1180), (1600, 900)])
def test_a_sister_session_has_the_controls_of_a_conversation_and_changes_account_once_asked(
	chrome: Devtools, width: int, height: int,
) -> None:
	swap = "document.querySelector('#promote:not([hidden])')"
	parts = "['.child-tag', '.env', '.account-button', '.model-button']"
	controls = f"{parts}.map((each) => !!document.querySelector(`#where ${{each}}`))"
	with hub_page(chrome, {}, touch=width < 1200) as page:
		screen = {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": width < 1200}
		page.call("Emulation.setDeviceMetricsOverride", screen)
		started(page)
		assert page.run(f"{swap}.title") == "Make it a sister session"
		assert page.run(controls) == [False, True, True, True]

		tell(page, CONVERSATION | {"child": "running"})
		assert page.run(controls) == [True, True, True, True]
		stop = box(page, "document.querySelector('#stop:not([hidden])')")
		assert stop["width"] >= 30 and stop["right"] <= width
		assert page.run(f"{swap} === null")

		tell(page, CONVERSATION | {"child": "done"})
		assert page.run(f"[document.querySelector('#stop').hidden, {swap}.title]") == [True, "Make it a conversation"]
		page.press(BUTTON)
		eventually(lambda: page.run(f"{MENU} !== null"), "the accounts to open")
		menu = box(page, MENU)
		assert menu["left"] >= 0 and menu["right"] <= width and menu["bottom"] <= height
		# One whose context no machine measured, as on a runner, is told the cost too, without its size
		page.press(ROW.format("Claude Max"))
		asked = "document.querySelector('dialog[open] p')?.textContent"
		eventually(lambda: "its whole context again without the cache" in str(page.run(asked)), "the cost to be told")
		page.press("document.querySelector('dialog[open] button[type=button]')")

		tell(page, CONTEXT)
		page.press(BUTTON)
		eventually(lambda: page.run(f"{MENU} !== null"), "the accounts to open with its context measured")
		page.press(ROW.format("Claude Max"))
		eventually(lambda: "120K tokens of context again without the cache" in str(page.run(asked)), "the restart to be asked")
		assert picks(page) == []
		page.press("document.querySelector('dialog[open] button[type=submit]')")
		eventually(lambda: [(each["account"], each["model"]) for each in picks(page)] == [("Fabien", "opus")], "the pick to be sent")

		page.press(BUTTON)
		eventually(lambda: page.run(f"{MENU} !== null"), "the accounts to open again")
		page.press(ROW.format("ChatGPT"))
		eventually(lambda: "it becomes an ordinary conversation first" in str(page.run(asked)), "leaving Claude Code to be asked")
		assert page.run("window.__errors") == []


def test_an_account_alone_on_its_machine_or_of_a_machine_away_offers_nothing(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".msg", touch=False) as page:
		tell(page, ACCOUNTS | {"names": ["default"], "by_runner": {"pc": ["default"]}, "models": {}})
		tell(page, CONVERSATION)
		shown = f"[{BUTTON} === null, document.querySelector('#where .account')?.textContent]"
		assert page.run(shown) == [True, "Claude Pro"]
		tell(page, ACCOUNTS | {"names": [], "by_runner": {}, "models": {}, "labels": {}})
		tell(page, CONVERSATION)
		assert page.run(shown) == [True, "default"]

