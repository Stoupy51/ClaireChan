""" What a tool call waiting for the user's permission does, in detail: the tool by a readable name, the MCP server it
belongs to, and its main arguments, long ones cut and secrets masked. Her bubble, the hub's PWA and its notifications
show the same detail, which needs neither Qt nor the user's language. """
# Imports
import json
import re
from collections.abc import Mapping
from typing import TypedDict

import msgspec
from stouputils.typing import JsonDict

# Constants
PREVIEW_CHARS: int = 240
""" The most of an argument shown at first, the rest behind a link or a button. """
PREVIEW_LINES: int = 6
FULL_CHARS: int = 4000
""" The most of an argument kept for whoever asks to see the rest. """
MAX_FIELDS: int = 8
""" Arguments shown of a tool that takes more, the last ones being the least telling. """
MASK: str = "********"
SECRET_KEY: re.Pattern[str] = re.compile(
	r"pass(word|wd|phrase)?$|secret|token|api_?key|apikey|auth(orization)?$|credential|private_?key|cookie|session_?id|^pin$",
	re.IGNORECASE,
)
""" The name of an argument whose whole value is a secret. """
SECRET_TEXT: tuple[re.Pattern[str], ...] = (
	re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", re.DOTALL),
	re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"),
	re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}|\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{30,}"),
	re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+"),
	re.compile(r"(?<![\w+=-])(?=[\w+=-]*[a-z])(?=[\w+=-]*[A-Z])(?=[\w+=-]*\d)[\w+=-]{32,}"),
)
""" Text that looks like a key or a token wherever it stands: a private key, the known prefixes of API keys and tokens,
a JWT, and any long run of letters of both cases and digits. A git hash, in lowercase, is not one. """
SECRET_WORD: str = r"(?:[\w-]*(?:pass(?:word|wd|phrase)?|secret|token|api[_-]?key)(?![a-z])[\w-]*|auth(?:orization)?\b)"
SECRET_ASSIGNED: re.Pattern[str] = re.compile(
	rf"(?P<name>(?:(?:--?|\b){SECRET_WORD}['\"]?\s*[=:]\s*|--?{SECRET_WORD}\s+)(?:(?:Bearer|Basic|Token)\s+)?|\b(?:Bearer|Basic)\s+)"
	r"(?P<value>\"[^\"]*\"|'[^']*'|[^\s'\",;&|]+)",
	re.IGNORECASE,
)
""" A secret given its name in a command or a text: `password=...`, `--token ...`, `"api_key": "..."`, `Bearer ...`. """
URL_CREDENTIALS: re.Pattern[str] = re.compile(r"(?P<scheme>[a-z][a-z0-9+.-]*://)(?P<user>[^/\s:@]+):[^/\s@]+@", re.IGNORECASE)
CODE_KEYS: frozenset[str] = frozenset({
	"command", "code", "script", "query", "sql", "pattern", "old_string", "new_string", "file_path", "notebook_path", "path",
})
""" Arguments shown as code, in a monospace font that keeps their spacing. """
ACTING_TOOLS: tuple[str, ...] = ("mcp__clairechan__press", "mcp__clairechan__fill")
""" Her tools that act in an application of the PC, which her face may want the user asked about before the call. """
QUESTION_TOOL: str = "AskUserQuestion"
""" The tool whose call asks the user questions, answered by a pick among their options rather than by yes or no. """
CHAT_ABOUT_IT: str = (
	"The user wants to talk these questions over rather than pick an answer. "
	"Ask them what they would like to clarify, then ask again if it still matters."
)
""" What a refused `QUESTION_TOOL` tells the model, as Claude Code's own "Chat about this" does. """
FIRST_KEYS: tuple[str, ...] = (
	"command", "file_path", "notebook_path", "path", "url", "recipient", "to", "user", "user_id", "channel", "channel_id",
	"chat_id", "subject", "title", "query", "pattern",
)
""" The arguments that tell first what a call works on, shown before the others. """
HIDDEN_KEYS: frozenset[str] = frozenset({"description", "dangerouslyDisableSandbox", "run_in_background", "timeout"})
""" Arguments of the built-in tools that say nothing of what the call does: the description is the subtitle. """
TOOL_NAMES: dict[str, str] = {
	"Bash": "Run a command", "PowerShell": "Run a PowerShell command", "Edit": "Edit a file", "MultiEdit": "Edit a file",
	"Write": "Write a file", "Read": "Read a file", "NotebookEdit": "Edit a notebook", "WebFetch": "Fetch a web page",
	"WebSearch": "Search the web", "Agent": "Start an agent", "Task": "Start an agent",
	"AskUserQuestion": "Ask you questions",
}
""" The built-in tools by what they do, which the bubble and the PWA translate. """


# Classes
class Field(TypedDict):
	""" One argument of the call: its name made readable, its value masked and cut, and its whole value when cut. """
	key: str
	label: str
	preview: str
	full: str
	code: bool


class Option(TypedDict):
	label: str
	description: str


class Question(TypedDict):
	""" One question of `QUESTION_TOOL`, with Claude Code's own keys, which the PWA shows with a button per option. """
	header: str
	question: str
	multiSelect: bool
	options: list[Option]


class Choice(msgspec.Struct, frozen=True):
	""" An option of a question as the model wrote it. """
	label: str = ""
	description: str = ""


class Asked(msgspec.Struct, frozen=True, rename="camel"):
	""" A question as the model wrote it. """
	header: str = ""
	question: str = ""
	multi_select: bool = False
	options: list[Choice] = []


class Detail(TypedDict):
	""" A tool call waiting for permission, as her bubble and the PWA show it. """
	tool: str
	""" The tool by a readable name. """
	name: str
	""" The tool's own name, as Claude Code calls it. """
	server: str
	""" The MCP server the tool belongs to, empty for a built-in tool. """
	subtitle: str
	""" What the call says it does, such as the description Claude gives a command. """
	fields: list[Field]
	hidden: int
	""" How many more arguments the call has than it shows. """
	questions: list[Question]
	""" What `QUESTION_TOOL` asks, empty for any other tool. """


# Functions
def detail_of(tool: str, tool_input: Mapping[str, object], limit: int = MAX_FIELDS) -> Detail:
	""" What the call `tool` with `tool_input` does, its first `limit` arguments in the order that tells it best.

	>>> detail = detail_of("mcp__chat__send_message", {"recipient": "Alice", "text": "Hello"})
	>>> detail["tool"], detail["server"], [(field["label"], field["preview"]) for field in detail["fields"]]
	('Send message', 'chat', [('Recipient', 'Alice'), ('Text', 'Hello')])
	>>> detail_of("Bash", {"command": "git status", "description": "Show status"})["subtitle"]
	'Show status'
	>>> asked = {"header": "Color", "question": "Which one?", "options": [{"label": "Red", "description": "Warm"}]}
	>>> print(detail_of(QUESTION_TOOL, {"questions": [asked]})["fields"][0]["preview"])
	Which one?
	- Red: Warm
	"""
	if tool == QUESTION_TOOL and (questions := questions_of(tool_input)):
		fields = [question_field(question) for question in questions]
		return {
			"tool": TOOL_NAMES[tool], "name": tool, "server": "", "subtitle": "", "fields": fields, "hidden": 0,
			"questions": questions,
		}

	server, name = split_name(tool)
	shown = [key for key in tool_input if key not in HIDDEN_KEYS or server]
	shown.sort(key=lambda key: FIRST_KEYS.index(key) if key in FIRST_KEYS else len(FIRST_KEYS))
	subtitle = "" if server else mask_text(str(tool_input.get("description") or ""))
	return {
		"tool": TOOL_NAMES.get(tool) or readable(name), "name": tool, "server": server, "subtitle": subtitle,
		"fields": [field_of(key, tool_input[key]) for key in shown[:limit]], "hidden": max(0, len(shown) - limit),
		"questions": [],
	}


def questions_of(tool_input: Mapping[str, object]) -> list[Question]:
	""" The questions `QUESTION_TOOL` asks, none when they are not in the shape the tool takes.

	>>> questions_of({"questions": [{"question": "Which one?", "options": [{"label": "Red"}]}]})[0]["options"]
	[{'label': 'Red', 'description': ''}]
	>>> questions_of({"questions": "Which one?"})
	[]
	"""
	try:
		asked = msgspec.convert(tool_input.get("questions") or [], list[Asked])
	except msgspec.ValidationError:
		return []
	return [{
		"header": question.header, "question": question.question, "multiSelect": question.multi_select,
		"options": [{"label": option.label, "description": option.description} for option in question.options],
	} for question in asked]


def question_field(question: Question) -> Field:
	""" A question as one argument, for what shows only arguments, such as her bubble: its text, then an option a line. """
	lines = [question["question"], *(f"- {option['label']}: {option['description']}" for option in question["options"])]
	return {"key": "questions", "label": question["header"] or "Question", "preview": "\n".join(lines), "full": "", "code": False}


def answered(tool_input: JsonDict, answers: Mapping[str, object]) -> JsonDict:
	""" The input `QUESTION_TOOL` runs with once the user picked, which Claude Code gives the model as the user's answers:
	one per question by its text, the labels picked of a multiple choice joined by commas. Any other answer is dropped.

	>>> answered({"questions": [{"question": "Which one?"}]}, {"Which one?": "Red", "Unasked": "Blue"})["answers"]
	{'Which one?': 'Red'}
	"""
	asked = {question["question"] for question in questions_of(tool_input)}
	return tool_input | {"answers": {text: str(label) for text, label in answers.items() if text in asked}}


def refusal(tool_input: Mapping[str, object], reason: str) -> str:
	""" What a call the user refused tells the model: `reason`, or `CHAT_ABOUT_IT` for the input of `QUESTION_TOOL`.

	>>> refusal({"command": "ls"}, "No.")
	'No.'
	>>> refusal({"questions": []}, "No.") == CHAT_ABOUT_IT
	True
	"""
	return CHAT_ABOUT_IT if isinstance(tool_input.get("questions"), list) else reason


def split_name(tool: str) -> tuple[str, str]:
	""" The MCP server of a tool, empty for a built-in one, and the tool's own name on it.

	>>> split_name("mcp__claude_ai_Gmail__send_email")
	('claude.ai Gmail', 'send_email')
	>>> split_name("Bash")
	('', 'Bash')
	"""
	parts = tool.split("__")
	if len(parts) < 3 or parts[0] != "mcp":
		return "", tool
	server = parts[1]
	if server.startswith("claude_ai_"):
		server = "claude.ai " + server.removeprefix("claude_ai_").replace("_", " ")
	return server, "__".join(parts[2:])


def readable(name: str) -> str:
	""" A tool's or an argument's name as words: `send_message` and `sendMessage` both read `Send message`.

	>>> readable("sendMessage"), readable("file_path"), readable("URL")
	('Send message', 'File path', 'URL')
	"""
	words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ").replace("-", " ").split()
	if not words:
		return name
	text = " ".join(word if word.isupper() and len(word) > 1 else word.lower() for word in words)
	return text[0].upper() + text[1:]


def field_of(key: str, value: object) -> Field:
	""" One argument, masked when its name says it is a secret, and cut when long.

	>>> field_of("password", "hunter2")["preview"]
	'********'
	>>> field_of("count", 3)["preview"]
	'3'
	>>> field = field_of("edits", {"old": "a"})
	>>> field["preview"].splitlines(), field["code"]
	(['{', '  "old": "a"', '}'], True)
	"""
	nested = isinstance(value, dict | list)
	text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2 if nested else None)
	text = MASK if SECRET_KEY.search(key) and text else mask_text(text)
	preview = cut(text)
	whole = text[:FULL_CHARS] + ("..." if len(text) > FULL_CHARS else "")
	code = key in CODE_KEYS or nested
	return {"key": key, "label": readable(key), "preview": preview, "full": whole if preview != text else "", "code": code}


def cut(text: str) -> str:
	""" The start of a long text, ended by three dots, within `PREVIEW_CHARS` letters and `PREVIEW_LINES` lines.

	>>> cut("short")
	'short'
	>>> len(cut("x" * 1000)) == PREVIEW_CHARS
	True
	>>> cut("\\n".join("abcdefgh"))
	'a\\nb\\nc\\nd\\ne\\nf...'
	"""
	lines = text.split("\n")
	start = "\n".join(lines[:PREVIEW_LINES])
	if len(start) > PREVIEW_CHARS:
		return start[:PREVIEW_CHARS - 3].rstrip() + "..."
	return start + "..." if len(lines) > PREVIEW_LINES else start


def mask_text(text: str) -> str:
	""" The text with what looks like a secret replaced by `MASK`, the name it is given kept.

	>>> mask_text("curl -H 'Authorization: Bearer abc.def' https://bob:hunter2@example.com")
	"curl -H 'Authorization: Bearer ********' https://bob:********@example.com"
	>>> mask_text("mysql --password=hunter2 -e 'select 1'")
	"mysql --password=******** -e 'select 1'"
	>>> mask_text("git show 3f2a9c1e5b7d4a6f8e0c2b4d6f8a0c2e4b6d8f0a")
	'git show 3f2a9c1e5b7d4a6f8e0c2b4d6f8a0c2e4b6d8f0a'
	"""
	text = URL_CREDENTIALS.sub(lambda found: f"{found['scheme']}{found['user']}:{MASK}@", text)
	text = SECRET_ASSIGNED.sub(lambda found: found["name"] + quoted_mask(found["value"]), text)
	for pattern in SECRET_TEXT:
		text = pattern.sub(MASK, text)
	return text


def quoted_mask(value: str) -> str:
	""" The mask in the quotes the secret had, so that a command still reads as one. """
	return f"{value[0]}{MASK}{value[0]}" if value[:1] in ("'", '"') and len(value) > 1 else MASK

