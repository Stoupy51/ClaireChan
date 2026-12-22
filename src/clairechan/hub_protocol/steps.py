""" The steps of a sister session, compared between the PC that tells them and the hub that keeps them. """
# Imports
import hashlib
from collections.abc import Iterable, Mapping
from itertools import takewhile

import msgspec

# Constants
HUB_FIELDS: tuple[str, ...] = ("id", "at", "images")
""" What the hub gives a step it keeps: its number, its time, and the names of its pictures in place of their bytes. """


# Functions
def digests(events: Iterable[Mapping[str, object]]) -> list[str]:
	""" A short digest of each step without `HUB_FIELDS`, the same on both sides.

	>>> digests([{"kind": "said", "text": "Oui"}]) == digests([{"id": 4, "at": 1.5, "text": "Oui", "kind": "said"}])
	True
	"""
	steps = ({key: value for key, value in event.items() if key not in HUB_FIELDS} for event in events)
	return [hashlib.blake2b(msgspec.json.encode(step, order="deterministic"), digest_size=4).hexdigest() for step in steps]


def shared(ours: list[str], theirs: list[str]) -> int:
	""" How many first steps both sides have.

	>>> shared(["a", "b", "c"], ["a", "b", "x", "c"]), shared(["a"], [])
	(2, 0)
	"""
	return sum(1 for _ in takewhile(lambda pair: pair[0] == pair[1], zip(ours, theirs, strict=False)))

