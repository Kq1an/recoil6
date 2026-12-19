# Copies R6 Counter's REAL log + settings into C:\R6RecoilBot\output (run from a normal terminal).
$d = Join-Path $env:APPDATA 'R6Counter'
Copy-Item (Join-Path $d 'counter.log') 'C:\R6RecoilBot\output\real_counter.log' -Force
Copy-Item (Join-Path $d 'settings.json') 'C:\R6RecoilBot\output\real_settings.json' -Force
