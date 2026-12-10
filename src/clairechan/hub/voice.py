""" The hub's voice: her replies said in Japanese for the phones that want them, translated by Haiku and synthesized by
an AivisSpeech Engine on the server's CPU, as her PC says them. """
# Imports
import asyncio
import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from fastapi import FastAPI, Response, WebSocket
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan.hub.store import Device
from clairechan.voice.japanese import Engine, spoken

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
RATE: int = 24000
""" Samples per second of the sound sent: enough for a voice, half the size of the engine's own rate. """
SYNTHESIS_S: float = 120.0
""" The longest a synthesis may take on a busy CPU before the phone gets its own voice instead. """
type Speaker = Callable[[str], bytes | None]
""" The WAV sound of a reply said in her voice, None when it cannot be said. """
VOICE_URL: str = "/api/conversations/{conversation_id}/events/{number}/voice"
""" Where a client fetches the WAV sound of a reply, said in Japanese in her voice. """
VOICES_KEPT: int = 32
""" The sounds of the last replies kept, for a phone that asks again or a second phone. """


# Classes
class HubVoice:
	""" Says a reply in Japanese as a WAV sound, one at a time, so that the server's CPU is not shared between two lines. """

	def __init__(self, engine: Engine, style: int, translate: Callable[[str], str]) -> None:
		""" Speaks in the engine's `style`, its first one when 0, the lines `translate` puts in Japanese. """
		self.engine, self.style, self.translate = engine, style, translate
		self.lock = threading.Lock()

	def rename(self, name: str) -> None:
		""" Has the translator translate the lines of the character called `name`, as the PC told the hub. """
		if callable(rename := getattr(self.translate, "rename", None)):
			rename(name)

	def __call__(self, text: str) -> bytes | None:
		""" The sound of the reply, None when the engine does not answer or nothing of the line is left to say. """
		with self.lock:
			if not self.engine.answers():
				LOG.info("No voice: the engine does not answer at %s", self.engine.api)
				return None
			japanese = spoken(text, self.translate)
			if not japanese:
				LOG.info("No voice: left untranslated: %s", text[:80])
				return None
			if not self.style:
				self.style = self.engine.first_style()
			return self.engine.synthesis(self.engine.query(japanese, self.style, RATE), self.style, SYNTHESIS_S)


# Functions
def listen(hub: Hub, socket: WebSocket, conversation_id: str) -> None:
	""" Has the hub ready the sound of the conversation's replies for the client, none when empty. """
	if conversation_id and hub.speaker:
		hub.listening[socket] = conversation_id
	else:
		hub.listening.pop(socket, None)


def voice_of(hub: Hub, number: int, text: str) -> asyncio.Task[bytes | None] | None:
	""" The sound of the reply numbered `number`, being made on a thread when it was not yet, so that no reply waits for it. """
	if hub.speaker is None:
		return None
	if number not in hub.voices:
		hub.voices[number] = asyncio.create_task(say(hub.speaker, text))
		for old in sorted(hub.voices)[:-VOICES_KEPT]:
			del hub.voices[old]
	return hub.voices[number]


async def say(speaker: Speaker, text: str) -> bytes | None:
	try:
		return await asyncio.to_thread(speaker, text)
	except Exception:
		LOG.exception("Could not say a reply")
		return None


async def sound_of(hub: Hub, conversation_id: str, number: int) -> bytes | None:
	""" The sound of a reply of the conversation, None when it cannot be said now, LookupError when there is no such reply. """
	event = hub.store.event(number)
	if event is None or event["conversation"] != conversation_id or event["kind"] != "reply" or not event.get("text"):
		raise LookupError(number)
	task = voice_of(hub, number, str(event["text"]))
	return await asyncio.shield(task) if task else None


def add_voice(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub, speaker: Speaker | None) -> None:
	""" Serves the sound of a reply said in her voice, 404 without a voice or such a reply, 503 while it cannot be said. """
	hub.speaker = speaker

	@app.get(VOICE_URL)
	async def voice(conversation_id: str, number: int, connection: HTTPConnection) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		try:
			sound = await sound_of(hub, conversation_id, number) if hub.speaker else None
		except LookupError:
			return Response(status_code=404)
		if sound is None:
			return Response(status_code=404 if hub.speaker is None else 503)
		return Response(sound, media_type="audio/wav", headers={"Cache-Control": "private, max-age=3600"})

