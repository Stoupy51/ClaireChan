""" The messages between sessions in the page: the list of those a conversation received and sent. """
# Imports
import time

import pytest
from pwa_pages import Devtools, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import opened
from test_pwa_page import MOCK
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
LINE: str = "<link rel='stylesheet' href='/static/site.css'>" * 4
CODE: str = f"Voici la ligne à changer, dans `src/index.html` :\n\n```\n{LINE}\n```"
LIST: str = "document.querySelector('.exchanges')"
SHOWN: str = f"{LIST}.innerText"
READY: str = "import('/static/js/state.js').then(({ state }) => state.conversations.size)"


# Functions
def message(event: int, sender: str, receiver: str, text: str, **fields: object) -> JsonDict:
	names = {"c1": "Missions", "c2": "Reports", "": ""}
	return {
		"event": event, "at": time.time() - 60, "sender": sender, "sender_name": names[sender], "receiver": receiver,
		"receiver_name": names[receiver], "text": text, "refused": "", **fields,
	}


@pytest.mark.parametrize("touch", [True, False], ids=["phone", "pc"])
def test_the_messages_received_and_sent_face_each_other_and_lead_to_the_other_conversation(chrome: Devtools, *, touch: bool) -> None:
	told = [
		message(1, "c2", "c1", CODE),
		message(2, "c1", "c2", "C'est fait."),
		message(3, "c1", "", "Et toi ?", receiver_name="Relais vers le PC", refused="No agent is reachable."),
		message(4, "", "c1", "Merci."),
	]
	server = serve({"/api/conversations/c1/messages": told, "/api/conversations/c": []}, MOCK)
	with opened(chrome, server, touch=touch) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run(READY), "the hello")
		if touch:
			page.run("document.getElementById('more').click()")
		assert page.run("document.getElementById('session-messages').checkVisibility()")
		page.run("document.getElementById('session-messages').click()")
		eventually(lambda: page.run("document.querySelectorAll('.exchanges .msg').length === 4"), "the messages")

		text = str(page.run(SHOWN))
		order = [
			"From the session Reports", "To the session Reports", "C'est fait.", "To the session Relais vers le PC", "Et toi ?",
			"Not delivered: No agent is reachable.", "From another session", "Merci.",
		]
		assert [text.index(each) for each in order] == sorted(text.index(each) for each in order)
		sides = page.run(f"""[...document.querySelectorAll('.exchanges .msg')].map((each) => {{
			const [box, list] = [each.getBoundingClientRect(), {LIST}.getBoundingClientRect()];
			return box.left - list.left < list.right - box.right ? 'left' : 'right';
		}})""")
		assert sides == ["left", "right", "right", "left"]
		assert page.run(f"{LIST}.scrollWidth <= {LIST}.clientWidth")
		assert page.run(f"{LIST}.scrollHeight - {LIST}.scrollTop - {LIST}.clientHeight < 8")

		assert page.run("[...document.querySelectorAll('.exchanges button.peer')].map((each) => each.textContent)") == [
			"From the session Reports", "To the session Reports",
		]
		page.run("document.querySelector('.exchanges button.peer').click()")
		eventually(lambda: page.run("document.getElementById('title').textContent === 'Reports'"), "the other conversation")
		assert page.run("!document.querySelector('dialog[open]')")


def test_the_open_list_gains_the_message_its_conversation_just_received(chrome: Devtools) -> None:
	told = [message(1, "c1", "c2", "Tu as fini ?")]
	server = serve({"/api/conversations/c1/messages": told, "/api/conversations/c1/events": []}, MOCK)
	with opened(chrome, server) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run(READY), "the hello")
		page.run("document.getElementById('session-messages').click()")
		eventually(lambda: "Tu as fini ?" in str(page.run(SHOWN)), "the message sent")

		told.append(message(2, "c2", "c1", "Oui, c'est fini."))
		page.run("""import('/static/js/messages.js').then(({ receive }) => receive(
			{ kind: 'event', conversation: 'c1', event: { id: 2, at: 1, kind: 'prompt', text: "Oui, c'est fini." } },
		))""")
		eventually(lambda: "Oui, c'est fini." in str(page.run(SHOWN)), "the message received")

