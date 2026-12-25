""" What the app reads on the screen of a hidden terminal. """
# Imports
import random

import pyte

from clairechan.claude_code import terminal

# Constants
DRAWN: tuple[str, ...] = (
	"Bonjour", "é", "e\u0301", "\u0301", "中文", "🎄", "\r", "\n", "\r\n", "\x1b[H", "\x1b[3;8H", "\x1b[2;1H", "\x1b[K", "\x1b[1K",
	"\x1b[2K", "\x1b[J", "\x1b[1J", "\x1b[2J", "\x1b[L", "\x1b[2M", "\x1b[2@", "\x1b[3P", "\x1b[2X", "\x1b[A", "\x1b[2B", "\x1bM",
	"\x1b[2;4r", "\x1b[r", "\x1b[4h", "\x1b[4l", "\x1b[?7l", "\x1b[?7h", "\x1b[?5h", "\x1b[?5l", "\x1b#8", "\x1b7", "\x1b8", "\x1bc",
)
""" Texts and the sequences that move, erase, insert, scroll and reset. """


# Functions
def test_a_screen_read_after_each_piece_of_output_holds_what_one_read_whole_does() -> None:
	chance = random.Random(4)
	screen, whole = terminal.Screen(8, 5), pyte.Screen(8, 5)
	streams = pyte.Stream(screen), pyte.Stream(whole)
	for _ in range(4000):
		piece = "".join(chance.choices(DRAWN, k=chance.randint(1, 4)))
		for stream in streams:
			stream.feed(piece)
		lines = ["".join(whole.buffer[y][x].data for x in range(8)) for y in range(5)]
		assert screen.text() == "\n".join(lines), repr(piece)

