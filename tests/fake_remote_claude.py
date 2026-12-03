""" Plays `claude --remote-control` in a real pseudo-terminal for the tests: shows the address of the session,
then echoes each line typed into it. """
# Imports
import sys


# Functions
def main() -> None:
	print("Remote Control active https://claude.ai/code/session_01Real", flush=True)
	for line in sys.stdin:
		print(f"Typed: {line.strip()}", flush=True)


if __name__ == "__main__":
	main()

