""" Where the code and her files lie, which every process reads, the hub and the runners included, without loading Qt. """
# Imports
import os
from pathlib import Path

# Constants
ROOT: Path = Path(__file__).resolve().parents[2]
""" The ClaireChan repository, which the app runs from, or the folder above the package when it is installed as a dependency. """
CLONE: bool = (ROOT / ".git").exists()
""" Whether the app runs from a git clone, which it then updates and where it puts aside a change that broke it. """
APP_DATA: Path = Path(os.environ.get("APPDATA") or Path.home() / ".local" / "share") / "ClaireChan"
""" Her files: `%APPDATA%\\ClaireChan` on Windows, `~/.local/share/ClaireChan` on the server. """
LOG_FILE: Path = APP_DATA / "clairechan.log"
CRASH_FILE: Path = APP_DATA / "crash.log"
""" Where a crash in native code writes the stack of each thread, which `LOG_FILE` cannot catch. """
CAPTURES: Path = APP_DATA / "captures"
""" Where she draws the windows she looks at, a folder the session reads without asking. """


# Functions
def expanded(_kind: type, value: str) -> Path:
	""" The `dec_hook` of msgspec for a `Path` of a TOML file: `~` is the user's folder.

	>>> expanded(Path, "~/accounts") == Path.home() / "accounts"
	True
	"""
	return Path(value).expanduser()

