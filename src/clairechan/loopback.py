""" The servers of this machine's loopback, each at a secret address. A named one keeps its port and secret from a start to the
next, so that a session which outlives the app finds it again. """
# Imports
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import msgspec
import stouputils as stp

from clairechan.paths import APP_DATA

# Constants
FOLDER: Path = APP_DATA
""" Where the addresses of the named servers are kept. """


# Classes
class Address(msgspec.Struct, frozen=True):
	token: str = msgspec.field(default_factory=lambda: secrets.token_urlsafe(24))
	port: int = 0
	""" 0 for any free one. """


class Exclusive(ThreadingHTTPServer):
	# With it, Windows lets a second program bind the port in use. Without it, Linux refuses a port for 1 min after its last request
	allow_reuse_address = sys.platform != "win32"


# Functions
def kept(name: str) -> Address:
	""" The address the server `name` had at its last start, a new one the first time or without a name. """
	file = FOLDER / f"{name}_address.json"
	return msgspec.json.decode(file.read_bytes(), type=Address) if name and file.exists() else Address()


def serve(handler: type[BaseHTTPRequestHandler], address: Address, name: str) -> ThreadingHTTPServer:
	""" Serves on a thread of its own at the port of `address`, or another one while a program holds it.
	A `name` keeps the port and the token for the next start. """
	try:
		server = Exclusive(("127.0.0.1", address.port), handler)
	except OSError:
		server = Exclusive(("127.0.0.1", 0), handler)
	if name:
		stp.json_dump({"token": address.token, "port": server.server_port}, FOLDER / f"{name}_address.json")
	threading.Thread(target=server.serve_forever, daemon=True).start()
	return server

