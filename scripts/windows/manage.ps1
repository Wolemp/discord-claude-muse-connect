<#
.SYNOPSIS
  discord-claude-muse-connect bridge on Windows: install / check / start / stop / restart / status / logs / uninstall.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\manage.ps1 install
  powershell -ExecutionPolicy Bypass -File scripts\windows\manage.ps1 check -Ping
  powershell -ExecutionPolicy Bypass -File scripts\windows\manage.ps1 restart
  powershell -ExecutionPolicy Bypass -File scripts\windows\manage.ps1 logs -Follow

.NOTES
  No administrator rights needed. Runs as the current user only (claude uses this user's login).
  Messages are ASCII on purpose: Windows PowerShell 5.1 reads BOM-less scripts in the ANSI code page.
#>
param(
  [Parameter(Mandatory = $true, Position = 0)]
  [ValidateSet('install', 'check', 'login-check', 'start', 'stop', 'restart', 'status', 'logs', 'uninstall')]
  [string]$Action,
  [string]$EnvFile = (Join-Path $env:USERPROFILE '.config\dcm\chat.env'),
  [string]$StateDir = (Join-Path $env:USERPROFILE '.dcm'),
  [int]$Tail = 40,
  [switch]$Follow,
  [switch]$Ping
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Venv = Join-Path $Root '.venv'
$Py = Join-Path $Venv 'Scripts\python.exe'
$Pyw = Join-Path $Venv 'Scripts\pythonw.exe'
$Bridge = Join-Path $Root 'bridge\minibridge.py'
$Task = 'dcm_bridge'
$Log = Join-Path $StateDir 'bridge.log'
$Startup = Join-Path ([Environment]::GetFolderPath('Startup')) 'dcm_bridge.lnk'

function Get-BridgeProcess {
  Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -like '*minibridge.py*' -and $_.CommandLine -notlike '*--check*' }
}

function Stop-Bridge {
  $procs = @(Get-BridgeProcess)
  foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
  Write-Host "stopped: $($procs.Count) bridge process(es)"
}

function Start-Bridge {
  if (-not (Test-Path $Pyw)) { throw "not installed: run 'manage.ps1 install' first" }
  schtasks /Run /TN $Task | Out-Null
  Write-Host "started (task $Task). Log: $Log"
}

function Get-BasePython {
  if (Get-Command py -ErrorAction SilentlyContinue) { return @('py', '-3') }
  if (Get-Command python -ErrorAction SilentlyContinue) { return @('python') }
  throw 'Python 3.10 or later not found. Install it from https://www.python.org/downloads/ and run again.'
}

switch ($Action) {
  'install' {
    if (-not (Test-Path $Py)) {
      $base = Get-BasePython
      $rest = @()
      if ($base.Count -gt 1) { $rest = $base[1..($base.Count - 1)] }
      & $base[0] @rest -m venv $Venv
      if (-not $?) { throw 'venv creation failed' }
    }
    & $Py -m pip install --upgrade --quiet pip
    & $Py -m pip install --upgrade --quiet -r (Join-Path $Root 'bridge\requirements.txt')
    if (-not $?) { throw 'pip install failed' }

    $confDir = Split-Path $EnvFile -Parent
    New-Item -ItemType Directory -Force $confDir | Out-Null
    if (-not (Test-Path $EnvFile)) {
      Copy-Item (Join-Path $Root 'config\chat.env.example') $EnvFile
      Write-Host "created $EnvFile (fill it in)"
    }
    # only this user can read the file (it holds the bot token)
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    icacls $EnvFile /inheritance:r /grant:r "${me}:(R,W)" | Out-Null

    # watchdog: every 5 minutes; a running bridge holds a lock, so extra starts exit at once
    $tr = "`"$Pyw`" `"$Bridge`" --env `"$EnvFile`""
    schtasks /Create /TN $Task /SC MINUTE /MO 5 /TR $tr /F | Out-Null
    # start at logon too (a logon-trigger task needs admin; a Startup shortcut does not)
    $ws = New-Object -ComObject WScript.Shell
    $lnk = $ws.CreateShortcut($Startup)
    $lnk.TargetPath = $Pyw
    $lnk.Arguments = "`"$Bridge`" --env `"$EnvFile`""
    $lnk.WorkingDirectory = $Root
    $lnk.Save()
    Write-Host ''
    Write-Host 'installed. Next:'
    Write-Host "  1) edit $EnvFile  (token, channel id, human ids)"
    Write-Host '  2) manage.ps1 check -Ping      (config + one real claude call)'
    Write-Host '  3) manage.ps1 login-check      (Discord login + channel permissions)'
    Write-Host '  4) manage.ps1 start'
  }
  'check' {
    $a = @($Bridge, '--env', $EnvFile, '--check')
    if ($Ping) { $a += '--ping' }
    & $Py @a
  }
  'login-check' { & $Py $Bridge --env $EnvFile --login-check }
  'start' { Start-Bridge }
  'stop' { Stop-Bridge }
  'restart' { Stop-Bridge; Start-Sleep -Seconds 2; Start-Bridge }
  'status' {
    schtasks /Query /TN $Task
    $procs = @(Get-BridgeProcess)
    Write-Host "bridge processes: $($procs.Count)"
    if (Test-Path $Log) { Get-Content $Log -Tail 5 }
  }
  'logs' {
    if (-not (Test-Path $Log)) { Write-Host "no log yet: $Log"; break }
    if ($Follow) { Get-Content $Log -Tail $Tail -Wait } else { Get-Content $Log -Tail $Tail }
  }
  'uninstall' {
    Stop-Bridge
    schtasks /Delete /TN $Task /F 2>$null | Out-Null
    if (Test-Path $Startup) { Remove-Item $Startup -Force }
    Write-Host "removed the task and the Startup shortcut. Kept: $EnvFile, $StateDir, $Venv (delete by hand if you want)"
  }
}
