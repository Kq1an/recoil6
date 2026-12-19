# Prints R6 Counter's REAL settings + log (run from a normal terminal, outside any sandbox).
$d = Join-Path $env:APPDATA 'R6Counter'
"--- folder: $d"
Get-ChildItem $d | Select-Object Name, Length, LastWriteTime | Format-Table -AutoSize | Out-String
"--- log (last 20)"
Get-Content (Join-Path $d 'counter.log') -Tail 20 -ErrorAction SilentlyContinue
"--- settings"
Get-Content (Join-Path $d 'settings.json') -Raw -ErrorAction SilentlyContinue
