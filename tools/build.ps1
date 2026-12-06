<#
.SYNOPSIS
  Builds the Padthru release files into .\dist:
    Izaton.wgt    unsigned Samsung TV app (Apps2Samsung or Tizen Studio signs it for your TV)
    Izaton.exe          Windows tray app (one file)
    padthru-linux.pyz   Linux app (one file, Python 3.8+)
    install-linux.sh    Linux installer
    SHA256SUMS.txt

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\build.ps1
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root 'dist'
New-Item -ItemType Directory -Force $dist | Out-Null

Write-Host '==> TV app (Izaton.wgt)'
$wgt = Join-Path $dist 'Izaton.wgt'
if (Test-Path $wgt) { Remove-Item $wgt }
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($wgt, 'Create')
foreach ($f in 'config.xml', 'index.html', 'boot.js', 'errlog.js', 'securelink.js', 'main.js', 'probe.js', 'ui.js', 'kbm.js', 'kbtest.js', 'mic.js', 'style.css', 'icon.png') {
  [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, (Join-Path $root "tv\$f"), $f) | Out-Null
}
$zip.Dispose()

Write-Host '==> PC app (Izaton.exe)'
# The build number the exe compares with the newest release (pc/updater.py); 0 = a local build.
$build = if ($env:IZATON_BUILD) { [int]$env:IZATON_BUILD } else { 0 }
[IO.File]::WriteAllText((Join-Path $root 'pc\build_info.py'), "BUILD = $build`n")
python -m pip install --quiet -r (Join-Path $root 'pc\requirements.txt')
# Antivirus false positives: PyInstaller's ready-made bootloader is shared by countless
# programs, malware included, so scanners (Kaspersky) score it as suspicious. Building the
# bootloader from source on this machine gives Izaton.exe a stub nobody else has. Needs a C
# compiler (the GitHub Windows runner has Visual Studio); IZATON_STOCK_BOOTLOADER=1 skips it.
if ($env:IZATON_STOCK_BOOTLOADER -eq '1') {
  python -m pip install --quiet pyinstaller
} else {
  $env:PYINSTALLER_COMPILE_BOOTLOADER = '1'
  python -m pip install --quiet --force-reinstall --no-cache-dir --no-binary pyinstaller pyinstaller
  Remove-Item Env:PYINSTALLER_COMPILE_BOOTLOADER
}
if ($LASTEXITCODE -ne 0) { throw 'Installing PyInstaller failed' }
$pc = Join-Path $root 'pc'
$work = Join-Path $root 'build'
New-Item -ItemType Directory -Force $work | Out-Null
# Version information (Explorer > Properties > Details). An exe with no publisher, product or
# version looks like a dropper to heuristic scanners; a normal app has these.
$appVersion = (Select-String -Path (Join-Path $pc 'padthru.py') -Pattern '^VERSION = "(\d+)\.(\d+)\.(\d+)"').Matches[0].Groups
$v = @([int]$appVersion[1].Value, [int]$appVersion[2].Value, [int]$appVersion[3].Value, $build)
$vs = $v -join '.'
$year = (Get-Date).Year
$versionFile = Join-Path $work 'version_info.txt'
[IO.File]::WriteAllText($versionFile, @"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($($v -join ', ')), prodvers=($($v -join ', ')), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Izaton'),
      StringStruct('FileDescription', 'Izaton - game controller, keyboard and mouse from a Samsung TV'),
      StringStruct('FileVersion', '$vs'),
      StringStruct('InternalName', 'Izaton'),
      StringStruct('LegalCopyright', 'Copyright (c) $year Izaton contributors. MIT License.'),
      StringStruct('OriginalFilename', 'Izaton.exe'),
      StringStruct('ProductName', 'Izaton'),
      StringStruct('ProductVersion', '$vs')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@)
# --runtime-tmpdir: a one-file exe unpacks its Python DLLs before it runs. By default that is a
# random %TEMP%\_MEIxxxx folder, the same place droppers unpack to, and Kaspersky's behaviour
# check rolled those files back. Izaton unpacks next to its own data instead
# (%LOCALAPPDATA%\Izaton\runtime), one folder the user can trust in their antivirus.
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Izaton --noupx `
  --runtime-tmpdir '%LOCALAPPDATA%\Izaton\runtime' `
  --version-file $versionFile `
  --icon (Join-Path $pc 'assets\padthru.ico') `
  --paths (Join-Path $pc 'vendor') `
  --hidden-import pystray._win32 --hidden-import autostart_win --hidden-import mic --hidden-import sounddevice --exclude-module numpy --exclude-module vpad_linux --exclude-module kbm_linux `
  --add-data "$(Join-Path $pc 'assets\padthru.png');assets" `
  --add-data "$(Join-Path $root 'tv');tv" `
  --add-data "$(Join-Path $pc 'vendor\vgamepad\win\vigem\client\x64\ViGEmClient.dll');vgamepad\win\vigem\client\x64" `
  --distpath $dist --workpath $work --specpath $work `
  (Join-Path $pc 'padthru.py')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }

Write-Host '==> Linux app (padthru-linux.pyz, install-linux.sh)'
python (Join-Path $root 'tools\build_pyz.py') --out (Join-Path $dist 'padthru-linux.pyz')
if ($LASTEXITCODE -ne 0) { throw 'build_pyz.py failed' }
Copy-Item (Join-Path $root 'linux\install.sh') (Join-Path $dist 'install-linux.sh') -Force

Write-Host '==> Checksums'
# Unix line endings, so `sha256sum -c` and the Linux installer can read it
$sums = Get-ChildItem $dist -File -Include *.wgt, *.exe, *.pyz, *.sh -Recurse | ForEach-Object {
  '{0}  {1}' -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower(), $_.Name
}
[IO.File]::WriteAllText((Join-Path $dist 'SHA256SUMS.txt'), (($sums -join "`n") + "`n"))
Get-Content (Join-Path $dist 'SHA256SUMS.txt')
Write-Host "Done: $dist"
