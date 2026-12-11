""" Starting the app with Windows. """
# Imports
import sys
import winreg
from pathlib import Path

# Constants
RUN_KEY: str = r"Software\Microsoft\Windows\CurrentVersion\Run"
""" Registry key, under HKEY_CURRENT_USER, of the programs Windows starts at logon. """
LAUNCHER: Path = Path(sys.prefix) / "Scripts" / "clairechan.exe"
""" Entry point that `uv sync` installs in the project environment, which starts the app in the background. """


# Functions
def starts_with_windows() -> bool:
	""" Whether Windows starts her at sign-in, the `Run` key being absent from a profile where nothing ever asked for it. """
	try:
		with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
			winreg.QueryValueEx(key, "ClaireChan")
	except FileNotFoundError:
		return False
	return True


def start_with_windows(enabled: bool) -> None:  # noqa: FBT001 # a switch row's callback, which receives its state by position
	with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_SET_VALUE) as key:
		if enabled:
			winreg.SetValueEx(key, "ClaireChan", 0, winreg.REG_SZ, f'"{LAUNCHER}"')
		else:
			winreg.DeleteValue(key, "ClaireChan")

