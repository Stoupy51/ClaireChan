""" Any program on a hidden desktop of its own: looked at, clicked, typed into and closed, without reaching the user's screen. """
# Imports
from collections.abc import Mapping

from clairechan.face.actions.base import Action, Group, Parameter
from clairechan.face.actions.hidden import apps as hidden_apps

# Constants
APP: Parameter = Parameter("The number the program printed when it was started.", kind="integer", required=True)
GROUP: Group = Group("hidden", "Programs on a hidden desktop")
ACTIONS: list[Action] = [
	Action(
		name="hidden_screenshot",
		description="Shows you the windows of a program running on a hidden desktop, which never reaches the user's screen: "
		"use it for any program with windows you test, such as VS Code or a browser, as the user may be playing meanwhile. "
		f"Start the program there with your shell, in the background: {hidden_apps.COMMAND} <program.exe> <arguments>. "
		"It prints the number the hidden_ tools take, and ends with the program, whose output it does not show. "
		"Give a program that would join the user's running one, such as a browser or VS Code, a profile folder of its own.",
		run=lambda arguments: hidden_apps.screenshot(number(arguments, "app")),
		parameters={"app": APP},
		threaded=True,
		child=True,
	),
	Action(
		name="hidden_click",
		description="Clicks a pixel of a hidden program, in the coordinates of hidden_screenshot. "
		"A classic menu bar does not open from a click: use its keys with hidden_key.",
		run=lambda arguments: hidden_apps.click(
			number(arguments, "app"), number(arguments, "x"), number(arguments, "y"), int(arguments.get("button") or "1"),
		),
		parameters={
			"app": APP,
			"x": Parameter("Pixel column.", kind="integer", required=True),
			"y": Parameter("Pixel row.", kind="integer", required=True),
			"button": Parameter("1 left, 2 middle, 3 right, 1 by default.", kind="integer"),
		},
		threaded=True,
		child=True,
	),
	Action(
		name="hidden_type",
		description="Types text where a hidden program's keyboard focus is: click the field first.",
		run=lambda arguments: hidden_apps.write(number(arguments, "app"), arguments["text"] or ""),
		parameters={"app": APP, "text": Parameter("The text, a new line pressing Enter.", required=True)},
		threaded=True,
		child=True,
	),
	Action(
		name="hidden_key",
		description="Presses a key or a shortcut in a hidden program, such as enter, escape, f1, ctrl+s or ctrl+shift+p.",
		run=lambda arguments: hidden_apps.press_keys(number(arguments, "app"), arguments["keys"] or ""),
		parameters={"app": APP, "keys": Parameter("Key names joined by +, the modifiers first.", required=True)},
		threaded=True,
		child=True,
	),
	Action(
		name="hidden_quit",
		description="Closes a hidden program and everything it started.",
		run=lambda arguments: hidden_apps.close(number(arguments, "app")),
		parameters={"app": APP},
		threaded=True,
		child=True,
	),
]


# Functions
def number(arguments: Mapping[str, str | None], name: str) -> int:
	return int(arguments[name] or "0")

