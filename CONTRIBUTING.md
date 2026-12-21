
# Contributing to ClaireChan

Thank you for helping her grow. This guide tells where a change goes, how ClaireChan is extended without touching its code, and what a pull request must pass.

[README.md](README.md) says how to install her and [docs/](docs) how to use her, [CODING.md](CODING.md) how code is written here, and [CLAUDE.md](CLAUDE.md) the layout of the code, module by module. What is planned lives in the issues.


## 🧪 Checks

Every pull request passes them all, on Windows. While you work, run only the tests your change reaches, as [CLAUDE.md](CLAUDE.md#checks) says; CI runs the whole suite:

```powershell
uv run ruff check
uv run pyright
uv run lint-imports
uv run pytest --doctest-modules src tests --numprocesses auto
uv run stouputils check
uvx complexipy@9.0.0 src --failed --max-complexity-allowed 15
```

A pull request that touches the PWA (`src/clairechan/hub/static/`) also passes two checks that need Node, which only CI and the contributor use, never the app. The service worker has its own `tools/pwa/tsconfig.sw.json`, as it is typed for a worker's globals:

```powershell
npx --yes -p typescript@5.9.3 tsc -p tools/pwa
npx --yes -p typescript@5.9.3 tsc -p tools/pwa/tsconfig.sw.json
npx --yes jscpd@4.3.0 --min-lines 5 --threshold 0 src/clairechan/hub/static
```

Tests mock only I/O (network, key presses, the microphone), as `tests/test_services.py` does. A function whose behaviour fits in a line or two gets a `>>>` example in its docstring, which the doctests run. `tests/conftest.py` points the user's config and data folders at the test's own folder, so no test reads or writes yours.


### Claude Code in auto mode

The auto mode classifier stops a session from writing and running code that starts another Claude Code session in auto mode, which is what this app does ("Create Unsafe Agents").
To let Claude Code work on that part, add this exception to your user settings, `~/.claude/settings.json`, since the classifier ignores a project's own settings:

```json
"autoMode": {
	"allow": [
		"$defaults",
		"In the ClaireChan repository, the app starts hidden Claude Code sessions with claude --print --permission-mode auto and sends the user's voice commands into them: writing, testing and running that launcher, including scripts that start such a session to test it, is allowed."
	]
}
```

`claude auto-mode config` shows the rules in effect. Without the exception, ask for that action explicitly in your message instead.


## ✏️ Code style

[CODING.md](CODING.md) holds the rules every change follows: writing for the next reader, a small diff, comments and docstrings, typography, tests, and the Python conventions. On top of them:

- Tabs, a line of at most 135 characters, and a `.py` file ends with two newlines.
- Code, comments, docs, commits and pull requests are in English. Text she shows or says goes through `tr(english, french)` of `i18n.py`, never in one language alone.
- A function stays under the complexity of 15 that `complexipy` checks: split it rather than raise the limit.
- A new dependency is under a permissive or weak copyleft license (MIT, BSD, Apache-2.0, LGPL, MPL), never GPL or AGPL, and the README's *License* section names it when it is not permissive.
- Commits are conventional, with a gitmoji after the colon: `feat(skins): ✨ Wear any skin folder with a skin.toml`.


## 🧩 Extending her without touching her code

ClaireChan is extended in two ways: **data folders**, which anyone can drop in a folder, and **packages**, installed beside her, whose code she finds through their entry points. No Python is ever loaded from a data folder: the hidden session writes there.

### Data folders

A data folder is a folder holding a TOML manifest with a `format` number, as a Minecraft resource pack holds its `pack.mcmeta`.

| Kind | Manifest | What it gives | Picked by |
|---|---|---|---|
| `skins` | `skin.toml` | her sprites, 850x608 PNG files named after their pose | `skin` in the config, the tray's *Appearance* menu |
| `sounds` | `sounds.toml` | her chimes, `wake` and `done`, as notes in Hz or WAV files | `sounds`, the *Voice* menu |
| `characters` | `character.toml` | her name, skin, chimes, voice, personality and wake phrase at once | `character`, the *Appearance* menu |

The docstring at the top of `modules/skins.py`, `face/sounds.py` and `modules/characters.py` gives each manifest in full, and the built-in folders of `src/clairechan/content/` are examples. Every manifest gives a `license`, which the menu shows: a folder without one is skipped.

For one id, three places are searched, the first winning:

1. the user's folder, `%APPDATA%\ClaireChan\<kind>\<id>`;
2. the folders a package ships through the `clairechan.content` entry points;
3. the built-in ones, `src/clairechan/content/<kind>/<id>`.

A folder that breaks its format is skipped, and her face tells the user why, in a bubble. A manifest of a newer `format` than this version reads is skipped too.

### Packages

A package installed in ClaireChan's environment (`uv pip install`, or a `[tool.uv.sources]` path while you develop it) declares what it brings in its `pyproject.toml`:

```toml
[project.entry-points."clairechan.actions"]
lights = "claire_lights.actions"                 # a module holding GROUP and ACTIONS

[project.entry-points."clairechan.voices"]
kokoro = "claire_kokoro.engine:KokoroVoice"      # a Synthesizer subclass, picked as voice_engine = "kokoro"

[project.entry-points."clairechan.content"]
claire_lights = "claire_lights.content"          # a package holding skins/, sounds/ or characters/ folders

[project.entry-points."clairechan.parts"]
bubble = "claire_lights.bubble:GlowingBubble"    # a subclass of the class that plays the role
```

| Group | What it adds | Read in |
|---|---|---|
| `clairechan.actions` | a group of actions: voice phrases and MCP tools at once, switched on and off in the tool matrix | `face/actions/__init__.py` |
| `clairechan.voices` | a voice engine | `voice/engines/__init__.py` |
| `clairechan.content` | data folders | `modules/__init__.py` |
| `clairechan.parts` | a subclass replacing one of her parts | `parts.py` |

A package imports only from `clairechan.api`, whose names keep their meaning within a major version: `Action`, `Parameter` and `Group` for actions, `Synthesizer`, `Spoken` and `Vowels` for a voice engine, `tr`, `Report` and `Picture` for what she says, `find`, `folders`, `located` and `Folder` for data folders. Anything else of `clairechan` may change in any version. A package that fails to load is skipped, and her face tells it.

A group of actions looks like a built-in one (see *Adding an action* in [CLAUDE.md](CLAUDE.md)):

```python
from clairechan.api import Action, Group, tr

GROUP: Group = Group("lights", "Lights")
ACTIONS: list[Action] = [
	Action(
		name="lights_off",
		description="Turns the room's lights off.",
		phrases=r"(?:turn|switch) (?:off|out) the lights?|éteins la lumière",
		run=lambda _arguments: tr("Lights off.", "Lumière éteinte."),
	),
]
```

### Replaceable parts

Each class `parts.ROLES` lists (her windows, `Assistant`, the avatar, the bubble, the tray, the core, the sessions, the listener, her voice, the hub link...) is built through `parts.part(role, default)`, so a package replaces it with a subclass. It imports the class to derive from in `clairechan.api.face` (her windows, `Assistant`, the avatar, the pill, the bubble, the tray, the menu) or in `clairechan.api.core` (the rest), with the types their marked members name. Importing `clairechan.api` or `clairechan.api.face` loads nothing of the PC app. Several packages replacing one role are combined through Python's method resolution order, in the order of the config's `modules` key, the last one winning: each override calls `super()`.

What a subclass may count on is marked with the decorators of [stouputils](https://github.com/Stoupy51/stouputils):

- `@stp.inheritable` on the class of each role;
- `@stp.overridable` on a method that does a job a package may do otherwise;
- `@stp.hook` on a method called at a fixed point of the flow, which does nothing by default or gives its input back;
- `@stp.abstract` on a method a subclass must write, such as `Synthesizer.synthesize`.

`tests/parts_api.txt` keeps every marked member, so that a change to this public API shows in a pull request. After a deliberate change, write it again and commit it with the change:

```powershell
$env:CLAIRECHAN_SNAPSHOT = 1; uv run pytest tests/test_parts.py
```

Never rename or remove a marked member lightly: writing the snapshot again refuses a member gone or changed unless the major version in `pyproject.toml` went up first. A new role goes in `parts.ROLES` and is built with `part`.


## 🗂️ Where a change goes

- **A new action**: one `Action(...)` in its group's module or package of `face/actions/`, as *Adding an action* in [CLAUDE.md](CLAUDE.md) says, and a row in the table of [docs/actions.md](docs/actions.md). Never list an action anywhere else.
- **A Claude Code format** (a panel, a stream-json line, a transcript, a hook): only in `claude_code/`, with a probe in `claude_code/probes.py`, which her face runs when `claude --version` changes. `codex/` does the same for `codex app-server`.
- **Something the face can do**: in the face (`face/`, which holds the actions and their services). A change to a module the core loads restarts the whole app and cuts the session's work; a change to the face restarts only the face.
- **A long task**: on a thread of its own, or `threaded=True` on its action, since actions run on the Qt thread.
- **A sprite of the default skin**: through `tools/sprites/`, a separate project; a new skin is better shipped as a data folder.


## 📬 Pull requests

- One subject per pull request; a large change comes as a native stack of pull requests (`gh stack`), whose branches live on this repository. Before adding one on top, check which of those below were merged and whether they conflict, and bring the stack up to date with `gh stack sync` when they do.
- A plan of several pull requests is tracked by an issue with a sub-issue per part, linked as GitHub sub-issues and ticked and closed as its pull requests merge.
- Its description says what changes, the decisions a reviewer should weigh, how it was tested, and the measures before and after.
- A move of files comes in two commits and is merged with a merge commit, never squashed: a pure `git mv` that `git blame` follows, then the imports, whose hash goes in `.git-blame-ignore-revs`, as does a commit that only splits a module. GitHub reads that file; `git config blame.ignoreRevsFile .git-blame-ignore-revs` has a local `git blame` read it too.
- A change a user sees updates the README or its page of `docs/`; a change of layout updates CLAUDE.md.

