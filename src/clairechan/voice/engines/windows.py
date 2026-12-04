""" The voice of Windows, through System.Speech in PowerShell: nothing to install,
and it says her lines in the language they are written in.
"""
# Imports
import os
import subprocess
import tempfile
from pathlib import Path
from typing import override

import soundfile as sf
import stouputils as stp

from clairechan.voice.engines.base import Spoken, Synthesizer

# Constants
SCRIPT: str = (
	"[Console]::InputEncoding = [Text.Encoding]::UTF8; Add-Type -AssemblyName System.Speech; "
	"$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer; $voice.SetOutputToWaveFile($env:CLAIRECHAN_WAV); "
	"$voice.Speak([Console]::In.ReadToEnd()); $voice.Dispose()"
)
""" Says the text read on its input into the WAV file `CLAIRECHAN_WAV` names, in the voice chosen in Windows' settings. """
TIMEOUT_S: float = 30.0


# Classes
@stp.inheritable
class WindowsVoice(Synthesizer):
	""" The default voice of Windows' speech settings, the config's `voice_style` left aside.
	Her mouth follows the loudness of its sound.
	"""
	japanese: bool = False

	@override
	def ready(self, style: int) -> None:
		return None

	@override
	def synthesize(self, text: str, style: int) -> Spoken:
		with tempfile.TemporaryDirectory() as folder:
			wav = Path(folder) / "line.wav"
			subprocess.run(
				["powershell", "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
				input=text.encode(), env={**os.environ, "CLAIRECHAN_WAV": str(wav)}, check=True, timeout=TIMEOUT_S,
				stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
			)
			sound, rate = sf.read(wav, dtype="float32")
		return Spoken(sound, rate)

