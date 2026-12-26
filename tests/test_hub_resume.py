""" The conversations the hub has go on by themselves once their plan's limit resets. """
# Imports
import time

import pytest
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner

from clairechan.hub import placement, resume
from clairechan.hub.server import Hub
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_runner


# Functions
@pytest.fixture
def fast_poll(monkeypatch: pytest.MonkeyPatch) -> None:
	""" Set before the hub starts, so its first wait is as short as the next ones. """
	monkeypatch.setattr(resume, "POLL_S", 0.01)


def held_on_the_pc(store: Store) -> str:
	conversation = store.create("Le site")
	conversation.runner, conversation.session = "pc", "s1"
	store.save(conversation)
	return conversation.id


@pytest.mark.usefixtures("fast_poll")
def test_a_conversation_asked_to_is_told_to_go_on_once_its_limit_resets(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	conversation = held_on_the_pc(store)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "resume", "conversation": conversation, "at": int(time.time()) - resume.MARGIN_S})
		assert receive_until(on_pc, "prompt")["text"] == to_runner.CONTINUE
		assert [row.resume_at for row in store.conversations()] == [0]


@pytest.mark.usefixtures("fast_poll")
def test_a_conversation_that_fails_to_go_on_leaves_the_others_their_turn(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	failing, other = held_on_the_pc(store), held_on_the_pc(store)
	prompt = placement.prompt

	async def fail_once(hub: Hub, conversation_id: str, text: str, images: list[to_runner.Picture]) -> None:
		await prompt(hub, conversation_id, text, images)
		if conversation_id == failing:
			raise ValueError("its copy cannot be read")

	monkeypatch.setattr(placement, "prompt", fail_once)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		for conversation in (failing, other):
			user.send_json({"kind": "resume", "conversation": conversation, "at": int(time.time()) - resume.MARGIN_S})
			assert receive_until(on_pc, "prompt")["conversation"] == conversation


@pytest.mark.parametrize("ended", [
	pytest.param({"kind": "prompt", "text": "Never mind.", "images": []}, id="a prompt of the user"),
	pytest.param({"kind": "resume", "at": 0}, id="the box unchecked"),
])
def test_the_wait_for_a_limit_to_reset_ends(store: Store, client: TestClient, ended: dict[str, object]) -> None:
	phone = store.pair("phone", "client")
	conversation = held_on_the_pc(store)
	later = int(time.time()) + 3600
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		user.send_json({"kind": "resume", "conversation": conversation, "at": later})
		assert receive_until(user, "conversation")["resume_at"] == later + resume.MARGIN_S
		user.send_json(ended | {"conversation": conversation})
		assert receive_until(user, "conversation")["resume_at"] == 0

