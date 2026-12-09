""" The windows of the user's applications, read and used through UI Automation without ever taking the focus from a game.

Pressing a button of Firefox and filling a classic Windows field leave the focus where it is.
Any other action brings its window to the front, as UI Automation gives the application that right,
so it waits until the user is away from keyboard and mouse.
"""
# Imports
import ctypes
import functools
import os
import re
import time
from _ctypes import COMError
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from ctypes import windll, wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import comtypes.client
import uiautomation as auto
from PySide6.QtGui import QImage

from clairechan.config import Config
from clairechan.face.actions.report import Picture
from clairechan.i18n import tr
from clairechan.paths import CAPTURES

if TYPE_CHECKING:
	from comtypes.gen.UIAutomationClient import IUIAutomation, IUIAutomationElement

# Constants
COM: ThreadPoolExecutor = ThreadPoolExecutor(max_workers=1, initializer=auto.InitializeUIAutomationInCurrentThread)
""" UI Automation's objects only work on the thread that made them, so every call goes through this one. """
ELEMENTS: dict[str, Element] = {}
""" What the last `read_window` listed, by the number it gave. """
JUDGED: dict[str, Element | None] = {}
""" What `permission` found under each number it judged, which `usable` must find again: another conversation reads a window and
the numbers change meaning between the question and the action. """
CHROMIUM: str = "Chrome_WidgetWin_1"
""" Window class of Chromium and Electron (Edge, VS Code, Discord), which build a page's elements once asked, in about 3 s. """
AWAKE: set[int] = set()
""" Processes already asked for their elements. """
ASLEEP_BELOW: int = 50
""" Fewer elements than this in a Chromium window means it has not built its page yet, which shows hundreds. """
WAKE_S: float = 4.0
WAKE_POLL_S: float = 0.5
SHOWN: tuple[int, ...] = (auto.PropertyId.ControlTypeProperty, auto.PropertyId.NameProperty, auto.PropertyId.ValueValueProperty)
""" Properties `read_window` lists, read in the same request as the elements: one call each would take seconds. """
DESCENDANTS: int = 4
""" `TreeScope_Descendants`. """
APPROVAL_S: float = 600.0
""" How long the user's yes to acting in an application lasts. """
APPROVED: dict[str, float] = {}
""" When the user's yes to acting in an application, by its program, runs out. """
GRANTED: dict[str, float] = {}
""" When the user's spoken permission to act in an application the config only lets her read runs out. """
SENSITIVE: re.Pattern[str] = re.compile(
	r"\b(?:send|submit|pay|buy|purchase|checkout|order|confirm|delete|remove|erase|publish|post|transfer|password|sign in|log in"
	r"|envoyer|valider|payer|acheter|commander|confirmer|supprimer|effacer|publier|virement|mot de passe|connexion|se connecter)\b",
	re.IGNORECASE,
)
""" Names of elements she asks about every time, whatever the application and the yes she already has. """
ACTING_TOOLS: frozenset[str] = frozenset({"mcp__clairechan__press", "mcp__clairechan__fill"})
NEVER: frozenset[str] = frozenset({"windowsterminal.exe", "openconsole.exe", "conhost.exe", "cmd.exe", "powershell.exe", "pwsh.exe"})
""" Terminals, which would give her a shell outside Claude Code's permissions, whatever the config says. """
LISTED_TYPES: frozenset[str] = frozenset({
	"Button", "CheckBox", "ComboBox", "Edit", "Hyperlink", "ListItem", "MenuItem", "RadioButton", "TabItem", "TreeItem",
})
""" Types of element listed even without a name, as she may act on them. """
MAX_LINES: int = 600
MAX_TEXT: int = 200
""" Letters of a name or a value kept in the listing. """
CAPTURE: Path = CAPTURES / "window.png"
""" Where `look_window` draws a window. """
QUIET_S: float = 3.0
""" How long the user leaves keyboard and mouse alone before she does something that brings a window to the front. """
QUIET_WAIT_S: float = 20.0
""" How long she waits for that, within the 30 s a tool call has. """
FULL_SCREEN_STATES: frozenset[int] = frozenset({2, 3, 4})
""" `SHQueryUserNotificationState` values of a full screen application, a Direct3D game or a presentation. """
PROCESS_QUERY_LIMITED_INFORMATION: int = 0x1000
WM_SETTEXT: int = 0x000C
WINDOW_VISITOR = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
""" The callback `EnumWindows` takes. """
PW_RENDERFULLCONTENT: int = 2
""" Has `PrintWindow` draw what Chromium and Firefox render with the GPU, which it leaves black otherwise. """


# Classes
@dataclass(frozen=True)
class Element:
	""" Something `read_window` listed, which `press` and `fill` act on by its number. """
	control: auto.Control
	app: str
	""" File name of its application's program, in lower case. """
	label: str
	""" Its type, name and value, as listed. """


class RefusedError(Exception):
	""" Why she cannot do what the tool asks, told to the session as the tool's answer. """


class LastInput(ctypes.Structure):
	""" `LASTINPUTINFO`, the time of the user's last key press or mouse move. """
	_fields_ = (("size", wintypes.UINT), ("ticks", wintypes.DWORD))


# Functions
def com[**P, R](function: Callable[P, R]) -> Callable[P, R | str]:
	""" Runs the tool on `COM`, and answers why it did nothing when it is RefusedError or its element is gone. """
	@functools.wraps(function)
	def run(*args: P.args, **kwargs: P.kwargs) -> R | str:
		try:
			return COM.submit(function, *args, **kwargs).result()
		except RefusedError as refusal:
			return str(refusal)
		except COMError as error:
			return tr(f"It failed ({error}): read the window again.", f"Ça a échoué ({error}) : relis la fenêtre.")
	return run


def list_windows() -> str:
	""" The visible windows the config lets her use, found through Win32: UI Automation waits a minute for a stuck program. """
	handles: list[int] = []

	def visit(handle: int, _: int) -> bool:
		handles.append(handle)
		return True

	windll.user32.EnumWindows(WINDOW_VISITOR(visit), 0)
	windows = [
		(handle, title, *access(window_pid(handle)))
		for handle in handles if auto.IsWindowVisible(handle) and (title := auto.GetWindowText(handle))
	]
	lines = [f"{handle}: {title} ({app}, {level})" for handle, title, app, level in windows if level]
	return "\n".join(lines) or tr(
		"No window of an application I may use is open.", "Aucune fenêtre d'une application que je peux utiliser n'est ouverte.",
	)


@com
def read_window(window: str) -> str:
	control, app, level = open_window(window)
	if control.ProcessId not in AWAKE and control.ClassName == CHROMIUM:
		wake(control)
	AWAKE.add(control.ProcessId)
	return listing(control, app, level)


@com
def look_window(window: str) -> Picture:
	control, _app, _level = open_window(window)
	hwnd = control.NativeWindowHandle
	if windll.user32.IsIconic(hwnd):
		raise RefusedError(tr("The window is minimized, so it draws nothing.", "La fenêtre est réduite, elle ne dessine rien."))
	draw(hwnd).save(str(CAPTURE))
	return Picture(said=tr(f"Drawn in {CAPTURE}.", f"Dessinée dans {CAPTURE}."), path=CAPTURE)


@com
def press(element: str) -> str:
	found = usable(element)
	done = tr(f"Pressed {found.label}.", f"J'ai appuyé sur {found.label}.")
	if found.control.FrameworkId == "Gecko":
		found.control.GetLegacyIAccessiblePattern().DoDefaultAction()
		return done
	return in_front(lambda: press_now(found.control), done)


@com
def fill(element: str, text: str) -> str:
	found = usable(element)
	done = tr(f"Wrote into {found.label}.", f"J'ai écrit dans {found.label}.")
	hwnd = found.control.NativeWindowHandle
	if hwnd and (found.control.ClassName == "Edit" or found.control.ClassName.startswith("RichEdit")):
		windll.user32.SendMessageW(hwnd, WM_SETTEXT, 0, text)
		return done
	value = found.control.GetPattern(auto.PatternId.ValuePattern)
	if not isinstance(value, auto.ValuePattern):
		raise RefusedError(tr(f"{found.label} takes no text.", f"{found.label} ne prend pas de texte."))
	return in_front(lambda: value.SetValue(text), done)


def permission(tool: str, tool_input: dict[str, object], name: str = "Claire") -> str | None:
	""" Why the session must ask the user before this tool call: her first action in an application since the app started.
	`name` is her name, which the reason starts with. """
	if tool not in ACTING_TOOLS:
		return None
	number = str(tool_input.get("element"))
	found = JUDGED[number] = ELEMENTS.get(number)

	if not found:
		return None
	if SENSITIVE.search(found.label):
		return f"{name} acts on a sensitive element in {found.app}: {found.label}"
	if APPROVED.get(found.app, 0.0) > time.monotonic():
		return None
	return f"{name} acts in {found.app} for the first time in {round(APPROVAL_S / 60)} min: {found.label}"


def access(pid: int) -> tuple[str, str]:
	""" The file name of the process's program in lower case, and what she may do in it: "read", "act", or "" for nothing. """
	app = executable(pid)
	return app, "" if pid == os.getpid() or app in NEVER else level(app)


def level(app: str) -> str:
	""" What the config lets her do in this program, "act" while the user's spoken permission lasts for a program set to "read". """
	configured = Config.load().apps.get(app, "")
	return "act" if configured == "read" and GRANTED.get(app, 0.0) > time.monotonic() else configured


def allow_acting(application: str) -> str:
	""" Lets her act for `APPROVAL_S` in an application the config only lets her read. """
	app = application.strip().lower().removesuffix(".exe") + ".exe"
	configured = Config.load().apps.get(app, "")
	if configured != "read":
		return tr(f"{app} is not set to read in the config.", f"{app} n'est pas en lecture dans la config.")
	GRANTED[app] = time.monotonic() + APPROVAL_S
	minutes = round(APPROVAL_S / 60)
	return tr(f"Done, I can act in {app} for {minutes} min.", f"C'est fait, je peux agir dans {app} pendant {minutes} min.")


def executable(pid: int) -> str:
	process = windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
	path = ctypes.create_unicode_buffer(1024)
	windll.kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(wintypes.DWORD(len(path))))
	windll.kernel32.CloseHandle(process)
	return Path(path.value).name.lower()


def open_window(window: str) -> tuple[auto.Control, str, str]:
	""" The window `list_windows` gave this id, or the frontmost one of this program, its application and what she may do in it. """
	if window.isdigit():
		control = auto.ControlFromHandle(int(window))
	else:
		program = window.lower().removesuffix(".exe") + ".exe"
		control = next((w for w in auto.GetRootControl().GetChildren() if w.Name and executable(w.ProcessId) == program), None)
	if not control:
		raise RefusedError(tr("No such window is open: list them.", "Aucune fenêtre de ce nom n'est ouverte : liste-les."))

	app, level = access(control.ProcessId)
	if not level:
		raise RefusedError(tr(f"The user did not open {app} to me.", f"L'utilisateur ne m'a pas ouvert {app}."))
	return control, app, level


def listing(control: auto.Control, app: str, level: str) -> str:
	""" The window's title and its elements, numbered for `press` and `fill`. """
	ELEMENTS.clear()
	lines = [f"{control.Name} ({app}, {level})"]
	for element in on_screen(control):
		if len(ELEMENTS) == MAX_LINES:
			lines.append(tr("And more, not listed.", "Et d'autres, non listés."))
			break
		if label := describe(element):
			number = str(len(ELEMENTS) + 1)
			ELEMENTS[number] = Element(auto.Control(element=element), app, label)
			lines.append(f"[{number}] {label}")
	return "\n".join(lines)


def wake(control: auto.Control) -> None:
	""" Waits until a Chromium window that has not built its page yet has built it, `WAKE_S` at most. """
	deadline = time.monotonic() + WAKE_S
	first = previous = len(on_screen(control))
	while first < ASLEEP_BELOW and time.monotonic() < deadline:
		time.sleep(WAKE_POLL_S)
		count = len(on_screen(control))
		if count == previous > first:
			return
		previous = count


def on_screen(control: auto.Control) -> list[IUIAutomationElement]:
	""" The window's elements shown on screen, in tree order, with their properties of `SHOWN` already read. """
	uia = automation()
	request = uia.CreateCacheRequest()
	for property_id in SHOWN:
		request.AddProperty(property_id)
	shown = uia.CreatePropertyCondition(auto.PropertyId.IsOffscreenProperty, value=False)
	found = uia.ElementFromHandle(control.NativeWindowHandle).FindAllBuildCache(DESCENDANTS, shown, request)
	return [found.GetElement(index) for index in range(found.Length)]


@functools.cache
def automation() -> IUIAutomation:
	""" UI Automation's own interface, for the cached requests that `uiautomation` leaves out. """
	comtypes.client.GetModule("UIAutomationCore.dll")
	from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation
	return comtypes.client.CreateObject(CUIAutomation, interface=IUIAutomation)


def describe(element: IUIAutomationElement) -> str:
	""" Its type, name and value as listed, empty for a container with nothing to say. """
	kind = auto.ControlTypeNames[element.CachedControlType].removesuffix("Control")
	name = element.CachedName.strip()[:MAX_TEXT]
	value = element.GetCachedPropertyValue(auto.PropertyId.ValueValueProperty) if kind in ("Edit", "ComboBox") else ""
	text = value[:MAX_TEXT] if isinstance(value, str) else ""
	if not (name or text or kind in LISTED_TYPES):
		return ""
	return f'{kind} "{name}"' + (f' = "{text}"' if text else "")


def draw(hwnd: int) -> QImage:
	""" What the window shows, even behind other windows. """
	rect = wintypes.RECT()
	windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
	# Typed handles: `uiautomation` has some of these calls give 64-bit ones, which a bare int argument cannot take
	screen = wintypes.HDC(windll.user32.GetDC(0))
	memory = wintypes.HDC(windll.gdi32.CreateCompatibleDC(screen))
	bitmap = wintypes.HBITMAP(windll.gdi32.CreateCompatibleBitmap(screen, rect.right - rect.left, rect.bottom - rect.top))
	windll.gdi32.SelectObject(memory, bitmap)
	windll.user32.PrintWindow(hwnd, memory, PW_RENDERFULLCONTENT)
	image = QImage.fromHBITMAP(bitmap.value or 0)
	windll.gdi32.DeleteObject(bitmap)
	windll.gdi32.DeleteDC(memory)
	windll.user32.ReleaseDC(0, screen)
	return image


def usable(element: str) -> Element:
	""" The element `read_window` listed under this number, once the user lets her act in its application. """
	found = ELEMENTS.get(element)
	if element in JUDGED and JUDGED.pop(element) is not found:
		raise RefusedError(tr(
			"Another window was read since I was allowed this: read the window again.",
			"Une autre fenêtre a été lue depuis mon autorisation : relis la fenêtre.",
		))
	if not found:
		raise RefusedError(tr("No element has this number: read the window again.", "Aucun élément n'a ce numéro, relis la fenêtre."))
	if found.app in NEVER or level(found.app) != "act":
		raise RefusedError(tr(f"The user lets me only read {found.app}.", f"L'utilisateur me laisse seulement lire {found.app}."))
	if APPROVED.get(found.app, 0.0) <= time.monotonic():
		APPROVED[found.app] = time.monotonic() + APPROVAL_S
	return found


def in_front(act: Callable[[], object], done: str) -> str:
	""" Does what brings a window to the front, then gives the user their window back.

	It waits until they leave keyboard and mouse alone, with nothing full screen, in an application of the config, never a game.
	"""
	deadline = time.monotonic() + QUIET_WAIT_S
	while idle_s() < QUIET_S or full_screen() or not access(window_pid(windll.user32.GetForegroundWindow()))[1]:
		if time.monotonic() > deadline:
			return tr(
				"Not done, so as not to disturb the user: they kept using the keyboard or mouse, "
				"or were in a full screen application or one the config does not list, such as a game.",
				"Pas fait, pour ne pas déranger l'utilisateur : il utilisait le clavier ou la souris, "
				"ou était dans une application en plein écran ou absente de la config, comme un jeu.",
			)
		time.sleep(0.2)

	previous = windll.user32.GetForegroundWindow()
	act()
	if windll.user32.GetForegroundWindow() != previous and (window := auto.ControlFromHandle(previous)):
		window.SetFocus()
	return done


def press_now(control: auto.Control) -> None:
	""" Presses the element through the first pattern it has of those a click would use, a gone element having none. """
	if isinstance(invoke := control.GetPattern(auto.PatternId.InvokePattern), auto.InvokePattern):
		invoke.Invoke()
	elif isinstance(toggle := control.GetPattern(auto.PatternId.TogglePattern), auto.TogglePattern):
		toggle.Toggle()
	elif isinstance(item := control.GetPattern(auto.PatternId.SelectionItemPattern), auto.SelectionItemPattern):
		item.Select()
	elif isinstance(expand := control.GetPattern(auto.PatternId.ExpandCollapsePattern), auto.ExpandCollapsePattern):
		expand.Collapse() if expand.ExpandCollapseState == auto.ExpandCollapseState.Expanded else expand.Expand()
	elif legacy := control.GetLegacyIAccessiblePattern():
		legacy.DoDefaultAction()
	else:
		raise RefusedError(tr("This element is gone: read the window again.", "Cet élément n'existe plus, relis la fenêtre."))


def idle_s() -> float:
	""" Seconds since the user last pressed a key or moved the mouse. """
	last = LastInput(ctypes.sizeof(LastInput))
	windll.user32.GetLastInputInfo(ctypes.byref(last))
	return (windll.kernel32.GetTickCount() - last.ticks) % 2**32 / 1000


def window_pid(handle: int) -> int:
	pid = wintypes.DWORD()
	windll.user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
	return pid.value


def full_screen() -> bool:
	state = ctypes.c_int()
	windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
	return state.value in FULL_SCREEN_STATES

