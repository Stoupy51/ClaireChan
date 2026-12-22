
# Development

Where to start on her code, and how the demo video is made.

[CONTRIBUTING.md](../CONTRIBUTING.md) tells where a change goes, how a package or a data folder extends her, and the checks a pull request passes.
[CODING.md](../CODING.md) holds the rules every change follows.

```powershell
$env:CLAIRECHAN_UI_TESTS = 1; uv run pytest tests/test_desktop.py   # opens a Notepad, which takes the focus
uv run prototypes/overlay_demo.py                # plays every expression in a loop
uv run prototypes/voice_demo.py --wav clip.wav   # prints what the listener hears, from the microphone without --wav
uv run python scripts/demo_film/film.py          # renders scripts/demo_film/out/clairechan-demo.mp4 (needs Chrome and ffmpeg)
uv run python scripts/demo_film/render.py 3 b    # the last frame of act 3, in frames/
```

The demo video at the top of the README comes out of `scripts/demo_film/`: each act is an HTML scene (`acts/`, ordered and timed by `shots.js`), sought frame by frame in a headless Chrome, under the music and sounds `sound.py` synthesizes from the acts' cues.
The terminal it shows replays a real Claude Code session, `scripts/demo_film/terminal/session.cast`, recorded by `terminal/record.py`.
It is uploaded with the [gh-image](https://github.com/drogers0/gh-image) extension, as GitHub plays only an attachment under 10 MB:
`gh image scripts/demo_film/out/clairechan-demo.mp4 --repo Stoupy51/ClaireChan` prints the link to paste in place of the old one.

The sprites in `src/clairechan/content/skins/claire/` come out of `tools/sprites/`, a separate uv project described at the top of its `build.py`.

