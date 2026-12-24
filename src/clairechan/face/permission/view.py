""" The detail of a tool call waiting for the user's permission, as Markdown for her bubble, with a link to the whole of it
when it is too long for the bubble. """
# Imports
import re
from collections.abc import Collection, Mapping
from pathlib import Path

from clairechan.conversations.permission import Detail, Field, Question, detail_of
from clairechan.face.bubble.options import PICKED, UNPICKED
from clairechan.face.markdown import OPTION_LINK
from clairechan.i18n import tr
from clairechan.paths import APP_DATA

# Constants
WHOLE_FILE: Path = APP_DATA / "permission.txt"
""" The whole detail of the last call she asks about, opened by the link of her bubble. """
FRENCH_TOOLS: dict[str, str] = {
	"Run a command": "Lancer une commande", "Run a PowerShell command": "Lancer une commande PowerShell",
	"Edit a file": "Modifier un fichier", "Write a file": "Écrire un fichier", "Read a file": "Lire un fichier",
	"Edit a notebook": "Modifier un notebook", "Fetch a web page": "Lire une page web", "Search the web": "Chercher sur le web",
	"Start an agent": "Lancer un agent", "Ask you questions": "Te poser des questions",
}
MARKDOWN_SIGNS: re.Pattern[str] = re.compile(r"([\\`*_\[\]<>#|~!])")


# Functions
def bubble_markdown(tool: str, tool_input: Mapping[str, object]) -> str:
	""" What the call does, for her bubble: the tool, its server, and its arguments, with a link to the rest when cut.

	>>> print(bubble_markdown("mcp__chat__send_message", {"recipient": "Alice", "text": "Hi *all*"}))
	**Send message** (MCP chat)
	<BLANKLINE>
	**Recipient**: Alice
	<BLANKLINE>
	**Text**: Hi \\*all\\*
	"""
	detail = detail_of(tool, tool_input)
	lines = [heading(detail)]
	if detail["subtitle"]:
		lines.append(f"*{escaped(detail['subtitle'])}*")
	lines.extend(field_markdown(field, field["preview"]) for field in detail["fields"])
	if detail["hidden"] or any(field["full"] for field in detail["fields"]):
		lines.append(f"[{tr('See all', 'Voir tout')}]({write_whole(tool, tool_input).as_uri()})")
	return "\n\n".join(lines)


def question_markdown(question: Question, place: int, count: int, picks: Collection[str] = ()) -> str:
	""" One of the `count` questions of a call, `place` from 1, for her bubble, the options labelled `picks` ticked.
	Its options come unnumbered in the phone's order, marked round for one answer or square for several, then what else to say,
	each a paragraph her bubble boxes for a click.

	>>> asked: Question = {"header": "Color", "question": "Which one?", "multiSelect": False, "options": [
	... 	{"label": "Red", "description": "Warm"}, {"label": "Blue", "description": ""}]}
	>>> print(question_markdown(asked, 2, 2).replace("\\n\\n", "\\n"))
	**Color** (2/2): Which one?
	[○ **Red**: Warm](clairechan:option)
	[○ **Blue**](clairechan:option)
	[○ **Other**: say "other", then your answer](clairechan:option)
	[**Chat about this**: say "no"](clairechan:option)
	>>> print(question_markdown(asked | {"multiSelect": True}, 1, 1, {"Red"}).splitlines()[4])
	[☑ **Red**: Warm](clairechan:option)
	"""
	heading = f"**{escaped(question['header'] or 'Question')}**" + (f" ({place}/{count})" if count > 1 else "")
	mark = UNPICKED if question["multiSelect"] else "○"
	choices = [
		*((PICKED if option["label"] in picks else mark, option["label"], option["description"]) for option in question["options"]),
		(mark, tr("Other", "Autre"), tr('say "other", then your answer', 'dis "autre", puis ta réponse')),
		("", tr("Chat about this", "En discuter"), tr('say "no"', 'dis "non"')),
	]
	lines = [f"{heading}: {escaped(question['question'])}"]
	if question["multiSelect"]:
		several = tr(
			"Several answers allowed: click them, or say them in one sentence.",
			"Plusieurs réponses possibles : clique dessus, ou dis-les en une phrase.",
		)
		lines.append(f"*{several}*")
	for sign, *texts in choices:
		label, description = (" ".join(escaped(text).split()) for text in texts)
		shown = f"{sign} **{label}**" + (f": {description}" if description else "")
		lines.append(f"[{shown.strip()}]({OPTION_LINK})")
	return "\n\n".join(lines)


def heading(detail: Detail) -> str:
	name = detail["tool"] if detail["server"] else tr(detail["tool"], FRENCH_TOOLS.get(detail["tool"], detail["tool"]))
	return f"**{escaped(name)}**" + (f" (MCP {escaped(detail['server'])})" if detail["server"] else "")


def field_markdown(field: Field, value: str) -> str:
	""" One argument: on its line when short, in a code block when it is code or spans lines.

	>>> field_markdown({"key": "command", "label": "Command", "preview": "", "full": "", "code": True}, "ls ```")
	'**Command**\\n````\\nls ```\\n````'
	"""
	if not field["code"] and "\n" not in value:
		return f"**{escaped(field['label'])}**: {escaped(value)}"
	fence = "`" * max([3, *(len(run) + 1 for run in re.findall(r"`+", value))])
	return f"**{escaped(field['label'])}**\n{fence}\n{value}\n{fence}"


def escaped(text: str) -> str:
	return MARKDOWN_SIGNS.sub(r"\\\1", text)


def write_whole(tool: str, tool_input: Mapping[str, object]) -> Path:
	""" Writes every argument of the call, uncut but masked, to the file her bubble's link opens. """
	detail = detail_of(tool, tool_input, limit=len(tool_input))
	parts = [detail["tool"] + (f" (MCP {detail['server']})" if detail["server"] else ""), detail["subtitle"]]
	parts.extend(f"{field['label']}:\n{field['full'] or field['preview']}" for field in detail["fields"])
	WHOLE_FILE.parent.mkdir(parents=True, exist_ok=True)
	WHOLE_FILE.write_text("\n\n".join(part for part in parts if part) + "\n", encoding="utf-8")
	return WHOLE_FILE

