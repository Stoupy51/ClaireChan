""" What Enter does in the boxes a message is written in, on a screen keyboard and on a physical one, in a headless Chrome. """
# Imports
import json

import pytest
from pwa_pages import Devtools
from test_pwa_gestures import Gestures
from test_pwa_interface import chrome, hub_page
from test_pwa_live import live_tab

__all__ = ["chrome"]

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
COMPOSER: str = "document.getElementById('text')"
PANEL: str = "document.querySelector('#live-panel textarea')"
IPHONE: tuple[int, int] = (390, 844)
IPAD: tuple[int, int] = (1180, 820)


# Functions
def prompts(page: Gestures) -> object:
	return page.run("(window.__sent || []).filter((each) => each.kind === 'prompt').map((each) => each.text)")


def cover(page: Gestures, pixels: int) -> None:
	""" What Safari tells of a keyboard over the page: the visual viewport loses `pixels`, the layout none. """
	page.run(f"Object.defineProperty(visualViewport, 'height', {{ configurable: true, value: innerHeight - {pixels} }})")


def write_two_lines(page: Gestures, box: str, *, code: str, shift: bool) -> None:
	page.run(f"{box}.focus()")
	page.type("One")
	page.enter(code=code, shift=shift)
	page.type("Two")
	assert (page.run(f"{box}.value"), prompts(page)) == ("One\nTwo", [])


@pytest.mark.parametrize(("code", "covered"), [("", 0), ("Enter", 336)], ids=["unnamed key", "covered page"])
@pytest.mark.parametrize("size", [IPHONE, IPAD], ids=["iphone", "ipad"])
def test_enter_of_a_screen_keyboard_makes_a_new_line_and_the_button_sends(
	chrome: Devtools, size: tuple[int, int], code: str, covered: int,
) -> None:
	with hub_page(chrome, {}) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": size[0], "height": size[1], "deviceScaleFactor": 2, "mobile": True})
		page.frames()
		cover(page, covered)
		one_line = page.run(f"{COMPOSER}.offsetHeight")
		write_two_lines(page, COMPOSER, code=code, shift=False)
		assert page.run(f"{COMPOSER}.offsetHeight > {json.dumps(one_line)}"), "the box shows both lines"
		page.press("document.getElementById('send')")
		assert prompts(page) == ["One\nTwo"]


@pytest.mark.parametrize("touch", [False, True], ids=["pc", "ipad with a keyboard"])
def test_enter_of_a_physical_keyboard_sends_and_shift_enter_makes_a_new_line(chrome: Devtools, *, touch: bool) -> None:
	with hub_page(chrome, {}, touch=touch) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": IPAD[0], "height": IPAD[1], "deviceScaleFactor": 2, "mobile": touch})
		page.frames()
		cover(page, 70 if touch else 0)  # The bar of shortcuts of an iPad
		write_two_lines(page, COMPOSER, code="Enter", shift=True)
		page.enter()
		assert prompts(page) == ["One\nTwo"]


def test_the_box_of_the_live_tab_takes_a_new_line_from_a_screen_keyboard(chrome: Devtools) -> None:
	with live_tab(chrome, touch=True) as page:
		page.run("document.querySelector('#live .live-card').click()")
		write_two_lines(page, PANEL, code="", shift=False)

