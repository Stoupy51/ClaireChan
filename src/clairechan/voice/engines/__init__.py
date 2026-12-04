""" The voice engines her voice may use, by the name the config's `voice_engine` gives: the built-in ones, then those of packages,
each a `Synthesizer` subclass named by an entry point of `clairechan.voices`.
"""
# Imports
import importlib

from clairechan import modules
from clairechan.voice.engines.base import Spoken, Synthesizer, Vowels, loudness_vowels

# Constants
DEFAULT: str = "aivisspeech"
BUILT_IN: dict[str, str] = {
	"aivisspeech": "clairechan.voice.engines.aivisspeech:AivisSpeech",
	"voicevox": "clairechan.voice.engines.aivisspeech:Voicevox",
	"windows": "clairechan.voice.engines.windows:WindowsVoice",
	"sapi": "clairechan.voice.engines.windows:WindowsVoice",
}
""" The engines ClaireChan ships, by name, each as `module:class`. """
ENTRY_GROUP: str = "clairechan.voices"
""" Entry points of packages that add an engine: the name of each is the one `voice_engine` takes. """

__all__ = ["DEFAULT", "Spoken", "Synthesizer", "Vowels", "engine", "loudness_vowels", "names"]


# Functions
def names() -> list[str]:
	""" The engines `voice_engine` may name: the built-in ones, then those packages add. """
	return [*BUILT_IN, *(entry.name for entry, _ in modules.loaded(ENTRY_GROUP) if entry.name not in BUILT_IN)]


def engine(name: str) -> Synthesizer:
	""" The engine called `name`, or the default one, with a problem told, when no engine has that name or a package's is broken. """
	wanted = name or DEFAULT
	for entry, loaded in modules.loaded(ENTRY_GROUP):
		if entry.name != wanted or wanted in BUILT_IN:
			continue
		if isinstance(loaded, type) and issubclass(loaded, Synthesizer):
			return loaded()
		modules.problem(f"The voice engine {entry.name} ({entry.value}) is not a Synthesizer")
		return built_in(DEFAULT)
	if wanted not in BUILT_IN:
		modules.problem(f"There is no voice engine {wanted}, so she speaks with {DEFAULT}")
		return built_in(DEFAULT)
	return built_in(wanted)


def built_in(name: str) -> Synthesizer:
	""" A new built-in engine of `BUILT_IN`. """
	module, cls = BUILT_IN[name].split(":")
	synthesizer: type[Synthesizer] = getattr(importlib.import_module(module), cls)
	return synthesizer()

