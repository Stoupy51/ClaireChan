# Builds the key relay into Program Files, where only an administrator can change it, and runs it elevated at each logon.
# Run it once from an elevated PowerShell, and again after a change to KeyRelay.cs or to her shortcuts' keys: the relay reads
# only the keys of push_to_talk and close_key in her config, or those given with -Keys.
# It runs for the user given with -User (DOMAIN\name), by default the one whose desktop this session shows, the owner of its
# explorer.exe, rather than the administrator account the PowerShell may have been elevated with, and reads that user's config.
#Requires -RunAsAdministrator
param([int[]]$Keys, [string]$User)
$ErrorActionPreference = 'Stop'

$folder = Join-Path $env:ProgramFiles 'ClaireChan'
$exe = Join-Path $folder 'key-relay.exe'
$task = 'ClaireChan key relay (admin)'
$taskPath = '\ClaireChan\'

if (-not $User) {
	$session = (Get-Process -Id $PID).SessionId
	$explorer = Get-CimInstance Win32_Process -Filter "Name = 'explorer.exe' AND SessionId = $session" | Select-Object -First 1
	if ($explorer) {
		$owner = Invoke-CimMethod -InputObject $explorer -MethodName GetOwner
		if ($owner.ReturnValue -eq 0) { $User = "$($owner.Domain)\$($owner.User)" }
	}
	if (-not $User) { $User = "$env:USERDOMAIN\$env:USERNAME" }
}
$sid = (New-Object System.Security.Principal.NTAccount($User)).Translate([System.Security.Principal.SecurityIdentifier]).Value

New-Item -ItemType Directory -Force $folder | Out-Null
Stop-ScheduledTask -TaskName $task -TaskPath $taskPath -ErrorAction SilentlyContinue
Get-Process key-relay -ErrorAction SilentlyContinue | Stop-Process -Force
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /optimize /target:winexe "/out:$exe" (Join-Path $PSScriptRoot 'KeyRelay.cs')
if ($LASTEXITCODE -ne 0) { throw 'csc failed' }

if (-not $Keys) {
	# Her APPDATA, from her loaded registry hive while she is logged on, else from her profile's folder
	$folders = Get-ItemProperty "Registry::HKEY_USERS\$sid\Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders" -ErrorAction SilentlyContinue
	$appData = if ($folders -and $folders.AppData) { $folders.AppData } else {
		Join-Path (Get-CimInstance Win32_UserProfile -Filter "SID = '$sid'").LocalPath 'AppData\Roaming'
	}
	$environment = Get-ItemProperty "Registry::HKEY_USERS\$sid\Environment" -ErrorAction SilentlyContinue
	$path = if ($environment -and $environment.CLAIRECHAN_CONFIG) { $environment.CLAIRECHAN_CONFIG } else { Join-Path $appData 'ClaireChan\config.toml' }
	$config = Get-Content $path -Raw
	$Keys = [regex]::Matches($config, '(?m)^(?:push_to_talk|close_key)\s*=\s*\[([^\]]*)\]') |
		ForEach-Object { $_.Groups[1].Value -split ',' | Where-Object { $_.Trim() } | Select-Object -First 4 } |
		ForEach-Object { [int]$_.Trim() }
}
Set-Content (Join-Path $folder 'keys.txt') ($Keys | Sort-Object -Unique)

Register-ScheduledTask -TaskName $task -TaskPath $taskPath -Force `
	-Action (New-ScheduledTaskAction -Execute $exe) `
	-Trigger (New-ScheduledTaskTrigger -AtLogOn -User $User) `
	-Principal (New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Highest) `
	-Settings (New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit 0 -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 4) | Out-Null
Start-ScheduledTask -TaskName $task -TaskPath $taskPath
Write-Host "$exe runs, and will at each logon of $User, reading the keys $($Keys -join ', ')."
