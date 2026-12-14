""" The devices the hub pairs, their tokens, and where their browsers receive notifications. """
# Imports
import hashlib
import secrets
import time
from dataclasses import dataclass

import msgspec
from stouputils.typing import JsonDict

from clairechan.hub.store.database import Database

# Constants
ROLES: tuple[str, ...] = ("client", "runner", "terminal", "maps")
""" What a device may do: talk to the conversations, run them, for a terminal's `claire` post its hooks and past sessions,
or, for the sessions of a machine, read and change the mind maps through the hub's MCP tools. """
EXPIRING: str = "client"
""" The role whose tokens expire: a phone's or a browser's, kept in a page's storage, unlike the files of runners and terminals. """


# Classes
@dataclass(frozen=True)
class Device:
	id: int
	name: str
	role: str
	issued: float = 0.0
	""" When its current token was issued. """


class Devices(Database):
	lifetime: float
	""" Seconds a client's token lasts once issued, unless renewed before, 0 for ever. """

	def pair(self, name: str, role: str) -> str:
		""" A new device's token, shown once: only its digest is kept.
		It replaces the token of the device of that name and role, leaving another role's alone. """
		if role not in ROLES:
			raise ValueError(f"role must be one of {ROLES}")
		token = secrets.token_urlsafe(32)
		now = time.time()
		with self.db:
			self.db.execute("UPDATE devices SET revoked = 1 WHERE name = ? AND role = ?", (name, role))
			self.db.execute(
				"INSERT INTO devices (name, role, token, created, issued) VALUES (:name, :role, :token, :now, :now)",
				{"name": name, "role": role, "token": digest(token), "now": now},
			)
		return token

	def device(self, token: str) -> Device | None:
		""" The device a token belongs to, None when it is unknown, revoked or, for a client, expired. """
		row = self.db.execute(
			"SELECT id, name, role, issued FROM devices WHERE token = ? AND NOT revoked", (digest(token),),
		).fetchone()
		device = msgspec.convert(dict(row), Device) if row else None
		return None if device is None or self.expired(device) else device

	def expired(self, device: Device) -> bool:
		return bool(self.lifetime) and device.role == EXPIRING and device.issued + self.lifetime < time.time()

	def renew(self, device: Device) -> str:
		""" A new token for a device that is not revoked, which replaces its current one at once. """
		token = secrets.token_urlsafe(32)
		with self.db:
			changed = self.db.execute(
				"UPDATE devices SET token = ?, issued = ? WHERE id = ? AND NOT revoked", (digest(token), time.time(), device.id),
			).rowcount
		if not changed:
			raise LookupError(device.id)
		return token

	def devices(self) -> list[tuple[Device, bool]]:
		""" Every device, with whether it was revoked. """
		rows = self.db.execute("SELECT id, name, role, issued, revoked FROM devices ORDER BY id").fetchall()
		return [(msgspec.convert(dict(row), Device), bool(row["revoked"])) for row in rows]

	def revoke(self, device_id: int) -> bool:
		with self.db:
			return self.db.execute("UPDATE devices SET revoked = 1 WHERE id = ?", (device_id,)).rowcount > 0

	def subscribe(self, device_id: int, subscription: JsonDict) -> None:
		""" Keeps where a device's browser receives notifications, as its push manager gives it: endpoint and keys. """
		kept = {"endpoint": subscription["endpoint"], "device": device_id, "subscription": msgspec.json.encode(subscription).decode()}
		with self.db:
			self.db.execute(
				"INSERT INTO pushes (endpoint, device, subscription) VALUES (:endpoint, :device, :subscription) "
				"ON CONFLICT (endpoint) DO UPDATE SET device = :device, subscription = :subscription",
				kept,
			)

	def unsubscribe(self, endpoint: str) -> None:
		with self.db:
			self.db.execute("DELETE FROM pushes WHERE endpoint = ?", (endpoint,))

	def subscriptions(self) -> list[JsonDict]:
		""" Where to notify, for the devices whose token is not revoked. """
		rows = self.db.execute(
			"SELECT pushes.subscription FROM pushes JOIN devices ON devices.id = pushes.device WHERE devices.revoked = 0",
		)
		return [msgspec.json.decode(row["subscription"], type=dict[str, object]) for row in rows]


# Functions
def digest(token: str) -> str:
	""" What is kept of a token: its SHA-256, enough for a random token of 256 bits. """
	return hashlib.sha256(token.encode()).hexdigest()

