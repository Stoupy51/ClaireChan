""" Web Push notifications of the replies and permission requests, sent to the devices whose browser subscribed. """
# Imports
import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection
from stouputils.typing import JsonDict

from clairechan.hub import security
from clairechan.hub.push import notification
from clairechan.hub.store import Device, Store

if TYPE_CHECKING:
	pass

# Constants
PUSH_SERVICES: tuple[str, ...] = (
	"fcm.googleapis.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com",
)
""" The push services of the browsers, the only hosts a subscription's endpoint may name, with their subdomains:
the hub posts to it, which must never reach a machine of its own networks. """
PUSH_BYTES: int = 64_000
""" The largest push subscription read, a few hundred bytes in fact. """


# Classes
class Notifier(Protocol):
	""" Sends Web Push notifications, as `hub.push.Pusher` does. """
	@property
	def public_key(self) -> str: ...
	def send(self, subscription: JsonDict, payload: JsonDict) -> bool: ...


class Notifications:
	""" Notifies the subscribed devices of each reply and permission request, on threads, so that nothing waits for a push service. """
	def __init__(self, store: Store, notifier: Notifier) -> None:
		self.store, self.notifier = store, notifier
		self.sending: set[asyncio.Task[None]] = set()
		self.name = ""
		""" Her name as the PC last told it, the title of a conversation that has none, empty for Claire's. """

	def on_event(self, message: JsonDict) -> None:
		conversation = self.store.conversation(message["conversation"])
		if conversation is None or message.get("type") not in ("reply", "asked"):
			return
		asking = message["type"] == "asked"
		text = "" if asking else str(message.get("text") or "")
		tool = notified_tool(message) if asking else ""
		task = asyncio.create_task(self.send(notification(conversation.title or self.name, text, conversation.id, tool)))
		self.sending.add(task)
		task.add_done_callback(self.sending.discard)

	async def send(self, payload: JsonDict) -> None:
		for subscription in self.store.subscriptions():
			if not push_service(str(subscription.get("endpoint", ""))):
				continue
			if not await asyncio.to_thread(self.notifier.send, subscription, payload):
				self.store.unsubscribe(str(subscription["endpoint"]))


# Functions
def notified_tool(message: JsonDict) -> str:
	""" The tool a permission request's notification names: an MCP tool by its readable name and its server.

	>>> notified_tool({"tool": "mcp__chat__send_message", "detail": {"tool": "Send message", "server": "chat"}})
	'Send message (chat)'
	>>> notified_tool({"tool": "Bash", "detail": {"tool": "Run a command", "server": ""}})
	'Bash'
	"""
	detail: JsonDict = message.get("detail") or {}
	if detail.get("server"):
		return f"{detail['tool']} ({detail['server']})"
	return str(message.get("tool", ""))


def push_service(endpoint: str) -> bool:
	""" Whether a subscription's endpoint is on a browser's push service, over https.

	>>> push_service("https://fcm.googleapis.com/fcm/send/abc"), push_service("https://web.push.apple.com/QG")
	(True, True)
	>>> push_service("https://10.8.0.1/x"), push_service("http://fcm.googleapis.com/x")
	(False, False)
	>>> push_service("https://fcm.googleapis.com.example.org/x"), push_service("https://evilpush.apple.com/x")
	(False, False)
	"""
	parts = urlsplit(endpoint)
	host = (parts.hostname or "").lower()
	return parts.scheme == "https" and any(host == service or host.endswith(f".{service}") for service in PUSH_SERVICES)


def add_notifications(
	app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], store: Store, notifier: Notifier,
) -> None:
	""" Where a client's browser takes the hub's key, then subscribes to its notifications or ends them. """
	@app.get("/api/push/key")
	async def push_key(connection: HTTPConnection) -> JSONResponse:
		if authorize(connection, "client") is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		return JSONResponse({"key": notifier.public_key})

	@app.post("/api/push")
	async def subscribe(request: Request) -> Response:
		if (device := authorize(request, "client")) is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		subscription = await security.json_of(request, PUSH_BYTES)
		if isinstance(subscription, Response):
			return subscription
		if not push_service(str(subscription.get("endpoint", ""))):
			return JSONResponse({"error": "not a push service"}, status_code=400)
		store.subscribe(device.id, subscription)
		return Response(status_code=204)

	@app.delete("/api/push")
	async def unsubscribe(request: Request) -> Response:
		if authorize(request, "client") is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		subscription = await security.json_of(request, PUSH_BYTES)
		if isinstance(subscription, Response):
			return subscription
		store.unsubscribe(str(subscription.get("endpoint", "")))
		return Response(status_code=204)

