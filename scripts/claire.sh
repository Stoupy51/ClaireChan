#!/usr/bin/env bash
# Claire in a WSL terminal: Claude Code in the current folder, asking its permissions as usual unless given
# claire --dangerously-skip-permissions, its prompts, tools and replies shown live on Claire's hub,
# which can stop its turn and go on with the conversation from the phone.
# Installed as ~/.local/bin/claire. Its token, from: clairechan-hub pair wsl-terminal --role terminal, is in ~/.config/clairechan/terminal.token, and the hub's URL in ~/.config/clairechan/hub.toml
set -euo pipefail
folder="${XDG_CONFIG_HOME:-$HOME/.config}/clairechan"
if [ ! -s "$folder/terminal.token" ]; then
	echo "No token in $folder/terminal.token: pair one on the server with clairechan-hub pair wsl-terminal --role terminal" >&2
	exit 1
fi
url=$(sed -n 's/^url *= *"\(.*\)"/\1/p' "$folder/hub.toml" 2>/dev/null || true)
if [ -z "$url" ]; then
	echo "No hub URL in $folder/hub.toml: write it as url = \"https://...\"" >&2
	exit 1
fi
# Claude Code refuses http hooks to private addresses: curl posts each event, its header read from a file of this user only
umask 077
printf 'Authorization: Bearer %s' "$(tr -d '[:space:]' < "$folder/terminal.token")" > "$folder/terminal.header"
# The hook's command quotes the header's path and the URL for its shell, and the JSON escapes the command.
# Only the hub's status reaches Claude Code, as a fixed order to stop the turn: what the hub answers is never the hook's output
json() { printf '"%s"' "$(printf '%s' "$1" | sed 's/[\\"]/\\&/g')"; }
curl="curl -s -m 3 -o /dev/null -w '%{http_code}' -H $(printf %q "@$folder/terminal.header") -H Content-Type:application/json --data-binary @- $(printf %q "$url/api/hook")"
post="[ \"\$($curl)\" = 200 ] && echo '{\"continue\":false,\"stopReason\":\"Stopped from the phone.\"}'; exit 0"
hook="{\"type\":\"command\",\"command\":$(json "$post"),\"timeout\":5}"
events=""
for name in UserPromptSubmit PreToolUse PostToolUse PostToolUseFailure Stop; do events="$events${events:+,}\"$name\":[{\"hooks\":[$hook]}]"; done
settings="{\"hooks\":{$events}}"
# Claire's personal instructions, from the ~/.claude the PC and the server share, here or on the Windows side
prompt=()
for instructions in "$HOME/.claude/claire/CLAUDE.md" /mnt/c/Users/*/.claude/claire/CLAUDE.md; do
	if [ -s "$instructions" ]; then prompt=(--append-system-prompt-file "$instructions"); break; fi
done
exec claude --settings "$settings" "${prompt[@]}" "$@"
