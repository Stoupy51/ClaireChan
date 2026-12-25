""" The mind maps the PWA edits and the sessions read and change through the hub's MCP tools (`tools.py`),
every page told each change as it is made, so that a map is the same on every device. """
# Imports
import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Annotated

import msgspec
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from starlette.requests import HTTPConnection

from clairechan.hub import security, to_client
from clairechan.hub.maps import mindmeister
from clairechan.hub.store import FILE_BYTES, Device
from clairechan.hub.store.maps import AnyChange, Idea
from clairechan.hub_protocol.pictures import IMAGE_CHARS, IMAGE_TYPES
from clairechan.hub_protocol.to_runner import Picture

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
CHANGES_BYTES: int = 5_000_000
""" The largest batch of changes, a pasted branch included. """
EXPORT_BYTES: int = 20_000_000
""" The largest MindMeister export the hub imports. """


# Classes
class Created(msgspec.Struct, frozen=True):
	title: str


class Batch(msgspec.Struct, frozen=True):
	""" Changes a page made at once, which its undo takes back at once, named by the page so that it knows its own echo. """
	changes: list[AnyChange]
	batch: str = ""


# Functions
async def change(hub: Hub, map_id: str, changes: list[AnyChange], device: str, batch: str = "") -> tuple[int, list[AnyChange]]:
	""" Makes changes to a map, kept in its history as `device`'s, and tells every page, with the list of maps,
	whose titles and sizes they may change.

	Raises:
		KeyError: The hub has no such map.
		ValueError: A change cannot be made, none of them being kept then.
	"""
	revision, made = hub.store.change_map(map_id, changes, device, batch)
	if not made:
		return revision, made
	await hub.broadcast(to_client.MapChanged(map=map_id, revision=revision, changes=made, batch=batch))
	await hub.broadcast(to_client.Maps(maps=hub.store.maps()))
	return revision, made


async def create(hub: Hub, ideas: list[Idea]) -> str:
	""" Keeps a new map, tells every page, and gives its id. """
	mind_map = hub.store.create_map(ideas)
	await hub.broadcast(to_client.Maps(maps=hub.store.maps()))
	return mind_map.id


def client_of(authorize: Callable[[HTTPConnection, str], Device | None]) -> Callable[[Request], Awaitable[Device]]:
	""" The dependency that gives the client a request comes from, answering 401 to any other token. """
	# Without `async`, FastAPI would call it in another thread, while the loop uses the same database connection
	async def client(request: Request) -> Device:
		if device := authorize(request, "client"):
			return device
		raise HTTPException(401, "unauthorized")
	return client


def add_maps(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Where the PWA lists, creates, imports and deletes the maps. """
	router = APIRouter(dependencies=[Depends(client_of(authorize))])

	@router.get("/api/maps")
	async def listing() -> Response:
		return Response(msgspec.json.encode(hub.store.maps()), media_type="application/json", headers={"Cache-Control": "no-store"})

	@router.post("/api/maps")
	async def new_map(request: Request) -> Response:
		created = await security.decoded(request, 10_000, Created)
		if isinstance(created, Response):
			return created
		return JSONResponse({"id": await create(hub, [Idea(id="root", title=created.title.strip())])})

	@router.post("/api/maps/import")
	async def import_map(request: Request) -> Response:
		data = await security.body_of(request, EXPORT_BYTES)
		if data is None:
			return JSONResponse({"error": "too long"}, status_code=413)
		try:
			ideas = mindmeister.ideas_of(data)
		except msgspec.DecodeError as error:
			return JSONResponse({"error": f"Not a MindMeister export: {error}"}, status_code=400)
		return JSONResponse({"id": await create(hub, ideas)})

	@router.get("/api/maps/{map_id}/sketch")
	async def sketch(map_id: str) -> Response:
		mind_map = hub.store.mind_map(map_id)
		if mind_map is None:
			return JSONResponse({"error": "no such map"}, status_code=404)
		return Response(msgspec.json.encode(mind_map.sketch()), media_type="application/json", headers={"Cache-Control": "no-store"})

	@router.delete("/api/maps/{map_id}")
	async def delete(map_id: str) -> Response:
		if hub.store.delete_map(map_id):
			await hub.broadcast(to_client.Maps(maps=hub.store.maps()))
		return Response(status_code=204)

	@router.post("/api/maps/{map_id}/restore")
	async def restore(map_id: str) -> Response:
		if hub.store.restore_map(map_id):
			await hub.broadcast(to_client.Maps(maps=hub.store.maps()))
		return Response(status_code=204)

	app.include_router(router)


def add_edits(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Where the PWA reads a map, now or at a revision of its history, changes it and keeps the pictures of its ideas.
	A change answers 409 with the reason when it cannot be made, and the page then reads the map again. """
	client = client_of(authorize)
	router = APIRouter(dependencies=[Depends(client)])

	@router.get("/api/maps/{map_id}")
	async def read(map_id: str, revision: int | None = None) -> Response:
		mind_map = hub.store.mind_map(map_id) if revision is None else hub.store.past_map(map_id, revision)
		if mind_map is None:
			return JSONResponse({"error": "no such map or revision"}, status_code=404)
		return Response(msgspec.json.encode(mind_map), media_type="application/json", headers={"Cache-Control": "no-store"})

	@router.get("/api/maps/{map_id}/history")
	async def history(map_id: str) -> Response:
		versions = msgspec.json.encode(hub.store.history(map_id))
		return Response(versions, media_type="application/json", headers={"Cache-Control": "no-store"})

	@router.post("/api/maps/{map_id}/changes")
	async def changes(map_id: str, request: Request, device: Annotated[Device, Depends(client)]) -> Response:
		batch = await security.decoded(request, CHANGES_BYTES, Batch)
		if isinstance(batch, Response):
			return batch
		try:
			revision, _made = await change(hub, map_id, batch.changes, device.name, batch.batch)
		except KeyError:
			return JSONResponse({"error": "no such map"}, status_code=404)
		except ValueError as error:
			return JSONResponse({"error": str(error)}, status_code=409)
		return JSONResponse({"revision": revision})

	@router.post("/api/map-images")
	async def picture(request: Request) -> Response:
		image = await security.decoded(request, IMAGE_CHARS + 1000, Picture)
		if isinstance(image, Response):
			return image
		if image.type not in IMAGE_TYPES:
			return JSONResponse({"error": f"{image.type} is not a picture the hub keeps"}, status_code=415)
		return JSONResponse({"name": hub.store.keep_image(image.type, image.data)})

	app.include_router(router)


def add_attachments(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Where the PWA sends the files it attaches to the ideas, and reads them back. """
	router = APIRouter(dependencies=[Depends(client_of(authorize))])

	@router.post("/api/map-files")
	async def attach(request: Request) -> Response:
		data = await security.body_of(request, FILE_BYTES)
		if data is None:
			return JSONResponse({"error": f"larger than {FILE_BYTES // 1_000_000} MB"}, status_code=413)
		try:
			return JSONResponse({"file": await asyncio.to_thread(hub.store.keep_attachment, data)})
		except ValueError as error:
			return JSONResponse({"error": str(error)}, status_code=507)

	@router.get("/api/map-files/{name}")
	async def attached(name: str) -> Response:
		path = hub.store.attachment(name)
		if path is None:
			return Response(status_code=404)
		# Never a type the browser would open as a page of the hub
		headers = {"Cache-Control": "private, max-age=31536000", "Content-Disposition": "attachment"}
		return FileResponse(path, media_type="application/octet-stream", headers=headers)

	app.include_router(router)

