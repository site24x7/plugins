# Site24x7 Windows plugin wrapper (PowerShell).
# Used for plugins whose output can exceed ~4 KB: with redirect_output="1" in the .cfg,
# the agent reads the output from a file instead of a 4 KB pipe.
# The agent passes cfg values as -key value; metric.exe expects --key value.
$exeArgs = @()
foreach ($a in $args) {
    $s = [string]$a
    if ($s -match '^-[A-Za-z_]\w*:?$') { $exeArgs += '--' + $s.TrimStart('-').TrimEnd(':') }
    else { $exeArgs += $s }
}
& "$PSScriptRoot\metric.exe" @exeArgs
