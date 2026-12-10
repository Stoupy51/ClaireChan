""" The rows a menu holds: what each shows and the values a click or a drag changes. """
# Imports
from collections.abc import Callable
from dataclasses import dataclass

# Constants
VOLUME_STEP: float = 0.05
""" Share of the slider one notch of the mouse wheel moves. """


# Classes
@dataclass(frozen=True)
class Entry:
	""" A row that does something, the menu closing as it does. """
	label: str
	glyph: str
	""" Its icon, a character of the Segoe MDL2 Assets font. """
	run: Callable[[], None]


# Its value moves as the menu drags it
@dataclass
class Slider:
	""" A row with a slider, whose `value`, from 0 to 1, the menu moves as it is dragged: by hundredths, or across `steps`. """
	label: str
	glyph: str
	value: float
	changed: Callable[[float], None]
	steps: tuple[str, ...] = ()
	""" Texts the track is divided into, the first at its left end and the last at its right end. Empty for a percentage. """

	@property
	def step(self) -> float:
		return 1 / (len(self.steps) - 1) if self.steps else VOLUME_STEP

	@property
	def shown(self) -> str:
		return self.steps[round(self.value / self.step)] if self.steps else f"{self.value:.0%}"

	def snap(self, value: float) -> float:
		""" `value` limited to the track and moved to the nearest hundredth, or step.

		>>> Slider("Frame rate", "", 0.0, print, ("VSync", "60", "1000")).snap(0.4)
		0.5
		"""
		return round(min(1.0, max(0.0, value)) / self.step) * self.step if self.steps else round(100 * min(1.0, max(0.0, value))) / 100


# Flips as the menu handles a click
@dataclass
class Switch:
	""" A row with a switch, which the menu flips on a click. """
	label: str
	glyph: str
	on: bool
	toggled: Callable[[bool], None]


# Its keys change when a recording ends
@dataclass
class KeyPicker:
	""" A row showing a keyboard shortcut, which a click records again from the keys held together next, once they are released.

	More than `KEYS_PER_SLOT` keys are refused, as the key relay reads no more, and the row asks for the keys again.
	"""
	label: str
	glyph: str
	keys: tuple[int, ...]
	changed: Callable[[tuple[int, ...]], None]


# Its index moves on a pick, its options when the tray lists the choices found
@dataclass
class Choice:
	""" A row showing the one of its `options` at `index`, which a click lists under it for another click to pick one. """
	label: str
	glyph: str
	options: tuple[str, ...]
	index: int
	picked: Callable[[int], None]


# Its chosen options toggle on a click, its list is renewed when the tray lists the devices
@dataclass
class Checklist:
	""" A row showing which of its `options` are `chosen`, which a click lists under it, each further click on one
	checking or unchecking it, until a click anywhere else closes the list. """
	label: str
	glyph: str
	options: tuple[str, ...]
	chosen: set[int]
	changed: Callable[[tuple[int, ...]], None]
	none: str = "Default"
	""" What the row shows while nothing is chosen. """

	@property
	def shown(self) -> str:
		""" The option chosen, or how many are.

		>>> Checklist("Speakers", "", ("Headset", "Screen"), set(), print).shown
		'Default'
		>>> Checklist("Speakers", "", ("Headset", "Screen"), {1}, print).shown
		'Screen'
		>>> Checklist("Speakers", "", ("Headset", "Screen"), {0, 1}, print).shown
		'2 chosen'
		"""
		if len(self.chosen) == 1:
			return self.options[next(iter(self.chosen))]
		return f"{len(self.chosen)} chosen" if self.chosen else self.none


@dataclass(frozen=True)
class Submenu:
	""" A row that shows its own `sections` in a menu beside this one. """
	label: str
	glyph: str
	sections: list[list[Row]]
	opening: Callable[[], None] | None = None
	""" Called before its rows show, to bring what they show up to date. """


type Row = Entry | Slider | Switch | KeyPicker | Choice | Checklist | Submenu
type Listed = Choice | Checklist
""" A row whose click lists options under it. """

