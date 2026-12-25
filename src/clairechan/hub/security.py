""" Who may reach the hub: the networks and tokens its endpoints check, the bodies it reads and the headers it answers with. """
# Imports
import ipaddress
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

import msgspec
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan.hub.store import Device, Store

if TYPE_CHECKING:
	pass

# Constants
SECURITY_HEADERS: dict[str, str] = {
	"Content-Security-Policy": (
		"default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
		"frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
	),
	"X-Content-Type-Options": "nosniff",
	"Referrer-Policy": "no-referrer",
	"Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
	"Strict-Transport-Security": "max-age=31536000",
}
UNAUTHORIZED: int = 4401
""" The WebSocket close code of an unknown token, a device of the wrong role, or an address outside the networks of `hub.toml`. """
UPGRADE_REQUIRED: int = 4426
""" The WebSocket close code of a runner that announces another version of the protocol than the hub's, or none:
its reason names both versions, and the one that is behind must be updated. """


# Functions
def device_of(
	store: Store, connection: HTTPConnection, role: str, allowed: list[ipaddress.IPv4Network | ipaddress.IPv6Network],
) -> Device | None:
	""" The device a request comes from, None unless it comes from an allowed network with a token of `role`:
	in the `Authorization` header, or the `token` query parameter of a browser's WebSocket only, which cannot set headers. """
	if not connection.client or not inside(connection.client.host, allowed):
		return None
	token = connection.headers.get("authorization", "").removeprefix("Bearer ").strip()
	if not token and connection.scope["type"] == "websocket":
		token = connection.query_params.get("token", "")
	device = store.device(token) if token else None
	return device if device and device.role == role else None


def inside(host: str, allowed: list[ipaddress.IPv4Network | ipaddress.IPv6Network]) -> bool:
	""" Whether an address belongs to one of the allowed networks.

	>>> vpn = [ipaddress.ip_network("10.8.0.0/24")]
	>>> inside("10.8.0.6", vpn), inside("192.168.1.14", vpn), inside("testclient", vpn)
	(True, False, False)
	"""
	try:
		address = ipaddress.ip_address(host)
	except ValueError:
		return False
	return any(address in network for network in allowed)


async def body_of(request: Request, limit: int) -> bytes | None:
	""" A request's body, None once it says or turns out to be longer than `limit` bytes, read no further then. """
	declared = request.headers.get("content-length", "")
	if declared.isdigit() and int(declared) > limit:
		return None
	body = bytearray()
	async for chunk in request.stream():
		body += chunk
		if len(body) > limit:
			return None
	return bytes(body)


async def decoded[T](request: Request, limit: int, into: type[T]) -> T | Response:
	""" A request's body as JSON of the type `into`, or the answer to a body too long (413) or that is not one (400),
	which names the field that is not what the type holds. """
	body = await body_of(request, limit)
	if body is None:
		return JSONResponse({"error": "too long"}, status_code=413)
	try:
		return msgspec.json.decode(body, type=into)
	except msgspec.DecodeError as error:
		return JSONResponse({"error": str(error)}, status_code=400)


def add_tokens(app: FastAPI, store: Store, authorize: Callable[[HTTPConnection, str], Device | None]) -> None:
	""" Where a client renews its token, the former one ending at once, or revokes it, as the PWA does when it forgets it. """
	@app.post("/api/token")
	async def renew(connection: HTTPConnection) -> JSONResponse:
		if (device := authorize(connection, "client")) is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		token = store.renew(device)
		expires = time.time() + store.lifetime if store.lifetime else 0
		return JSONResponse({"token": token, "expires": expires}, headers={"Cache-Control": "no-store"})

	@app.delete("/api/token")
	async def revoke(connection: HTTPConnection) -> Response:
		if (device := authorize(connection, "client")) is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		store.revoke(device.id)
		return Response(status_code=204)


def add_headers(app: FastAPI) -> None:
	""" Gives every answer the headers that let the PWA's page run only its own files and talk only to the hub,
	but those the answer sets itself. """
	@app.middleware("http")
	async def secure(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
		response = await call_next(request)
		for name, value in SECURITY_HEADERS.items():
			response.headers.setdefault(name, value)
		return response

