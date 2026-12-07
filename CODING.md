
# Coding rules

Every contribution follows these rules, whoever or whatever writes it. They come from one fact: whoever reads the code next is not you, does not have your context, and opens the file looking for one answer.

[CONTRIBUTING.md](CONTRIBUTING.md) says what a pull request must pass, and [CLAUDE.md](CLAUDE.md) where each part of the code lives.


## Write for the next reader

When no rule covers a case, pick the version that costs that reader less:

1. **Can they answer their question without leaving the file?** Names, types and structure carry it, or nothing does.
2. **Is anything here impossible to guess?** That, and only that, earns a comment or a docstring line.
3. **What must they hold to read this?** A branch, a mutable, an indirection, an anonymous boolean. Each one spends a slot of their working memory.

Three habits come from writing to be judged rather than to be read. All three are banned:

- **Restating the code in prose.** A comment that paraphrases the line under it is noise, and noise teaches the reader to skip the comments that matter.
- **Proving nothing was forgotten.** An `isinstance` that pyright already made unreachable, a `try/except` with no recovery, a default for a state that cannot occur. Each one says the types are not trusted, so now nobody trusts them.
- **Abstracting for a caller that does not exist.** A wrapper, a registry, a flag, an interface with one implementation. Write the direct version. The second call site pays for the first abstraction.

Under-explaining is the cheaper mistake: a missing comment costs one reader one minute, a file of redundant ones costs every reader every time. When a comment, a helper or a parameter is arguable, leave it out.

Write in two passes. First the code, with no comments and no docstrings: if you need one to follow your own work in progress, the names or the structure are wrong. Then reread the result as the next developer, annotate only what surprised you, and delete every line that told them something they already knew. A comment written before its code records an intention and bends the code to match it. A comment written after records what the code turned out to need.


## Keep the diff small

Code is a liability. The default outcome of a task is a diff that removes about as much as it adds.

- **Flat over nested.** Early returns over deep `if/else`.
- **No defensive code.** Pyright strict is the safety net. No `isinstance`, `try/except` or fallback value for what the types already guarantee.
- **No helper called once.** No intermediate function, wrapper class or converter used from a single place. Write the linear code.
- **Comprehensions and built-ins** (`map`, `any`, `all`, `max`) over a loop with manual initialization, unless the expression becomes hard to read.
- **Search before writing.** Before adding a function, class, constant or setting, search the repo and its dependencies (stdlib, stouputils, PySide6) for something that already does it. A near-duplicate is the most expensive thing to add.
- **Replace, never run in parallel.** New code that supersedes old code deletes the old code, its call sites, its tests, its settings and its docs in the same change. No `legacy_` path, no `use_new_x` flag, no deprecated alias.
- **A parameter needs a caller today.** No parameter, setting or `**kwargs` passthrough that no current call site uses.
- **Stay inside the task.** No feature, option, logging, validation or edge case nobody asked for. An improvement you notice goes in the pull request description as a suggestion.
- **Reread the diff to shrink it.** Read `git diff` as a reviewer paid per deleted line: inline single-use helpers, merge near-duplicate branches. The pull request description gives the `git diff --stat` totals, and one line of why when the net is positive.


## Reduce cognitive load

A reader holds about four things in working memory at once. Every variable still in scope, every open branch, every "did this mutate?" spends one.

- **Write a function in paragraphs.** A blank line goes where the reader's question changes: after the guard clauses, between gathering data and acting on it, before the fallback return. Never at the start or end of a block, never inside one step.
- **A paragraph gets a header comment only when its first line does not say what it is for.** A paragraph that computes one value with no early exit becomes a named function instead.
- **Prefer `@dataclass(frozen=True)`** for configuration and values, so a reader never asks whether a callee wrote to it. Leave it mutable only when something mutates it, and say what.
- **Never pass an anonymous boolean.** A positional `True` forces the reader to open the callee. Name the thing:

```python
# WRONG
run_evaluation(dm, includes=(True, True, False))

# RIGHT
run_evaluation(dm, splits=("train", "val"))
```

- **Simplify control flow before commenting it.** Early returns for special cases, helpers for the complicated middle.
- **Order a class top-down.** The public entry point first, then what it calls, then their helpers.

Balance it against the previous section: too many abstractions cost a reader as much as too few. Extract to name a concept the reader already has to hold, never to make a function shorter.


## Comments and docstrings

- Comments explain why. Names and structure explain what. The test for a comment: name what the reader would get wrong without it. No answer, no comment.
- One line per comment, two when unavoidable. A real explanation goes in a docstring: at the top of the file, or below a constant, never as a trailing `#` on its line.
- A docstring is a summary line, the `Args:` entries that survive the rules in the Python section, and a doctest. 1 to 10 lines in practice, 15 at most.
- Never strand a fragment across lines. Wrap after a sentence or a clause, and keep inline code and quotes on one line.


## Describe what is true now

Code and documentation give the current contract, not a changelog. Git records history, and prose about a past state is redundant with the diff or wrong within a month. This covers comments, docstrings, READMEs and guides.

Delete what narrates a refactor, a fixed bug or where the code came from: "used to", "no longer", "previously", "formerly", "has been moved", "this replaces", "the old X", "extracted from".

```
WRONG   Overlap therefore no longer inflates a zone's contribution.
RIGHT   A zone tiled twice counts once, whatever density it was tiled at.
```

Runtime state that is genuinely in the past stays: "the old layer is taken off before the new one is written" describes a live disk, not the repository.


## Never write like an AI

A single long dash is enough for a reader to write the whole thing off as generated text. This applies to everything: code, comments, docstrings, text she shows, docs, commit messages, pull requests.

**Banned characters:** long dashes, the ellipsis character, the multiplication sign, arrows, curly quotes and box-drawing banners. Use `-` or "to", three dots, `x` and straight quotes instead.

**Swapping the glyph is not enough.** Recast the sentence that gave it away:

```
WRONG   Describe your content once - models and recipes are built from it.
RIGHT   Describe your content once. Models and recipes are built from it.
```

Other tells to avoid: "It's not X, it's Y", an opening "Certainly" or "Great question", tricolons everywhere, half a paragraph in bold.


## Tests

- Test behaviour through the public API with real objects. Mock only I/O at the boundary (network, key presses, the microphone).
- One test per behaviour that could plausibly break, not one per function. No tests for dataclass fields, trivial getters, constant values, or that something "is called".
- Prefer a doctest when the example also documents the function.
- Deleting or changing code deletes or changes its tests in the same diff. A suite that only grows is the same problem as code that only grows.


## Markdown files

- No new Markdown file unless the maintainer asks for it: no summary, plan, report or per-feature guide. A pull request description carries that.
- When documented behaviour changes, edit the existing file in place and delete what became false. A doc update is as short as the code change.
- A README says how to install, run and use. What the code or `--help` already tells stays out.


## Maintainability

- Prefer data-driven and parameterised logic over generated variants and copy-paste.
- **Draw module boundaries around the decisions likely to change** ([Parnas, 1972](https://doi.org/10.1145/361598.361623)). Give each hard or changeable decision to one module that hides it from the others, so revising it edits one module. Cutting along processing steps (load, transform, show) spreads each decision over every step.
- Call library helpers directly by their explicit names rather than behind a thin wrapper method.
- Inline single-use variables, and suggest improvements that help readability even when nobody asked.


## Python

### File structure

```python
""" Module docstring: optional, only when the task is hard enough to need explaining. """
# Imports
import ...

# Constants (optional)
MY_CONSTANT: str = "..."
""" Short one-line description of the constant. """

# Classes (optional)
...

# Functions (optional)
...
```

A module docstring is line 1, before the imports. A file without one opens on one blank line. The `# Imports`, `# Constants`, `# Classes` and `# Functions` banners are structural markers, not comments: they are present for each section a file has, and may be left out when a file has one section or fewer than 50 lines.

### Typing

- Everything is typed and passes pyright strict. No `Any`, no `# type: ignore`, no `cast` used to silence rather than to assert a real invariant.
- Always the latest Python. No `from __future__ import annotations` unless pyright needs it.
- Model structured data with dataclasses, frozen where it fits, not `dict[str, dict[str, ...]]` blobs.
- Build a table of dataclasses by calling the constructor on every row with keyword arguments, never by splatting tuples through a comprehension: pyright cannot tell which field is which inside `tuple[str, str, str, int, bool]`.
- Prefer `stouputils.typing` (`JsonDict`, `JsonList`, `is_generic_instance`, `convert_to_serializable`, and the `@inheritable`, `@overridable`, `@hook` markers) over redefining the same helpers.

### Naming and layout

- Everything is public by default. Prefix a name with `_` only for a core Python mechanism, or when keeping a module's internals internal is worth it. Constants are always public.
- Group module-level functions and constants into the class they belong to, with `@staticmethod` for those that need no state, when the class gives a clear namespace. Never create a class to namespace one function.
- A file around 300 lines is a signal to split it into a package. Group by feature, not by kind: modules that only make sense as a pair sit in the same package.

### Docstrings

`Args:`, `Returns:` and `Raises:`, with doctests. A docstring is written for the caller, who will not open the body: it gives what is needed to call the function correctly and nothing about how it works inside.

- Never write an `Examples:` header. Put the `>>>` lines straight into the docstring.
- Never repeat a type the signature carries. `Raises:` keeps its exception name.
- An entry earns its line by saying what the name cannot: a unit, a coordinate origin, an accepted range, what `None` means, an ordering guarantee, a shape. An entry that rephrases its parameter name is deleted, and a block where every entry does goes whole, header included.
- Align several descriptions with spaces after the colon. A description too long for one line wraps with one extra tab.

```python
""" Path of a rectangular region of a slide, rendered as a JPEG.

Args:
	x:        Left edge, in full-resolution pixels.
	max_size: Longest side of the returned image, None for full resolution.

>>> window_path(4, 0, 0)
'/api/imageinstance/4/window-0-0.jpg'
"""
```

