""" What the hub shows every phone of the PC: its machines, its voice, its tool matrix, its name and face. """
# Imports
import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hub_clients import ears, receive_until, runner
from PySide6.QtGui import QImage
from stouputils.typing import JsonDict

from clairechan.hub.ears import Samples
from clairechan.hub.server import create_app
from clairechan.hub.store import Conversation, Store
from clairechan.modules import skins


# Functions
@pytest.mark.parametrize(("file", "named"), [
	pytest.param(None, {}, id="no file"),
	pytest.param('pc = "PC"\nserver = "Home server"\n', {"pc": "PC", "server": "Home server"}, id="named"),
	pytest.param("pc = PC without quotes\n", {}, id="malformed"),
])
def test_the_phone_names_each_machine_as_the_hubs_own_file_says(
	store: Store, client: TestClient, tmp_path: Path, file: str | None, named: dict[str, str],
) -> None:
	phone = store.pair("phone", "client")
	if file is not None:
		(tmp_path / "machines.toml").write_text(file, encoding="utf-8")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["machines"] == named


def test_the_phone_gets_plan_limits_before_any_conversation(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	used = {"five_hour": 0.0, "seven_day": 1.0}
	limits = {"kind": "limits", "account": "default", "used": used, "allowed": False, "resets": {"seven_day": 1800000000}}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({"kind": "event", "conversation": "", "event": limits})
		assert receive_until(user, "event")["event"]["used"] == used
		with client.websocket_connect(f"/ws/client?token={phone}") as other:
			assert other.receive_json()["limits"]["default"]["resets"] == limits["resets"]


def test_a_phone_that_connects_has_the_pc_read_the_plan_limits_again_at_most_once_a_minute(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with runner(client, pc) as on_pc:
		with client.websocket_connect(f"/ws/client?token={phone}"):
			assert receive_until(on_pc, "limits") == {"kind": "limits"}
		with client.websocket_connect(f"/ws/client?token={phone}") as user:
			user.send_json({"kind": "voice", "conversation": ""})
			told: list[str] = []
			while (message := on_pc.receive_json())["kind"] != "focus":
				told.append(message["kind"])
			assert "limits" not in told


def test_the_phone_sees_which_conversation_the_pcs_voice_talks_to_while_the_pc_is_on(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		with runner(client, pc) as on_pc:
			on_pc.send_json({"kind": "focus", "conversation": "voice-1"})
			assert receive_until(user, "voice") == {"kind": "voice", "conversation": "voice-1"}
			with client.websocket_connect(f"/ws/client?token={phone}") as other:
				assert other.receive_json()["voice"] == "voice-1"
		assert receive_until(user, "voice") == {"kind": "voice", "conversation": ""}


def test_the_phone_has_the_pcs_voice_talk_to_a_conversation_then_to_none(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	store.create("Le site")
	conversation = store.conversations()[0].id
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "voice", "conversation": conversation})
		assert receive_until(on_pc, "focus") == {"kind": "focus", "conversation": conversation}
		user.send_json({"kind": "voice", "conversation": ""})
		assert receive_until(on_pc, "focus") == {"kind": "focus", "conversation": ""}


def test_the_pc_takes_the_same_codex_thread_for_voice_and_typing(store: Store, client: TestClient) -> None:
	phone, pc, codex = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("codex", "runner")
	store.save(Conversation(id="c1", runner="codex", session="thread", account="plus", model="gpt-6.3-astra"))
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as desktop, runner(client, codex) as other:
		desktop.send_json({"kind": "accounts", "names": ["plus"], "models": {"plus": ["gpt-6.3-astra"]}})
		receive_until(user, "accounts")
		user.send_json({"kind": "voice", "conversation": "c1"})
		desktop.send_json(receive_until(desktop, "focus"))
		assert receive_until(other, "forget")["conversation"] == "c1"
		assert receive_until(user, "voice")["conversation"] == "c1"
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Hi"})
		prompt = receive_until(desktop, "prompt")
		assert (prompt["session"], prompt["account"], prompt["model"]) == ("thread", "plus", "gpt-6.3-astra")


def test_the_phone_flips_a_switch_of_the_pcs_tool_matrix_and_sees_its_copy_read_only_while_the_pc_is_away(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	tree: JsonDict = {"revision": 4, "off": ["minecraft"], "themes": [{"id": "minecraft", "title": "Minecraft", "items": []}]}
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["matrix"] is None
		with runner(client, pc) as on_pc:
			on_pc.send_json({"kind": "matrix", **tree})
			shown = receive_until(user, "matrix")["matrix"]
			assert shown["off"] == ["minecraft"] and shown["at"] > 0
			user.send_json({"kind": "matrix_set", "path": "minecraft", "on": True, "revision": 4})
			assert receive_until(on_pc, "matrix_set") == {"kind": "matrix_set", "path": "minecraft", "on": True, "revision": 4}
			user.send_json({"kind": "matrix_set", "path": "minecraft", "on": "yes"})
		receive_until(user, "runners")
		user.send_json({"kind": "matrix_set", "path": "minecraft", "on": True})
		assert "only while it is connected" in receive_until(user, "error")["text"]

	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	with TestClient(app, client=("127.0.0.1", 50000)) as again, again.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["matrix"]["revision"] == 4


def test_the_phone_picks_the_account_of_new_conversations_for_every_runner_and_the_hub_keeps_it(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["accounts"] == {"kind": "accounts", "names": [], "preferred": ""}
		with runner(client, pc) as on_pc:
			labels = {"perso": "Claude Pro", "pro": "ChatGPT Plus"}
			versions = {"opus": "5.6"}
			on_pc.send_json({"kind": "accounts", "names": ["perso", "pro"], "labels": labels, "versions": versions})
			assert receive_until(user, "accounts") == {
				"kind": "accounts", "names": ["perso", "pro"], "preferred": "", "labels": labels,
				"by_runner": {"pc": ["perso", "pro"]}, "versions": {"pc": versions},
			}
			user.send_json({"kind": "prefer", "account": "pro"})
			assert receive_until(on_pc, "prefer") == {"kind": "prefer", "account": "pro"}
			assert receive_until(user, "accounts")["preferred"] == "pro"
			with runner(client, server) as on_server:
				on_server.send_json({"kind": "accounts", "names": ["pro", "openai"]})
				assert receive_until(on_server, "prefer") == {"kind": "prefer", "account": "pro"}
				accounts = receive_until(user, "accounts")
				assert accounts["names"] == ["openai", "perso", "pro"]
				assert accounts["by_runner"] == {"pc": ["perso", "pro"], "server": ["pro", "openai"]}

	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	with TestClient(app, client=("127.0.0.1", 50000)) as again, again.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["accounts"] == {"kind": "accounts", "names": [], "preferred": "pro"}


def test_the_phones_show_the_name_and_face_the_pc_sends_and_keep_them_while_it_is_away(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	face = "data:image/png;base64,iVBORw0KGgo="
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["appearance"] == {}
		with runner(client, server) as on_server:
			on_server.send_json({"kind": "appearance", "name": "Mallory", "skin": "", "face": face})
		with runner(client, pc) as on_pc:
			on_pc.send_json({"kind": "appearance", "name": "Ana" * 30, "skin": "plain", "face": "javascript:alert(1)"})
			shown = receive_until(user, "appearance")["appearance"]
			assert shown == {"name": ("Ana" * 30)[:40], "skin": "plain", "face": ""}
			on_pc.send_json({"kind": "appearance", "name": "Ana", "skin": "plain", "face": face})
			assert receive_until(user, "appearance")["appearance"] == {"name": "Ana", "skin": "plain", "face": face}

	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	with TestClient(app, client=("127.0.0.1", 50000)) as again, again.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["appearance"]["name"] == "Ana"


class SpellingEars:
	""" Ears that keep the names the hub tells them. """

	def __init__(self) -> None:
		self.names: list[str] = []

	def __call__(self, samples: Samples) -> str:
		return ""

	def correct(self, text: str) -> str:
		return text

	def rename(self, name: str) -> None:
		self.names.append(name)


def test_an_install_of_the_web_app_and_the_hubs_ears_take_her_name_and_face_in_a_disc(store: Store, tmp_path: Path) -> None:
	heard = SpellingEars()
	app = create_app(store, ["127.0.0.0/8"], heard, machines=tmp_path / "machines.toml")
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	png, ico = b"\x89PNG\r\n\x1a\nAna", skins.icon(skins.current())
	with TestClient(app, client=("127.0.0.1", 50000)) as client:
		assert client.get("/manifest.webmanifest").json()["short_name"] == "Claire"
		assert client.get("/face.png").content.startswith(b"\x89PNG")
		assert client.get("/favicon.ico").content.startswith(b"\x89PNG")
		assert heard.names == ["Claire"]
		with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
			user.receive_json()
			face = f"data:image/png;base64,{base64.b64encode(png).decode()}"
			icon = f"data:image/x-icon;base64,{base64.b64encode(ico).decode()}"
			on_pc.send_json({"kind": "appearance", "name": "Ana", "skin": "plain", "face": face, "icon": icon})
			assert "icon" not in receive_until(user, "appearance")["appearance"]
		assert client.get("/favicon.ico").content == ico
		manifest = client.get("/manifest.webmanifest").json()
		assert manifest["name"] == "Ana"
		assert manifest["icons"] == [{"src": "/icon.png", "sizes": "256x256", "type": "image/png", "purpose": "any"}]
		assert "with Ana" in manifest["description"]
		assert client.get("/face.png").content == png
		disc = QImage.fromData(client.get("/icon.png").content)
		corners = [disc.pixelColor(x, y).alpha() for x in (0, 255) for y in (0, 255)]
		assert (disc.width(), corners, disc.pixelColor(128, 128).alpha()) == (256, [0, 0, 0, 0], 255)
		assert heard.names[-1] == "Ana"

