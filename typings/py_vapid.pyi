from typing import Self

from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePublicKey

class Vapid02:
	public_key: EllipticCurvePublicKey
	def generate_keys(self) -> None: ...
	def private_pem(self) -> bytes: ...
	@classmethod
	def from_file(cls, private_key_file: str | None = None) -> Self: ...
