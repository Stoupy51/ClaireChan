""" The live tab of the hub's page in a headless Chrome: the sessions spread as a map or in a column, the panel of one,
the idea it works on in the mind maps, and the dream. """
# Imports
import json
import time
from collections.abc import Generator
from contextlib import contextmanager

import pytest
import stouputils as stp
from pwa_pages import QUESTIONS_MOCK, Devtools, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, opened
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
CONVERSATIONS: list[JsonDict] = [{"account": "", "updated": 2, "session": "", "child": ""} | listed for listed in (
	{"id": "site", "title": "Site vitrine", "runner": "pc", "cwd": "D:\\projets\\site", "model": "fable", "effort": "high"},
	{"id": "cart", "title": "Tests du panier", "runner": "pc", "cwd": "D:\\projets\\boutique", "child": "running"},
	{"id": "orders", "title": "Import des commandes", "runner": "server", "cwd": "/srv/boutique"},
	{"id": "guide", "title": "Traduction du guide", "runner": "server", "cwd": "/srv/guide"},
	{"id": "night", "title": "Rêve", "runner": "pc", "cwd": "", "child": "running"},
	{"id": "old", "title": "Sauvegarde", "runner": "pc", "cwd": ""},
)]
""" What the hub lists of the sessions the tab shows: two projects on the PC, two on the server, and the dream. """
PLAN: list[JsonDict] = [
	{"subject": "Lire la maquette", "status": "completed"},
	{"subject": "Refaire le menu", "status": "in_progress", "doing": "Refait le menu"},
	{"subject": "Tester sur téléphone", "status": "pending"},
]
MAP: JsonDict = {"revision": 0, "ideas": [
	{"id": "root", "title": "Boutique"}, {"id": "menu", "parent": "root", "title": "Menu"},
	{"id": "cart", "parent": "root", "title": "Panier"},
]}
HELLO: JsonDict = {
	"conversations": CONVERSATIONS, "busy": ["site", "orders"], "live": {"site": {"tokens": 900, "tasks": 0, "plan": PLAN}},
	"works": {"site": {"map": "shop", "idea": "menu", "at": 1}}, "machines": {"pc": "PC", "server": "Serveur"},
}
""" What the hub greets the page with, besides what `QUESTIONS_MOCK` does. """
SCALE: str = "new DOMMatrix(getComputedStyle(document.getElementById('live-sheet')).transform).a"
SPREAD: str = """({
	shape: document.getElementById("live").dataset.shape,
	count: document.getElementById("live-count").textContent,
	projects: [...document.querySelectorAll("#live-nodes .live-pill")].map((pill) => pill.textContent).sort(),
	status: Object.fromEntries(
		[...document.querySelectorAll("#live-nodes .live-card")].map((card) => [card.dataset.session, card.dataset.status]),
	),
	site: document.querySelector("#live-nodes [data-session=site]").innerText.split("\\n").filter(Boolean),
	flowing: document.querySelectorAll("#live-lines path.flow").length,
})"""
PANEL: str = """({
	title: document.querySelector("#live-panel h2").textContent,
	steps: [...document.querySelectorAll("#live-panel .live-plan li")].map((step) => `${step.dataset.status} ${step.textContent}`),
	idea: document.querySelector("#live-panel .live-path").textContent,
	letters: [...document.querySelectorAll("#live-panel .live-letters li")].map(
		(row) => row.innerText.split("\\n").filter(Boolean).join(": "),
	),
})"""
RESTED: str = """new Promise((done) => {
	let before = "";
	const look = () => {
		const now = getComputedStyle(document.getElementById("sheet")).transform;
		if (now === before) return done(true);
		before = now;
		requestAnimationFrame(() => requestAnimationFrame(look));
	};
	look();
})"""
""" Waits for the mind map to rest where a glide takes it, so that a press lands on what it aims at. """
NIGHT: str = """({
	stage: document.querySelector(".dream-stage").textContent,
	steps: [...document.querySelectorAll(".dream-steps > li")].map(
		(step) => `${step.dataset.state} ${step.querySelector("strong").textContent}`,
	),
	readers: document.querySelectorAll(".dream-readers span").length,
	stars: [...document.querySelectorAll(".dream-star")].map((star) => star.title),
	lit: Number(document.getElementById("live-dream").style.getPropertyValue("--lit")),
})"""


# Functions
def called(number: int, ago: float, tool: str, tool_input: JsonDict) -> JsonDict:
	""" A tool call of a session, as its history holds it. """
	return {"id": number, "kind": "tool", "at": time.time() - ago, "tool": tool, "input": tool_input}


def view() -> JsonDict:
	""" What the hub answers the tab: a session at work with its steps and its idea, a sister session,
	one that waits for an answer, one that ended, the dream at its proposals, and what happened between them. """
	now = time.time()
	ask: JsonDict = {"tool": "Run a command", "subtitle": "Vider la table des commandes", "questions": []}
	asked: JsonDict = {
		"id": 20, "kind": "asked", "at": now - 60, "request": "r1", "tool": "Bash", "input": {"command": "psql"}, "detail": ask,
	}
	dream: list[JsonDict] = [
		called(30, 300, "mcp__clairechan__dream_digest", {}),
		*(called(30 + number, 280, "Agent", {"description": f"Extrait {number}", "model": "sonnet"}) for number in (1, 2)),
		{"id": 33, "kind": "said", "at": now - 120, "text": "Les lecteurs ont répondu."},
		called(34, 60, "mcp__clairechan__dream_propose", {"summary": "Fusionner deux mémoires"}),
		called(35, 30, "mcp__clairechan__dream_propose", {"summary": "Retirer une règle périmée"}),
	]
	return {
		"sessions": [
			{
				"conversation": "site", "since": now - 720, "tools": 14, "said": "Le menu est presque refait.",
				"steps": [called(9, 20, "Edit", {"file_path": "menu.css"})],
				"work": {"map": "shop", "idea": "menu", "path": ["Boutique", "Menu"], "tasks": []},
			},
			{"conversation": "cart", "since": now - 300, "tools": 3, "steps": [called(12, 5, "Bash", {"command": "pytest"})]},
			{"conversation": "orders", "since": now - 900, "tools": 6, "asked": asked},
			{
				"conversation": "guide", "since": now - 4000, "tools": 40, "said": "Le guide est traduit.",
				"ended": {"id": 25, "kind": "reply", "at": now - 1800, "text": "Le guide est traduit."},
			},
			{"conversation": "night", "since": now - 320, "tools": 5, "steps": dream, "dream": True},
		],
		"moments": [
			{"id": 1, "at": now - 4000, "kind": "started", "conversation": "guide", "text": "Traduis le guide."},
			{"id": 2, "at": now - 3000, "kind": "ended", "conversation": "old", "text": "La sauvegarde est faite."},
			{"id": 25, "at": now - 1800, "kind": "ended", "conversation": "guide", "text": "Le guide est traduit."},
			{"id": 20, "at": now - 60, "kind": "asked", "conversation": "orders", "text": "Run a command: Vider la table"},
			{
				"id": 28, "at": now - 40, "kind": "message", "conversation": "cart", "name": "Tests du panier", "to": "site",
				"to_name": "Site vitrine", "text": "Le panier passe ses tests.",
			},
		],
	}


@contextmanager
def live_tab(chrome: Devtools, *, touch: bool) -> Generator[Gestures]:
	""" The page of a hub whose sessions are those of `view`, its live tab open, driven as a phone when `touch`. """
	api: dict[str, object] = {
		"/api/live": view(), "/api/conversations/": [], "/api/maps/shop": MAP,
		"/api/maps": [{"id": "shop", "title": "Boutique", "ideas": 3, "updated": 1}],
	}
	server = serve(api, f"{QUESTIONS_MOCK}\nObject.assign(hello, {json.dumps(HELLO)});")
	with opened(chrome, server, touch=touch) as page:
		if not touch:
			page.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
		# Windows Server, as on the CI, asks every page for less motion
		page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]})
		loaded(page, f"http://127.0.0.1:{server.server_port}/")
		eventually(lambda: page.run("Boolean(window.__greeted)"), "the hub to greet the page")
		# A phone has the tab in its drawer, a PC among the icons of its right side
		page.run(f"document.{'getElementById("open-live")' if touch else 'querySelector("#views [data-view=live]")'}.click()")
		eventually(lambda: page.run("document.querySelectorAll('#live .live-card').length === 5"), "the tab to show its five sessions")
		page.frames()
		yield page


def state_of(page: Gestures, script: str) -> JsonDict:
	state = page.run(script)
	assert stp.is_generic_instance(state, dict[str, object])
	return state


def tell(page: Gestures, message: JsonDict) -> None:
	""" What the hub tells the page over its socket. """
	page.run(f"window.__socket.onmessage({{ data: JSON.stringify({json.dumps(message)}) }})")


def act(page: Gestures, label: str) -> None:
	""" Presses the action of the panel that reads `label`. """
	found = f"[...document.querySelectorAll('#live-panel .live-action')].find((each) => each.textContent === {json.dumps(label)})"
	page.run(f"{found}.click()")


def test_the_sessions_spread_as_a_map_that_zooms_as_a_mind_map_and_one_opens_its_panel(chrome: Devtools) -> None:
	with live_tab(chrome, touch=False) as page:
		state = state_of(page, SPREAD)
		assert (state["shape"], state["count"]) == ("spread", "4 at work, 1 to answer")
		assert state["projects"] == ["Dream", "boutique", "guide", "site"]
		assert state["status"] == {"site": "work", "cart": "work", "orders": "ask", "guide": "done", "night": "work"}
		assert state["site"] == ["Site vitrine", "12 min", "Refait le menu", "Fable 5.2 High, PC", "1 of 3"]
		# The branches flow to the four sessions at work, through their three projects
		assert state["flowing"] == 7

		# The wheel glides to its zoom, as on a mind map, and the button shows every session again
		before = page.run(SCALE)
		assert isinstance(before, float | int)
		x, y = page.middle("document.getElementById('live-board')")
		page.call("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": 0, "deltaY": -400})
		eventually(lambda: page.run(f"{SCALE} > {before * 2.5}"), "the map to reach its zoom")
		assert page.run("document.getElementById('live-zoom-level').textContent !== '100%'")
		page.run("document.getElementById('live-fit').click()")
		eventually(lambda: page.run(f"Math.abs({SCALE} - {before}) < 0.01"), "the map to show every session again")

		page.press("document.querySelector('#live-nodes [data-session=site]')")
		assert state_of(page, PANEL) == {
			"title": "Site vitrine", "idea": "Boutique > Menu", "letters": ["From Tests du panier: Le panier passe ses tests."],
			"steps": ["completed Lire la maquette", "in_progress Refait le menu", "pending Tester sur téléphone"],
		}
		page.run("document.querySelector('#live-panel textarea').focus()")
		page.type("Garde le logo")
		page.enter()
		assert page.run("window.__sent.at(-1)") == {"kind": "prompt", "conversation": "site", "text": "Garde le logo"}

		# A step that comes shows on its card at once
		tell(page, {"kind": "event", "conversation": "cart", "event": called(40, 0, "Bash", {"command": "pytest -x"})})
		told = "document.querySelector('#live-nodes [data-session=cart] .live-now').textContent.includes('-x')"
		eventually(lambda: page.run(told), "the card to tell the step")

		# A session that ended leaves a line, and takes a whole card again once it works
		size = "document.querySelector('#live-nodes [data-session=guide]').offsetHeight"
		assert page.run(size) == 40
		tell(page, {"kind": "event", "conversation": "guide", "event": called(41, 0, "Bash", {"command": "ls"})})
		eventually(lambda: page.run(f"{size} === 118"), "the session to take a whole card")
		assert page.run("window.__errors") == []


def test_a_session_at_work_shows_what_it_does_and_nothing_moves_where_it_should_not(chrome: Devtools) -> None:
	sign = "document.querySelector('#live-nodes [data-session={}] .live-sign').dataset.act"
	moving = "document.getElementById('live').getAnimations({ subtree: true }).filter((each) => each.playState === 'running').length"
	unlit = "document.querySelectorAll('#live-lines .flow').length - document.querySelectorAll('.live-run:has(.live-light)').length"
	with live_tab(chrome, touch=False) as page:
		signs = {session: page.run(sign.format(session)) for session in ("site", "cart", "orders", "guide", "night")}
		assert signs == {"site": "edited", "cart": "commands", "orders": "ask", "guide": "", "night": "used"}
		assert page.run(unlit) == 0, "a light on each branch that leads to a session at work"

		# A tool call goes up from the card to its project, then to the root, and leaves nothing behind
		tell(page, {"kind": "event", "conversation": "cart", "event": called(40, 0, "WebSearch", {"query": "prix"})})
		eventually(lambda: page.run("document.querySelectorAll('.live-spark').length === 2"), "the call to go up both branches")
		assert page.run(sign.format("cart")) == "web"
		eventually(lambda: page.run("!document.querySelector('.live-spark')"), "the call to reach the root")

		# Another page stills this one, which goes on once it shows again
		page.run("document.getElementById('close-live').click()")
		eventually(lambda: page.run(f"{moving} === 0"), "the page left to rest")
		page.run("document.querySelector('#views [data-view=live]').click()")
		eventually(lambda: page.run(f"{moving} > 7"), "the page to move again")

		page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
		tell(page, {"kind": "event", "conversation": "cart", "event": called(41, 0, "Read", {"file_path": "a.md"})})
		eventually(lambda: page.run(f"{sign.format('cart')} === 'read' && {moving} === 0"), "the page to hold still")
		assert page.run("window.__errors") == []


@pytest.mark.parametrize(("width", "height"), [(1133, 744), (390, 844), (844, 390), (1440, 900)])
def test_the_activity_button_lists_what_happened_newest_first_and_leads_to_each_session(
	chrome: Devtools, width: int, height: int,
) -> None:
	touch = width != 1440
	lines = "[...document.querySelectorAll('#live-journal .live-event')]"
	rect = "getBoundingClientRect()"
	with live_tab(chrome, touch=touch) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": touch})
		page.frames()
		# The sessions go down to the bottom of the page
		assert page.run(f"document.querySelector('.live-area').{rect}.bottom === document.getElementById('live').{rect}.bottom")

		page.press("document.getElementById('live-activity')")
		assert page.run(f"{lines}.map((line) => line.querySelector('strong').textContent)") == [
			"Tests du panier writes to Site vitrine", "Import des commandes asks", "Traduction du guide is done",
			"Sauvegarde is done", "Traduction du guide starts",
		]
		assert page.run(f"{lines}.every((line) => line.{rect}.height < 45 && line.scrollHeight <= line.clientHeight)"), "one line each"
		# A panel slides in: a press waits for it to rest, or lands beside what it aims at
		rest = "!document.getElementById('{}').getAnimations().length"
		eventually(lambda: page.run(rest.format("live-journal")), "the journal to rest")
		# At the right, which an upright phone has as a sheet at the bottom
		edges = f"""((panel, area) => [
			panel.left > area.left, Math.abs(panel.right - area.right) <= 1, Math.abs(panel.bottom - area.bottom) <= 1,
		])(document.getElementById('live-journal').{rect}, document.querySelector('.live-area').{rect})"""
		assert page.run(edges) == [width > 760, True, True]

		page.press(f"{lines}[0]")
		assert page.run("document.querySelector('#live-panel h2').textContent") == "Tests du panier"
		assert page.run("document.getElementById('live-journal').hidden")
		eventually(lambda: page.run(rest.format("live-panel")), "the panel of the session to rest")
		page.press("document.querySelector('#live-panel .icon')")
		assert page.run("!document.getElementById('live-journal').hidden"), "the journal back once the session is closed"

		page.press("document.getElementById('live-activity')")
		assert page.run("document.getElementById('live-journal').hidden")
		# A session the view does not hold opens its conversation
		page.press("document.getElementById('live-activity')")
		eventually(lambda: page.run(rest.format("live-journal")), "the journal to rest again")
		page.press(f"{lines}[3]")
		eventually(lambda: page.run("document.getElementById('live').hidden"), "the conversation")
		assert page.run("window.__errors") == []


def test_a_phone_opens_the_sessions_in_a_column_with_the_map_a_press_away(chrome: Devtools) -> None:
	with live_tab(chrome, touch=True) as page:
		assert page.run("document.getElementById('live').dataset.shape") == "column"
		assert page.run("document.querySelector('#live-column .live-card').getBoundingClientRect().width > 300")
		page.press("document.querySelector('#live-column [data-session=orders]')")
		assert page.run("document.querySelector('#live-panel .live-ask p').textContent") == "Vider la table des commandes"
		# The panel comes up from the bottom of the sessions, where it then rests
		bottom = "getBoundingClientRect().bottom"
		rests = f"document.getElementById('live-panel').{bottom} === document.querySelector('.live-area').{bottom}"
		eventually(lambda: page.run(rests), "the panel to rest at the bottom")

		page.press("document.querySelector('#live-panel .icon')")
		page.press("document.querySelector('#live-shape [data-shape=spread]')")
		eventually(lambda: page.run("document.querySelectorAll('#live-nodes .live-card').length === 5"), "the map of the sessions")
		assert page.run("document.getElementById('live-column').hidden && !window.__errors.length")
		# The zoom leaves the top to the switches, which a phone is too narrow to show beside it
		box = "getBoundingClientRect()"
		assert page.run(f"document.getElementById('live-zoom').{box}.top > document.querySelector('.live-switches').{box}.bottom")


def test_a_phone_turned_on_its_side_keeps_the_layout_of_a_phone(chrome: Devtools) -> None:
	shown = "((id) => getComputedStyle(document.getElementById(id)).display !== 'none')"
	with live_tab(chrome, touch=True) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 844, "height": 390, "deviceScaleFactor": 3, "mobile": True})
		page.frames()
		assert (page.run(f"{shown}('views')"), page.run(f"{shown}('menu')"), page.run(f"{shown}('open-live')")) == (False, True, True)
		# The drawer waits off the screen and the page takes its whole width
		assert page.run("document.getElementById('drawer').getBoundingClientRect().right <= 0")
		assert page.run("document.getElementById('live').getBoundingClientRect().width === innerWidth")

		# The map shows its cards under the switches and the zoom, and the panel of one opens beside it
		page.press("document.querySelector('#live-shape [data-shape=spread]')")
		top = "getBoundingClientRect().top"
		clear = f"""(() => {{
			const band = document.querySelector(".live-switches").getBoundingClientRect().bottom;
			const cards = [...document.querySelectorAll("#live-nodes .live-card")];
			return cards.length === 5 && cards.every((card) => card.{top} >= band);
		}})()"""
		eventually(lambda: page.run(clear), "the cards to sit under the switches")
		page.press("document.querySelector('#live-nodes [data-session=site]')")
		assert page.run(f"document.getElementById('live-panel').{top} === document.querySelector('.live-area').{top}")

		# The drawer has the conversations beside the sister sessions
		page.run("document.getElementById('drawer').classList.add('open')")
		left = "getBoundingClientRect().left"
		assert page.run(f"document.getElementById('list').{left} > document.getElementById('children').{left}")
		assert page.run("window.__errors") == []


@pytest.mark.parametrize("shape", ["spread", "column"])
def test_the_cross_of_a_session_that_ended_takes_it_out_of_the_view(chrome: Devtools, shape: str) -> None:
	cross = "document.querySelector('#live [data-session={}] .live-dismiss')"
	with live_tab(chrome, touch=shape == "column") as page:
		assert page.run(f"getComputedStyle({cross.format('site')}).display") == "none"
		page.press(cross.format("guide"))
		assert page.run("window.__sent.at(-1)") == {"kind": "dismiss", "conversation": "guide"}
		assert page.run("document.getElementById('live-panel').hidden")

		tell(page, {"kind": "dismissed", "conversation": "guide"})
		eventually(lambda: page.run("document.querySelectorAll('#live .live-card').length === 4"), "the session to leave the view")
		assert page.run("window.__errors") == []


def test_a_session_shows_on_the_idea_it_works_on_and_the_user_gives_it_another(chrome: Devtools) -> None:
	worker = "document.querySelector('.idea[data-id=menu] .idea-worker')"
	with live_tab(chrome, touch=False) as page:
		page.press("document.querySelector('#live-nodes [data-session=site]')")
		act(page, "Show in the mind map")
		eventually(lambda: page.run(f"Boolean({worker})"), "the map to show the session on its idea")
		assert page.run(f"{worker}.textContent") == "Site vitrine"
		assert page.run("document.querySelector('.idea[data-id=menu]').classList.contains('selected')")

		# The session on the idea leads back to its panel, where the user picks another idea for it
		page.run(RESTED)
		page.press(worker)
		eventually(lambda: page.run("!document.querySelector('#live[hidden], #live-panel[hidden]')"), "the panel of the session")
		act(page, "Change")
		eventually(lambda: page.run("!document.getElementById('map-hint').hidden"), "the map to ask for the idea")
		page.run(RESTED)
		page.press("document.querySelector('.idea[data-id=cart]')")
		assert page.run("window.__sent.at(-1)") == {"kind": "work", "conversation": "site", "map": "shop", "idea": "cart"}
		assert page.run("!document.getElementById('live').hidden && document.getElementById('map-hint').hidden")

		# What the hub then tells moves the session to that idea
		tell(page, {"kind": "work", "conversation": "site", "map": "shop", "idea": "cart"})
		page.run("document.querySelector('#views [data-view=maps]').click()")
		eventually(lambda: page.run("Boolean(document.querySelector('.idea[data-id=cart] .idea-worker'))"), "the session on that idea")
		assert page.run("!document.querySelector('.idea[data-id=menu] .idea-worker') && !window.__errors.length")


def test_the_dream_is_a_night_whose_moon_fills_and_whose_proposals_light_stars(chrome: Devtools) -> None:
	with live_tab(chrome, touch=False) as page:
		page.press("document.querySelector('#live-scene [data-scene=dream]')")
		night = state_of(page, NIGHT)
		assert night["stage"] == "Step 4 of 6"
		assert night["steps"] == [
			"done Prepare the digests", "done Read the digests", "done Group the findings", "now Propose", "next Write the report",
			"next Note where to go on",
		]
		assert (night["readers"], night["stars"]) == (2, ["Fusionner deux mémoires", "Retirer une règle périmée"])
		assert 0.5 < float(str(night["lit"])) < 0.7

		# A proposal that comes lights a star at once
		proposed = called(50, 0, "mcp__clairechan__dream_propose", {"summary": "Écrire un skill"})
		tell(page, {"kind": "event", "conversation": "night", "event": proposed})
		eventually(lambda: page.run("document.querySelectorAll('.dream-star').length === 3"), "the third star")
		assert page.run("document.querySelector('.dream-star.fresh').title === 'Écrire un skill' && !window.__errors.length")

