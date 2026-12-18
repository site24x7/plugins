# Site24x7 Windows plugin wrapper (PowerShell).
# Used for plugins whose output can exceed ~4 KB: with redirect_output="1" in the .cfg,
# the agent reads the output from a file instead of a 4 KB pipe.
# The agent passes cfg values as -key value. Each pair is sent to metric.exe as ONE
# --key=value argument, so empty values and values containing '=' are kept.
$exeArgs = @()
for ($i = 0; $i -lt $args.Count; $i++) {
    $s = [string]$args[$i]
    if ($s -match '^-[A-Za-z_]\w*:?$') {
        $key = $s.TrimStart('-').TrimEnd(':')
        if ($i + 1 -lt $args.Count) { $i++; $exeArgs += "--${key}=$([string]$args[$i])" }
        else { $exeArgs += "--${key}=" }
    }
    else { $exeArgs += $s }
}
& "$PSScriptRoot\metric.exe" @exeArgs
