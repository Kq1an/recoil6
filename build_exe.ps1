# Builds ONE file:  dist\R6 Counter.exe   (everything inside: data, icons, Python, Qt)
# Run from C:\R6RecoilBot:   powershell -ExecutionPolicy Bypass -File build_exe.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = "1"
python build_data.py
python build_app_data.py
$excl = @("tkinter","PyQt5","PySide6.QtWebEngineCore","PySide6.QtWebEngineWidgets","PySide6.QtQml","PySide6.QtQuick",
          "PySide6.Qt3DCore","PySide6.QtMultimedia","PySide6.QtCharts","PySide6.QtDataVisualization","PySide6.QtPdf",
          "PySide6.QtSql","PySide6.QtNetwork","PySide6.QtSvg","PySide6.QtOpenGL","matplotlib","pandas","openpyxl")
$a = @("--noconfirm","--clean","--onefile","--windowed","--name","R6 Counter","--icon","counter\assets\app.ico",
       "--add-data","data\app_data.json;data","--add-data","counter\assets;counter\assets",
       "--add-data","counter\ammo_data;counter\ammo_data")
foreach ($m in $excl) { $a += @("--exclude-module",$m) }
python -m PyInstaller @a run_counter.py
Write-Host "Built:" (Resolve-Path "dist\R6 Counter.exe")

# Also refresh pico-firmware.zip so installer picks up the latest
Compress-Archive -Path pico\boot.py,pico\code.py,pico\README.md -DestinationPath dist\pico-firmware.zip -Force

# Build the Inno Setup installer if ISCC is available
$iscc = Get-ChildItem "C:\Program Files*\Inno Setup *\ISCC.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($iscc) {
    & $iscc.FullName installer.iss
    Write-Host "Installer:" (Resolve-Path "dist\installer\R6CounterSetup.exe")
} else {
    Write-Host "Inno Setup not found - skipping installer build (install from https://jrsoftware.org/isdl.php)"
}
