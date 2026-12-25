""" The interface of the hub's page on a tablet, a wide screen under a finger, in a headless Chrome. """
# Imports
import pytest
from pwa_pages import QUESTIONS_MOCK, Devtools
from test_pwa_interface import box, chrome, hub_page

__all__ = ["chrome"]

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
DRAWER: str = QUESTIONS_MOCK + """
const session = (id, title, child, age) => (
	{ id, title, child, runner: "pc", account: "", updated: Date.now() / 1000 - age, cwd: "", session: "" }
);
["ClaireChan", "Code review", "Mesure la charge des sessions", "Skins", "Mind maps"].forEach((title, place) => {
	hello.conversations.push(session(`t${place}`, title, "", 60 * place));
});
["Notes de la version", "Regarde les erreurs des tests", "Raccourcis"].forEach((title, place) => {
	hello.conversations.push(session(`y${place}`, title, "", 86400 + 60 * place));
});
["Voix japonaise", "Hub vidéos et lignes", "Tests du runner"].forEach((title, place) => {
	hello.conversations.push(session(`s${place}`, title, "running", 60 * place));
});
const resets = { five_hour: Date.now() / 1000 + 6600, seven_day: Date.now() / 1000 + 140000 };
const labels = { plus: "ChatGPT Plus", max: "Claude Max", pro: "Claude Pro" };
hello.accounts = { names: Object.keys(labels), preferred: "max", labels, versions: {} };
hello.limits = {
	plus: { used: { five_hour: 0.01, seven_day: 0.71 }, resets },
	max: { used: { five_hour: 1, seven_day: 0.13 }, resets },
	pro: { used: { five_hour: 0.12, seven_day: 0.02 }, resets },
};
hello.voice = "t0";
hello.busy = ["t0", "t1"];
localStorage.setItem("claire.children", "1");
localStorage.removeItem("claire.childHeight");
"""
""" The menu of an assistant at work: its conversations of two days, sister sessions and accounts. """


# Functions
@pytest.mark.parametrize(("width", "height"), [(1180, 775), (1133, 744)])
def test_a_tablet_gives_its_width_to_the_thread_and_its_menu_to_the_conversations(chrome: Devtools, width: int, height: int) -> None:
	with hub_page(chrome, {}, mock=DRAWER) as tablet:
		# Held sideways, between its status bar and its home bar
		tablet.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": True})
		tablet.call("Emulation.setSafeAreaInsetsOverride", {"insets": {"top": 24, "bottom": 20}})
		tablet.frames()

		assert box(tablet, "document.getElementById('drawer')")["width"] <= 240
		rows = "[...document.querySelectorAll('#list .item')]"
		end = "document.getElementById('list').getBoundingClientRect().bottom"
		assert tablet.run(f"{rows}.filter((each) => each.getBoundingClientRect().bottom <= {end}).length >= 6")
		for last in ("document.querySelector('.composer')", "document.getElementById('usage')"):
			assert 12 <= height - box(tablet, last)["bottom"] <= 16, f"{last} ends just over the home bar"

		cut = """[...document.querySelectorAll(
			'#new span, #list .label, #children .label, .account-name, .meter > span, .section-head > span')]
			.filter((each) => each.scrollWidth > each.clientWidth).map((each) => each.textContent)"""
		assert tablet.run(cut) == ["Mesure la charge des sessions", "Regarde les erreurs des tests"]

		# The names in a column as wide as the longest, the gauges from there to the edge, lined up
		assert tablet.run("""(() => {
			const box = (node) => node.getBoundingClientRect();
			const textEnd = (node) => {
				const range = document.createRange();
				range.selectNodeContents(node);
				return box(range).right;
			};
			const accounts = [...document.querySelectorAll('#usage .account')].map((each) => [...each.children]);
			const column = (place) => new Set(accounts.map((cells) => Math.round(box(cells[place]).left))).size;
			const gaps = accounts.map(([name, first]) => box(first).left - textEnd(name));
			const reach = box(document.getElementById('usage')).right - box(accounts[0][2]).right;
			return column(1) == 1 && column(2) == 1 && Math.min(...gaps) <= 12 && Math.max(...gaps) <= 24 && reach <= 6;
		})()""")

		account = "document.querySelector('#usage .account')"
		reset = f"!!{account}.querySelector('time').offsetParent"
		assert box(tablet, account)["height"] < 30 and not tablet.run(reset), "an account on one line"
		tablet.press(f"{account}.querySelector('.meter')")
		assert tablet.run(reset), "a tap unfolds when its limits reset"
		assert tablet.run(cut) == ["Mesure la charge des sessions", "Regarde les erreurs des tests"]

