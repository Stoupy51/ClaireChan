""" The listener the tests of her ears talk to, and a verdict on a voice that is always heard. """
# Imports
import pytest

import clairechan.config
from clairechan.config import DEFAULTS, Config
from clairechan.face.actions import PHRASES
from clairechan.voice.audio import Audio
from clairechan.voice.listener import Listener


# Functions
def listener(sent: list[str], monkeypatch: pytest.MonkeyPatch) -> Listener:
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	voice = Listener(Config.load())
	voice.phrases = PHRASES
	voice.heard.connect(sent.append)
	voice.cancelled.connect(lambda: sent.append("<cancelled>"))
	return voice


def voiced(frames: list[Audio]) -> bool:
	return True

