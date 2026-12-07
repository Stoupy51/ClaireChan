from collections.abc import Mapping

from py_vapid import Vapid02

class _Response:
	status_code: int

class WebPushException(Exception):
	response: _Response | None

def webpush(
	subscription_info: Mapping[str, object],
	data: str | None = None,
	vapid_private_key: Vapid02 | str | None = None,
	vapid_claims: dict[str, str | int] | None = None,
	*,
	ttl: int = 0,
	timeout: float | None = None,
	headers: dict[str, str] | None = None,
) -> object: ...
