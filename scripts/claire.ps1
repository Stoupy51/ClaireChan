# Claire in a PowerShell terminal: Claude Code in the current folder, asking its permissions as usual unless given
# claire --dangerously-skip-permissions, its prompts, tools and replies shown live on Claire's hub,
# which can stop its turn and go on with the conversation from the phone.
# Loaded by the PowerShell profile, which clairechan-setup --mode hub points at it: . '<ClaireChan>\scripts\claire.ps1'
# Its token, from: clairechan-hub pair pc-terminal --role terminal, is in %APPDATA%\ClaireChan\terminal.token
function claire {
	$folder = Join-Path $env:APPDATA 'ClaireChan'
	$tokenFile = Join-Path $folder 'terminal.token'
	if (-not (Test-Path $tokenFile)) {
		Write-Error "No token in ${tokenFile}: pair one on the server with clairechan-hub pair pc-terminal --role terminal"
		return
	}
	$url = Select-String -Path (Join-Path $folder 'hub.toml') -Pattern '^url\s*=\s*"(.+)"' -ErrorAction SilentlyContinue | ForEach-Object { $_.Matches[0].Groups[1].Value }
	if (-not $url) {
		Write-Error "No hub URL in $folder\hub.toml: run clairechan-setup --mode hub"
		return
	}
	# Claude Code refuses http hooks to private addresses: curl posts each event, its header read from a file of this user only
	$header = Join-Path $folder 'terminal.header'
	[IO.File]::WriteAllText($header, "Authorization: Bearer $((Get-Content $tokenFile -Raw).Trim())")
	$path = $header -replace '\\', '/'
	# Run by Git Bash, quoted for it as a user's folder may hold a space. Only the hub's status reaches Claude Code,
	# as a fixed order to stop the turn: whatever the hub answers is never read as the hook's output
	$curl = 'curl -s -m 3 -o /dev/null -w ''%{http_code}'' -H "@' + $path + '" -H Content-Type:application/json --data-binary @- "' + $url + '/api/hook"'
	$post = '[ "$(' + $curl + ')" = 200 ] && echo ''{"continue":false,"stopReason":"Stopped from the phone."}''; exit 0'
	$hook = @{ type = 'command'; command = $post; timeout = 5 }
	$hooks = @{}
	foreach ($name in 'UserPromptSubmit', 'PreToolUse', 'PostToolUse', 'PostToolUseFailure', 'Stop') { $hooks[$name] = @(@{ hooks = @($hook) }) }
	# RTK (rtk-oss), when installed: shell commands go through it, which compacts their output before the model reads it
	$rtk = [bool](Get-Command rtk -ErrorAction SilentlyContinue)
	if ($rtk) {
		$hooks['PreToolUse'] += @{ matcher = 'Bash'; hooks = @(@{ type = 'command'; command = 'rtk hook claude'; timeout = 5 }) }
	}
	$settings = Join-Path $folder 'terminal_settings.json'
	[IO.File]::WriteAllText($settings, (@{ hooks = $hooks } | ConvertTo-Json -Depth 8 -Compress))
	# Claire's personal instructions, from the ~/.claude the PC and the server share
	$instructions = Join-Path $HOME '.claude/claire/CLAUDE.md'
	# Given as a file: Windows PowerShell 5.1 strips the quotes of a long argument passed to a program
	$prompt = if (Test-Path $instructions) { @('--append-system-prompt-file', $instructions) } else { @() }
	# Set for this session of Claude Code only, never left in the user's shell
	$previous = $env:RTK_SUPPRESS_HOOK_WARNING
	if ($rtk) { $env:RTK_SUPPRESS_HOOK_WARNING = '1' }
	try {
		claude --settings $settings @prompt @args
	} finally {
		$env:RTK_SUPPRESS_HOOK_WARNING = $previous
	}
}
