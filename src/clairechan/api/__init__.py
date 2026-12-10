""" What a module of ClaireChan, a package installed beside it, may import: the names here keep their meaning within a major version.

A name is removed or changes meaning only in a new major version, after a minor version that warns of it.
Anything imported from elsewhere in `clairechan` may change in any version.
"""
# Imports
from clairechan.face.actions import Action, Group, Parameter
from clairechan.face.actions.report import Picture, Report
from clairechan.i18n import tr
from clairechan.modules import Folder, find, folders, located
from clairechan.voice.engines import Spoken, Synthesizer, Vowels

# Constants
__all__: list[str] = [
	"Action", "Folder", "Group", "Parameter", "Picture", "Report", "Spoken", "Synthesizer", "Vowels",
	"find", "folders", "located", "tr",
]

