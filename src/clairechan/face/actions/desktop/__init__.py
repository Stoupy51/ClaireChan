""" Other applications: launched, and their windows read, looked at, pressed and filled without the mouse.

Discord is read through the accessibility tree, never through its API with the account's token, which Discord forbids to automate.
"""
# Imports
from clairechan.face.actions.base import Action, Group, Parameter
from clairechan.face.actions.desktop import consent, programs, service as desktop

# Constants
WINDOW: Parameter = Parameter(
	"Its program's file name, such as firefox.exe, for its frontmost window, or its id from list_windows.", required=True,
)
ELEMENT: Parameter = Parameter("Its number from the last read_window.", kind="integer", required=True)
GROUP: Group = Group("desktop", "Programs and windows", remote=True)
ACTIONS: list[Action] = [
	Action(
		name="allow_acting",
		description="Lets her press and fill in an application the config only lets her read.",
		phrases=r"(?:tu peux|vous pouvez|you can) (?:agir|utiliser|act|use|press|appuyer)(?: (?:dans|sur|in|on))? (?P<application>.+)",
		run=lambda arguments: consent.allow_acting(arguments["application"] or ""),
		parameters={"application": Parameter("File name of its program.", required=True)},
		spoken_only=True,
	),
	Action(
		name="launch_program",
		description="Opens a program installed on the computer, found by part of its name as the Start menu shows it.",
		run=lambda arguments: programs.launch(arguments["name"] or ""),
		parameters={"name": Parameter("Part of the program's name, such as Spotify or Discord.", required=True)},
	),
	Action(
		name="list_windows",
		description="Lists the open windows of the applications the user lets you read or act in, by the id read_window takes. "
		"Needed only to pick a window other than the frontmost one of its program.",
		run=lambda _: desktop.list_windows(),
	),
	Action(
		name="read_window",
		description="Lists what a window shows, as numbered elements with their type, name and value, without disturbing the user. "
		"Cheaper than look_window, so read first.",
		run=lambda arguments: desktop.read_window(arguments["window"] or ""),
		parameters={"window": WINDOW},
		threaded=True,
	),
	Action(
		name="look_window",
		description="Shows you a window as a picture, even behind others, when read_window does not tell enough.",
		run=lambda arguments: desktop.look_window(arguments["window"] or ""),
		parameters={"window": WINDOW},
		threaded=True,
	),
	Action(
		name="press",
		description="Presses a button, link, tab or check box of a window, without a mouse.",
		run=lambda arguments: desktop.press(arguments["element"] or ""),
		parameters={"element": ELEMENT},
		threaded=True,
	),
	Action(
		name="fill",
		description="Writes text into a field of a window, in place of what it holds, without a keyboard.",
		run=lambda arguments: desktop.fill(arguments["element"] or "", arguments["text"] or ""),
		parameters={"element": ELEMENT, "text": Parameter("What to write.", required=True)},
		threaded=True,
	),
]

