""" The conversations a machine held before the hub, which its terminal token hands over. """
# Imports
import asyncio
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, cast

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection
from stouputils.typing import JsonDict

from clairechan.hub import security
from clairechan.hub.store import Conversation, Device, Store

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
IMPORT_BYTES: int = 256_000_000
""" The largest set of past sessions imported at once. """


# Functions
async def keep(hub: Hub, entries: list[JsonDict], *, refresh: bool = False) -> int:
	""" Keeps conversations held before the hub, such as a machine's past Claude Code sessions, and says how many changed:
	the new ones, and with `refresh` those whose transcript went on since, completed with what follows what the hub has. """
	added = await asyncio.to_thread(import_entries, hub.store.path, entries, refresh=refresh)
	if added:
		await hub.broadcast(hub.hello())
		for name in list(hub.runners):
			await hub.send_runner(name, hub.listing())
	return added


def import_entries(path: Path, entries: list[JsonDict], *, refresh: bool) -> int:
	""" What `keep` keeps, on a connection of its own and a transaction per conversation,
	so that the hub goes on relaying meanwhile. """
	store = Store(path)
	try:
		added = 0
		for entry in entries:
			if existing := store.conversation(entry["id"]):
				added += refresh and extend(store, existing, entry)
				continue
			conversation = Conversation(
				entry["id"], title=entry.get("title", ""), runner=entry.get("runner", ""), session=entry.get("session", ""),
				updated=float(entry.get("updated") or time.time()), cwd=entry.get("cwd", ""),
			)
			store.save(conversation)
			store.add_events(conversation.id, [(event["kind"], {"text": event["text"]}) for event in entry.get("events", [])])
			added += 1
		return added
	finally:
		store.db.close()


def extend(store: Store, conversation: Conversation, entry: JsonDict) -> bool:
	""" Adds the prompts and replies of a transcript that follow those the hub has, when the hub's are where it starts:
	a conversation that went on elsewhere since is left as it is. Says whether it added any. """
	events = [event for event in store.events(conversation.id) if event["kind"] in ("prompt", "reply")]
	kept = [(event["kind"], event.get("text", "")) for event in events]
	fresh = [(event["kind"], event["text"]) for event in entry.get("events", [])]
	# A reply taken while its turn still ran is only a text of the turn: the transcript's own replaces it
	if kept and kept[-1][0] == "reply" and fresh[: len(kept) - 1] == kept[:-1] and fresh[len(kept) - 1 : len(kept)] != kept[-1:]:
		store.delete_event(events[-1]["id"])
		kept.pop()
	if len(fresh) <= len(kept) or fresh[: len(kept)] != kept:
		return False
	store.add_events(conversation.id, [(kind, {"text": text}) for kind, text in fresh[len(kept):]])
	conversation.updated = max(conversation.updated, float(entry.get("updated") or 0))
	store.save(conversation)
	return True


def add_imports(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Keeps the past conversations of a machine, which its terminal token hands over. """
	@app.post("/api/import")
	async def import_conversations(request: Request) -> Response:
		if not authorize(request, "terminal"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		body = await security.json_of(request, IMPORT_BYTES)
		if isinstance(body, Response):
			return body

		if not isinstance(entries := body.get("conversations"), list):
			return JSONResponse({"error": "no conversations"}, status_code=400)
		added = await keep(hub, cast(list[JsonDict], entries), refresh=bool(body.get("refresh")))
		return JSONResponse({"added": added})

