""" The interface of the hub's page on a tablet, a wide screen under a finger, in a headless Chrome. """
# Imports
import pytest
from pwa_pages import Devtools
from test_pwa_interface import CROWDED, box, chrome, hub_page

__all__ = ["chrome"]

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser


# Functions
def test_a_tablet_gives_its_menu_to_the_conversations_and_wastes_no_room_at_its_bottom(chrome: Devtools) -> None:
	with hub_page(chrome, {}, mock=CROWDED + 'localStorage.removeItem("claire.childHeight");') as tablet:
		# An iPad mini held sideways, between its status bar and its home bar
		tablet.call("Emulation.setDeviceMetricsOverride", {"width": 1133, "height": 744, "deviceScaleFactor": 2, "mobile": True})
		tablet.call("Emulation.setSafeAreaInsetsOverride", {"insets": {"top": 24, "bottom": 20}})
		tablet.frames()

		rows = "[...document.querySelectorAll('#list .item')]"
		end = "document.getElementById('list').getBoundingClientRect().bottom"
		assert tablet.run(f"{rows}.filter((each) => each.getBoundingClientRect().bottom <= {end}).length >= 7")
		for last in ("document.querySelector('.composer')", "document.getElementById('usage')"):
			assert 12 <= 744 - box(tablet, last)["bottom"] <= 16, f"{last} ends just over the home bar"

		account = "document.querySelector('#usage .account')"
		reset = f"!!{account}.querySelector('time').offsetParent"
		assert box(tablet, account)["height"] < 30 and not tablet.run(reset), "an account on one line"
		tablet.press(f"{account}.querySelector('.meter')")
		assert tablet.run(reset), "a tap unfolds when its limits reset"

