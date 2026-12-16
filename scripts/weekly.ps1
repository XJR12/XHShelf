# Optional local schedule. Run manually after verifying a logged-in sync.
param([datetime] $At = '20:00', [ValidateRange(1, 100)] [int] $Limit = 30)
$ErrorActionPreference = 'Stop'
$python = Join-Path $env:APPDATA 'uv\tools\agent-reach\Scripts\python.exe'
$root = Split-Path -Parent $PSScriptRoot
$script = Join-Path $root 'src\xhs.py'
if (-not (Test-Path -LiteralPath $python)) { throw 'Agent Reach Python not found.' }
$action = New-ScheduledTaskAction -Execute $python -WorkingDirectory $root -Argument (
    '-X utf8 "{0}" sync --limit {1} --export' -f $script, $Limit
)
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'XhsLocalArchive' -Action $action -Trigger $trigger -Settings $settings
