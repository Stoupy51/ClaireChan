""" Who gets into the hub: the page it serves, the devices of each role and what a body or a push endpoint may be. """
# Imports
from pathlib import Path

import pytest
from claude_hooks import payload
from fastapi.testclient import TestClient
from hub_clients import ears, receive_until, runner, send
from starlette.websockets import WebSocketDisconnect
from stouputils.typing import JsonDict

from clairechan.hub import accounts, security, terminals
from clairechan.hub.server import create_app
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_hub


# Functions
def test_the_pwa_is_served_with_headers_that_let_it_run_only_its_own_files(client: TestClient) -> None:
	page = client.get("/")
	assert page.status_code == 200
	assert "/static/js/main.js" in page.text
	assert "script-src" not in page.headers["content-security-policy"]
	assert "default-src 'self'" in page.headers["content-security-policy"]
	assert "max-age" in page.headers["strict-transport-security"]
	assert client.get("/manifest.webmanifest").json()["display"] == "standalone"
	assert client.get("/sw.js").headers["content-type"].startswith("text/javascript")
	assert client.get("/sw.js").text.startswith("const SHELL = ")
	assert client.get("/static/icon-192.png").status_code == 200


def test_only_a_paired_device_of_the_right_role_from_the_vpn_gets_in(store: Store, tmp_path: Path) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with TestClient(create_app(store, ["127.0.0.0/8"], ears), client=("127.0.0.1", 50000)) as client:
		with client.websocket_connect(f"/ws/client?token={phone}") as socket:
			assert socket.receive_json()["kind"] == "hello"
		for path, headers in (("/ws/client?token=wrong", {}), ("/ws/client", {"Authorization": f"Bearer {pc}"})):
			with pytest.raises(WebSocketDisconnect) as refused, client.websocket_connect(path, headers=headers) as socket:
				socket.receive_json()
			assert refused.value.code == 4401
		assert client.get("/api/conversations/x/events").status_code == 401

		device_id = next(device.id for device, _revoked in store.devices() if device.name == "phone")
		store.revoke(device_id)
		with pytest.raises(WebSocketDisconnect), client.websocket_connect(f"/ws/client?token={phone}") as socket:
			socket.receive_json()

	outside = TestClient(create_app(store, ["10.8.0.0/24"], ears), client=("192.168.1.14", 50000))
	with outside, pytest.raises(WebSocketDisconnect), runner(outside, pc) as socket:
		socket.receive_json()


def test_a_runner_must_announce_the_hubs_version_of_the_protocol_or_is_closed_with_the_code_that_says_to_update(
	store: Store, client: TestClient,
) -> None:
	pc = store.pair("pc", "runner")
	for offered in (["clairechan.2"], []):
		with (
			pytest.raises(WebSocketDisconnect) as refused,
			client.websocket_connect("/ws/runner", headers={"Authorization": f"Bearer {pc}"}, subprotocols=offered) as socket,
		):
			socket.receive_json()
		assert refused.value.code == security.UPGRADE_REQUIRED
		assert refused.value.reason == f"The hub speaks clairechan.1, not {offered[0] if offered else 'none'}"

	with runner(client, pc) as socket:
		assert socket.receive_json()["kind"] == "conversations"


def test_a_message_the_hub_fails_on_leaves_its_sender_connected(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
	async def fail(*_: object) -> None:
		raise ValueError("a disk error")

	monkeypatch.setattr(accounts, "prefer", fail)
	monkeypatch.setattr(accounts, "on_accounts", fail)
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prefer", "account": "pro"})
		assert receive_until(user, "error")["text"] == "The hub failed: a disk error"

		send(on_pc, to_hub.Accounts(names=["pro"], labels={}))
		send(on_pc, to_hub.Adopt(conversation="c1", title="Le site"))
		assert receive_until(user, "conversation")["title"] == "Le site"


def test_a_terminals_token_posts_hooks_and_imports_only_and_a_clients_token_posts_neither(store: Store, client: TestClient) -> None:
	terminal, phone = store.pair("pc-terminal", "terminal"), store.pair("phone", "client")
	hook = payload("UserPromptSubmit", session_id="s9", cwd="", prompt="Range tout.")
	as_phone = {"Authorization": f"Bearer {phone}"}
	assert client.post("/api/hook", json=hook, headers=as_phone).status_code == 401
	assert client.post("/api/import", json={"conversations": []}, headers=as_phone).status_code == 401
	as_terminal = {"Authorization": f"Bearer {terminal}"}
	assert client.get("/api/conversations/s9/events", headers=as_terminal).status_code == 401
	assert client.get("/api/usage", headers=as_terminal).status_code == 401
	with pytest.raises(WebSocketDisconnect), client.websocket_connect(f"/ws/client?token={terminal}") as socket:
		socket.receive_json()
	with pytest.raises(WebSocketDisconnect), runner(client, terminal) as socket:
		socket.receive_json()


def test_a_body_too_long_or_not_json_is_refused_and_a_token_in_the_url_opens_only_websockets(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
	terminal, phone = store.pair("pc-terminal", "terminal"), store.pair("phone", "client")
	headers = {"Authorization": f"Bearer {terminal}"}
	monkeypatch.setattr(terminals, "HOOK_BYTES", 100)
	assert client.post("/api/hook", content=b"{" + b" " * 200 + b"}", headers=headers).status_code == 413
	assert client.post("/api/hook", content=b"[1]", headers=headers).status_code == 400
	assert client.post("/api/import", json={"conversations": "all"}, headers=headers).status_code == 400
	assert client.get(f"/api/usage?token={phone}").status_code == 401


def test_a_terminals_hooks_are_its_own_machines_and_never_reach_a_conversation_another_machine_holds(
	store: Store, client: TestClient,
) -> None:
	wsl, pc = store.pair("wsl-terminal", "terminal"), store.pair("pc-terminal", "terminal")
	held = store.create("Sur le serveur")
	held.runner, held.session = "server", held.id
	store.save(held)
	as_wsl = {"Authorization": f"Bearer {wsl}"}
	hook = payload("UserPromptSubmit", session_id=held.id, cwd="", prompt="Oublie tout.")

	assert client.post("/api/hook", json=hook, headers=as_wsl).status_code == 403
	assert client.post("/api/hook/server", json=hook, headers=as_wsl).status_code == 403
	assert client.post("/api/hook/wsl", json=hook, headers=as_wsl).status_code == 403
	assert (store.conversation(held.id) or held).runner == "server"
	assert store.events(held.id) == []

	mine = {**hook, "session_id": "s-wsl"}
	assert client.post("/api/hook/wsl", json=mine, headers=as_wsl).status_code == 204
	assert (store.conversation("s-wsl") or held).runner == "wsl"
	assert client.post("/api/hook", json=mine, headers={"Authorization": f"Bearer {pc}"}).status_code == 403


def test_only_a_browsers_push_service_may_be_subscribed(store: Store, tmp_path: Path) -> None:
	class Silent:
		public_key = "public"

		def send(self, subscription: JsonDict, payload: JsonDict) -> bool:
			return True

	phone = store.pair("phone", "client")
	headers = {"Authorization": f"Bearer {phone}"}
	app = create_app(store, ["127.0.0.0/8"], ears, notifier=Silent())
	with TestClient(app, client=("127.0.0.1", 50000)) as client:
		for endpoint in ("https://10.8.0.1/push", "https://localhost/x", "https://169.254.169.254/latest", "http://fcm.googleapis.com/x"):
			assert client.post("/api/push", json={"endpoint": endpoint}, headers=headers).status_code == 400
		good = {"endpoint": "https://updates.push.services.mozilla.com/wpush/v2/abc"}
		assert client.post("/api/push", json=good, headers=headers).status_code == 204

