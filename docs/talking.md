
# Talking to her

How to start her, wake her, dictate, answer her permissions and questions, and what her bubble, menu and voice do.

## Starting her

```powershell
uv run clairechan
```

The app starts in the background and keeps running until you quit it from her tray icon.
She then says goodbye and stays on screen until the app has quit, which takes up to 3 minutes when she first compacts a long conversation.
She starts on the conversation you last talked to.
A request said while she works is sent at once: Claude Code takes it at the next step of the running turn, which answers both.
Only a permission she asks, a compaction you asked for, or in the Remote Control mode a question Claude Code shows on its terminal, holds it until it is settled.

Her own lines are in French when you speak French, in English otherwise.

## Speaking to her

Say *"Hey Claire, ..."*: she shows up as soon as she hears it, shows the sentence she understood, then what the session does and its answer.
Or hold the push to talk keys, which "Push to talk" in her tray menu records, while you speak: she sends what you said when you release them.
Pressing them stops her voice.

You may pause while you speak: she sends your request after 15 s of silence, or as soon as you say *"done"* (or *"terminé"*) as a sentence of its own after a pause, or end it with *"over"* (or *"c'est tout"*).
*"Cancel"* said alone, or *"cancel prompt"* at the end, drops it. The bubble reminds you of the word.

- **Dictation**: held with Ctrl, the push to talk keys type what you say where the keyboard focus is (a chat, a search field) as you speak, a few words behind, instead of sending it, and she does not show up.
  A word is typed once two hearings agree on it, and nothing typed is erased or sends itself with Enter. It does not work when the keys themselves include Ctrl, nor in a window run as administrator.
- **Permissions**: when she asks your permission, say *"yes"* or *"no"* as a sentence of its own, or click *Yes* or *No* in her bubble. A request of another conversation names it, and waits until you answered the one she asks.
  A request takes a spoken answer for `permission_voice_s` (15 s) once her voice has said it, so that a word meant for the last request never answers the next one. Then it stays open for the phone, a click on her, or Claude Code's own dialog.
  `permission_wait_s` bounds the wait: past it, the request is refused, or handed to Claude Code's dialog in the Remote Control mode, and the phone shows it expired.
- **Questions**: when Claude asks you a question, her bubble lists its options, then *Other* and *Chat about this*, marked ○ for a single choice and ☐ for several.
  Click an option, or say its label or its place in the list, *"other"* and then your answer, or *"no"*: Claude then asks what you would like to clarify. Several questions come one after the other.
  A question that takes several options ticks those you click, until you click *Send*. *Other* takes your answer by voice. A question stays asked as long as your mouse is on her bubble.
- **Her bubble and her**: a click on a link or a path in her bubble opens it. A click on her or on her pill opens the conversation your voice talks to on claude.ai, or lists the conversations with `remote_control = false`, as `click` in the config says (`conversations`, the agents' usage, or closing her).
  A long press on either drags it. Dropped on a second screen, she comes back there, and shows up on the main screen while it is unplugged. The close key, which "Close key" records, makes her step aside from any window.
- **Her menu**, with a left or a right click on her tray icon or a right click on her pill, has *Session*, *Appearance*, *Voice*, *Listening*, *Meetings*, *Controls*, *Agent*, *Tools* and *System*. Each setting is saved in the config at once; the regexes, `prompt`, `apps` and `trusted_folders` stay in the file.
- **Her voice**: Claude Haiku translates each line into Japanese, which takes a little of your plan's usage, and AivisSpeech says it on the CPU, about 4 s after the bubble shows.
  `voice_engine` picks another engine: `voicevox` (the [VOICEVOX](https://voicevox.hiroshiba.jp/) app, which you start), `windows` (the voice of Windows' speech settings), or one a package adds through `clairechan.voices`.
  `voice_language = "same"` has her say her lines as they are written, without Haiku.

A game that runs as administrator hides the keyboard from her. `scripts/key_relay/install.ps1`, run once from an elevated PowerShell, builds a small relay into Program Files that reads only the keys of her two shortcuts, at most four each, and runs elevated at each logon.
Run it again after recording other keys. An anti-cheat may still flag an elevated process that runs all the time: remove it with `Unregister-ScheduledTask 'ClaireChan key relay (admin)' -TaskPath '\ClaireChan\' -Confirm:$false; Stop-Process -Name key-relay; Remove-Item -Recurse "$env:ProgramFiles\ClaireChan"`.

