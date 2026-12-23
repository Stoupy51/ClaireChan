""" The videos a reply of the phone page names, in a real browser: their buttons and the player they open. """
# Imports
import pytest
from pwa_pages import QUESTIONS_MOCK, Devtools, loaded, serve
from test_pwa_gestures import opened
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser


# Functions
def test_a_video_a_reply_names_plays_from_its_button(chrome: Devtools) -> None:
	text = (
		"Filmé : `runs/démo 2.mp4`, [la longue](out/long.webm) et D:\\clips\\Ma video.mov."
		" Encore long.webm, mais pas https://example.com/x.mp4."
	)
	api: dict[str, object] = {
		"/api/conversations/c1/events": [{"id": 1, "kind": "reply", "text": text, "at": 1}],
		# The stand-in hub serves JSON alone, which is enough for the player to open on what it fetched
		"/api/conversations/c1/video?path=runs": {"film": True},
	}
	server = serve(api, QUESTIONS_MOCK)
	with opened(chrome, server) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/")
		buttons = "[...document.querySelectorAll('.msg.hers button.video')]"
		eventually(lambda: page.run(f"{buttons}.length"), "the buttons of the videos")
		assert page.run(f"{buttons}.map((each) => each.textContent)") == ["▶ démo 2.mp4", "▶ long.webm", "▶ Ma video.mov"]

		page.press(f"{buttons}[0]")
		eventually(lambda: page.run("document.querySelector('dialog.player[open] video')?.src.startsWith('blob:')"), "the player")

		page.press("document.querySelector('dialog.player button')")
		page.press(f"{buttons}[1]")
		eventually(lambda: page.run(f"{buttons}[1].textContent.startsWith('long.webm: ')"), "why the video does not come")

