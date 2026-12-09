""" The hub notifies the devices that subscribed of each reply, through a push service, here a fake one. """
# Imports
import base64
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest
import pywebpush
import requests
from fastapi.testclient import TestClient
from requests.structures import CaseInsensitiveDict
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan.hub.push import Pusher
from clairechan.hub.server import create_app
from clairechan.hub.store import Store

# Constants
ENDPOINT: str = "https://fcm.googleapis.com/fcm/send/abc"
SUBSCRIPTION: JsonDict = {"endpoint": ENDPOINT, "keys": {"p256dh": "key", "auth": "secret"}}


# Classes
class FakeNotifier:
	""" Stands in for the push service: records what it is asked to send, and tells when a subscription ended. """
	public_key: str = "public"

	def __init__(self, ended: bool = False) -> None:
		self.sent: list[tuple[JsonDict, JsonDict]] = []
		self.ended = ended

	def send(self, subscription: JsonDict, payload: JsonDict) -> bool:
		self.sent.append((subscription, payload))
		return not self.ended


# Functions
def hub(tmp_path: Path, notifier: FakeNotifier) -> tuple[Store, TestClient]:
	store = Store(tmp_path / "hub.db")
	app = create_app(store, ["127.0.0.0/8"], lambda audio: ("", "fr"), tmp_path / "machines.toml", notifier)
	return store, TestClient(app, client=("127.0.0.1", 50000))


def reply(store: Store, client: TestClient, phone: str) -> None:
	""" A conversation the PC's runner answers. """
	pc = store.pair("pc", "runner")
	with (
		client.websocket_connect(f"/ws/client?token={phone}") as user,
		client.websocket_connect("/ws/runner", headers={"Authorization": f"Bearer {pc}"}) as runner,
	):
		user.send_json({"kind": "prompt", "conversation": "", "text": "Quel temps fait-il ?"})
		while (message := runner.receive_json())["kind"] != "prompt":
			pass
		runner.send_json({"kind": "event", "conversation": message["conversation"], "type": "reply", "text": "Il fait beau."})
		while (seen := user.receive_json())["kind"] != "event" or seen["type"] != "reply":
			pass


def wait_for(condition: Callable[[], object], what: str) -> None:
	eventually(condition, what, timeout=2)


# Tests
def test_a_subscribed_phone_is_notified_of_a_reply(tmp_path: Path) -> None:
	notifier = FakeNotifier()
	store, client = hub(tmp_path, notifier)
	phone = store.pair("phone", "client")
	with client:
		headers = {"Authorization": f"Bearer {phone}"}
		assert client.get("/api/push/key", headers=headers).json() == {"key": "public"}
		assert client.post("/api/push", headers=headers, json=SUBSCRIPTION).status_code == 204
		reply(store, client, phone)
		wait_for(lambda: notifier.sent, "the phone to be notified")
	conversation = store.conversations()[0].id
	assert notifier.sent == [(SUBSCRIPTION, {"title": "Quel temps fait-il", "body": "Il fait beau.", "conversation": conversation})]


def test_an_ended_subscription_is_forgotten_and_a_stranger_cannot_subscribe(tmp_path: Path) -> None:
	store, client = hub(tmp_path, FakeNotifier(ended=True))
	phone = store.pair("phone", "client")
	with client:
		assert client.post("/api/push", json=SUBSCRIPTION).status_code == 401
		client.post("/api/push", headers={"Authorization": f"Bearer {phone}"}, json=SUBSCRIPTION)
		reply(store, client, phone)
		wait_for(lambda: not store.subscriptions(), "the gone subscription to be dropped")
	assert store.subscriptions() == []


def test_the_hub_keeps_its_vapid_key_across_starts(tmp_path: Path) -> None:
	key = tmp_path / "vapid.pem"
	first = Pusher("https://hub.example", key).public_key
	assert Pusher("https://hub.example", key).public_key == first
	assert len(first) == 87


@pytest.mark.parametrize(("contact", "sub"), [
	("https://hub.example:8443", "https://hub.example"),
	("mailto:admin@hub.example", "mailto:admin@hub.example"),
])
def test_a_notification_is_signed_with_a_subject_py_vapid_accepts_and_sent_at_once(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, contact: str, sub: str,
) -> None:
	""" py_vapid refuses an https subject with a port, which the hub's URL has: every push failed before sending. """
	from cryptography.hazmat.primitives.asymmetric import ec
	from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

	point = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
	keys = {"p256dh": base64.urlsafe_b64encode(point).decode(), "auth": base64.urlsafe_b64encode(os.urandom(16)).decode()}
	headers: list[CaseInsensitiveDict[str]] = []

	def post(url: str, **kwargs: object) -> requests.Response:
		headers.append(CaseInsensitiveDict(cast(dict[str, str], kwargs["headers"])))
		response = requests.Response()
		response.status_code = 201
		return response

	monkeypatch.setattr(requests, "post", post)
	assert Pusher(contact, tmp_path / "vapid.pem").send({"endpoint": ENDPOINT, "keys": keys}, {"title": "Claire"})
	assert len(headers) == 1
	token = headers[0]["Authorization"].removeprefix("vapid t=").split(",")[0]
	claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
	assert claims["sub"] == sub
	assert claims["aud"] == "https://fcm.googleapis.com"
	assert headers[0]["Urgency"] == "high"


def test_an_unreachable_push_service_does_not_end_the_subscription(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	def unreachable(*args: object, **kwargs: object) -> None:
		raise requests.ConnectionError("no route to host")

	monkeypatch.setattr(pywebpush, "webpush", unreachable)
	assert Pusher("https://hub.example", tmp_path / "vapid.pem").send(SUBSCRIPTION, {"title": "Claire"})

