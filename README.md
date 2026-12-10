
<div align="center">

# 🎙️ ClaireChan

**Never out of reach of your Claude.**

A voice and a face for Claude Code on Windows, on your own Claude subscription.

</div>

https://github.com/user-attachments/assets/aa96f23f-de15-49b6-aca3-930d36a95323

- 🗣️ **Say it from anywhere.** *"Hey Claire, fix the export bug."* Whisper hears you on your own GPU, a hidden Claude Code session does the work, and she asks before anything risky: answer *"yes"* from across the room.
- 📱 **Run five jobs. Follow them anywhere.** Conversations and sister sessions run side by side, and a hub on your own network puts them on your phone, permissions included.
- 🧠 **Correct her once.** Her sessions share one memory, and her dream turns your corrections into rules you keep or drop.

> [!NOTE]
> Work in progress: what is planned is in the [issues](https://github.com/Stoupy51/ClaireChan/issues).

## 📚 Documentation

- [Talking to her](docs/talking.md): the wake phrase, push to talk, dictation, permissions and questions by voice, her bubble, her menu and her voice.
- [Actions](docs/actions.md): screenshots, meetings, timers, other apps' windows, Minecraft test clients and programs on a hidden desktop, by voice or as tools.
- [Conversations and accounts](docs/accounts.md): conversations side by side, and several Claude accounts, Codex or an OpenAI-compatible API.
- [The hub and the phone](docs/hub.md): the web app, a hub on a server, runners on WSL or Linux, and `claire` in a terminal.
- [Configuration](docs/configuration.md): the setup, GPU or CPU, Remote Control, updates, her own code, characters and skins.
- [Development](docs/development.md): where to start on her code, and how this video is made.

## 🔧 Installation

Windows 10 or 11 with a microphone, [uv](https://docs.astral.sh/uv/getting-started/installation/), and [Claude Code](https://code.claude.com/docs/en/setup) signed in to a Claude Pro or Max plan. An NVIDIA GPU with the [CUDA 12 runtime](https://developer.nvidia.com/cuda-downloads) makes her faster.

```powershell
git clone https://github.com/Stoupy51/ClaireChan
cd ClaireChan
uv run clairechan-setup
uv run clairechan
```

The setup downloads Whisper and her voice, then opens Claude Code once in her folder: pick *Yes, I trust this folder*, then type `/exit`.
For your phone, run `uv run clairechan-setup --mode both`, then scan the QR code of `uv run clairechan-hub pair phone --qr`. For a hub on a server, see [the hub](docs/hub.md#the-hub-alone-on-a-server).

## License

The code is under the [MIT license](LICENSE). The character's images in `src/clairechan/content/skins/claire/` are not covered by it: all rights to them are reserved by Stoupy51, as their `skin.toml` says.

Its dependencies, installed unmodified, keep their own licences, mostly MIT, BSD or Apache-2.0. The others are weak copyleft, which applies to their own code only:
PySide6 (LGPL-3.0), and in the PC app pyte (LGPL-3.0) and py7zr (LGPL-2.1 or later); in the hub, pywebpush and its py-vapid (MPL-2.0, copyleft per file).
AivisSpeech Engine (LGPL-3.0) runs as a program of its own, beside the app or the hub, and so does NeMo-Speech.cpp, which the meeting diarization downloads, its KenLM under the LGPL-2.1 or later.
AivisSpeech Engine is under the LGPL v3; the voice Mai is under the [ACML 1.0](https://github.com/Aivis-Project/ACML/blob/master/ACML-1.0.md), which allows commercial use and leaves credit optional, but forbids passing it off as its speaker or using it to deceive, defame or campaign.

