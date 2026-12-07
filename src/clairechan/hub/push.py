""" Notifications on the devices whose browser subscribed, by Web Push, signed with the hub's own VAPID key. """
# Imports
import base64
import json
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

from stouputils.typing import JsonDict

from clairechan.config import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
DEFAULT_TITLE: str = "Claire"
""" The title of a notification of a conversation without one, before the PC told the hub her name. """
KEY: Path = APP_DATA / "vapid.pem"
""" The hub's private key, made on its first start: a new one would cut every subscription. """
GONE: tuple[int, ...] = (404, 410)
""" What a push service answers for a subscription that ended, such as a browser that removed the app. """
TEXT_CHARS: int = 180
""" The most of a reply a notification shows. """
URGENCY: dict[str, str] = {"Urgency": "high"}
""" Asks the push service to deliver at once: at the default urgency, Android holds a notification while the phone sleeps. """


# Classes
class Pusher:
	def __init__(self, contact: str, key: Path = KEY) -> None:
		""" `contact` is a mailto: address or the hub's URL, which push services may use to reach whoever runs it. """
		from py_vapid import Vapid02

		if not key.exists():
			made = Vapid02()
			made.generate_keys()
			key.parent.mkdir(parents=True, exist_ok=True)
			with os.fdopen(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
				file.write(made.private_pem())
		self.vapid = Vapid02.from_file(str(key))
		self.contact = subject(contact)

	@property
	def public_key(self) -> str:
		""" The key a browser subscribes with, as its push manager takes it: the raw point in URL-safe base64. """
		from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

		raw = self.vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
		return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

	def send(self, subscription: JsonDict, payload: JsonDict) -> bool:
		""" Sends one notification, False when the subscription ended and should be forgotten.
		Any other failure is only logged, so that the next subscriptions are still notified. """
		from pywebpush import WebPushException, webpush
		from requests import RequestException

		try:
			webpush(
				subscription, json.dumps(payload), vapid_private_key=self.vapid,
				vapid_claims={"sub": self.contact}, ttl=3600, timeout=10, headers=URGENCY,
			)
		except WebPushException as error:
			status = error.response.status_code if error.response is not None else 0
			if status in GONE:
				return False
			LOG.warning("Notification not sent: %s", error)
		except RequestException as error:
			LOG.warning("Push service unreachable: %s", error)
		except Exception:
			LOG.exception("Notification not sent")
		return True


# Functions
def subject(contact: str) -> str:
	""" The `sub` claim of the VAPID signature, in the form py_vapid accepts: a mailto: address, or an https origin
	with neither port nor path, so the hub's URL loses its port. A bare address becomes a mailto: one.

	>>> subject("https://claire.example.org:8443/")
	'https://claire.example.org'
	>>> subject("mailto:admin@example.org"), subject("admin@example.org")
	('mailto:admin@example.org', 'mailto:admin@example.org')
	"""
	if contact.startswith("mailto:"):
		return contact
	if "@" in contact and "://" not in contact:
		return f"mailto:{contact}"
	return f"https://{urlsplit(contact).hostname or ''}"


def notification(title: str, text: str, conversation: str, tool: str = "") -> JsonDict:
	""" What the service worker shows: the conversation's title, the start of the text, and which thread a tap opens.
	A permission request carries its `tool` instead of a text, which the service worker words in the device's language.

	>>> notification("Météo", "Il fera beau. " * 20, "c1")["body"][-3:]
	'...'
	>>> notification("Tests", "", "c1", tool="Bash")["tool"]
	'Bash'
	"""
	body = text if len(text) <= TEXT_CHARS else f"{text[:TEXT_CHARS - 3].rstrip()}..."
	return {"title": title or DEFAULT_TITLE, "body": body, "conversation": conversation, **({"tool": tool} if tool else {})}

