""" How the tests load the page: again when it lacks a file, and over a few connections, which a busy CI runner may run out of. """
# Imports
import socket

import pytest
from pwa_pages import LACKING, Devtools, PageServer, loaded, serve
from test_pwa_gestures import opened
from test_pwa_page import MOCK
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser


# Functions
def test_a_page_that_lacks_a_file_is_loaded_again_at_the_same_address(chrome: Devtools) -> None:
	server = serve({}, MOCK)
	address = f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1"
	with opened(chrome, server) as page:
		page.call("Network.enable")
		page.call("Network.setBlockedURLs", {"urls": ["*/markdown.js"]})
		page.call("Page.navigate", {"url": address})
		eventually(lambda: page.run(LACKING), "the page to end its load without the file")

		page.call("Network.setBlockedURLs", {"urls": []})
		loaded(page, address)


def test_a_page_loads_all_its_files_over_the_few_connections_chrome_keeps_open(
	chrome: Devtools, monkeypatch: pytest.MonkeyPatch,
) -> None:
	connections: list[object] = []
	accept = PageServer.process_request

	def accepted(server: PageServer, request: socket.socket, address: tuple[str, int]) -> None:
		connections.append(address)
		accept(server, request, address)

	monkeypatch.setattr(PageServer, "process_request", accepted)
	server = serve({}, MOCK)
	with opened(chrome, server) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf")
		files = page.run("performance.getEntriesByType('resource').length")
	assert isinstance(files, int) and len(connections) < 10 < files

