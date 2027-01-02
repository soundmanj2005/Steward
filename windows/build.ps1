# Builds the Steward Windows installer (dist\Steward-Setup-<version>.exe).
# Runs on GitHub Actions (.github/workflows/windows.yml); it also works on any Windows PC with
# Python 3.12+ and Inno Setup 6 installed:   powershell -File windows\build.ps1 -Version 1.2.3
#
# The installer carries its own copy of Python (the official "embeddable" build from python.org,
# the same version as the Python running this script), so people don't install Python themselves.
param(
    [string]$Version = "0.0.0",
    [string]$Iscc = ""
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
$Build = Join-Path $Root "build\windows"
$Dist = Join-Path $Root "dist"
$Cache = Join-Path $Root "build\cache"

# WinSW runs Steward as a Windows service. Pinned, and checked against this hash before use.
$WinSWUrl = "https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe"
$WinSWSha256 = "05B82D46AD331CC16BDC00DE5C6332C1EF818DF8CEEFCD49C726553209B3A0DA"

if (Test-Path $Build) { Remove-Item -Recurse -Force $Build }
New-Item -ItemType Directory -Force $Build, $Dist, $Cache | Out-Null

function Get-File($Url, $Path) {
    if (-not (Test-Path $Path)) {
        Write-Host "Downloading $Url"
        Invoke-WebRequest -Uri $Url -OutFile $Path -UseBasicParsing
    }
}

# 1. Python: the embeddable build matching this Python's exact version and 64-bit
$PyVersion = (& python -c "import platform,struct;assert struct.calcsize('P')==8,'need 64-bit Python';print(platform.python_version())").Trim()
if ($LASTEXITCODE -ne 0) { throw "python not found or not 64-bit" }
$PyShort = (& python -c "import sys;print(f'{sys.version_info[0]}{sys.version_info[1]}')").Trim()
Write-Host "Bundling Python $PyVersion"
$EmbedZip = Join-Path $Cache "python-$PyVersion-embed-amd64.zip"
Get-File "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-embed-amd64.zip" $EmbedZip
Expand-Archive -Path $EmbedZip -DestinationPath (Join-Path $Build "python")
# The ._pth file decides Python's search path: its own files, Steward's packages (..\lib) and
# Steward itself (..). Nothing from the computer's environment is picked up.
Set-Content -Encoding ascii -Path (Join-Path $Build "python\python$PyShort._pth") -Value @(
    "python$PyShort.zip", ".", "..\lib", ".."
)

# 2. Steward's packages, as Windows wheels for exactly this Python
& python -m pip install --disable-pip-version-check --no-warn-script-location --only-binary=:all: `
    --target (Join-Path $Build "lib") -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $Build "lib\bin")

# 3. Steward itself
Copy-Item -Recurse (Join-Path $Root "app") (Join-Path $Build "app")
Copy-Item -Recurse (Join-Path $Root "static") (Join-Path $Build "static")
Get-ChildItem -Recurse -Directory -Filter __pycache__ $Build | Remove-Item -Recurse -Force
foreach ($f in "LICENSE", "DISCLAIMER.md", "README.md") { Copy-Item (Join-Path $Root $f) $Build }
Copy-Item (Join-Path $Root ".env.example") (Join-Path $Build "steward.env.example")
Copy-Item (Join-Path $PSScriptRoot "steward_service.py") $Build
Copy-Item (Join-Path $PSScriptRoot "steward-service.xml") $Build
Set-Content -Encoding ascii -Path (Join-Path $Build "VERSION") -Value $Version

# 4. Icon, from the app icon
& python -m pip install --disable-pip-version-check -q pillow
& python -c "import sys;from PIL import Image;Image.open(sys.argv[1]).convert('RGBA').save(sys.argv[2],sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])" `
    (Join-Path $Root "static\icons\icon-512.png") (Join-Path $Build "steward.ico")
if ($LASTEXITCODE -ne 0) { throw "icon conversion failed" }

# 5. Service wrapper
$WinSW = Join-Path $Cache "WinSW-x64-2.12.0.exe"
Get-File $WinSWUrl $WinSW
$Hash = (Get-FileHash -Algorithm SHA256 $WinSW).Hash
if ($Hash -ne $WinSWSha256) { Remove-Item $WinSW; throw "WinSW download doesn't match its pinned hash ($Hash)" }
Copy-Item $WinSW (Join-Path $Build "steward-service.exe")

# 6. Quick check that the bundled Python can load Steward
$env:STEWARD_DATA_DIR = Join-Path $Cache "check-data"
& (Join-Path $Build "python\python.exe") -c "import app.main, uvicorn; print('Steward imports OK')"
if ($LASTEXITCODE -ne 0) { throw "the bundled Python couldn't import Steward" }
Remove-Item Env:\STEWARD_DATA_DIR
Remove-Item -Recurse -Force (Join-Path $Cache "check-data")
Get-ChildItem -Recurse -Directory -Filter __pycache__ $Build | Remove-Item -Recurse -Force

# 7. Installer
if (-not $Iscc) {
    $Iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
              "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $Iscc) { throw "Inno Setup 6 (ISCC.exe) not found. Install it with: choco install innosetup" }
& $Iscc "/DAppVersion=$Version" "/DSourceDir=$Build" "/DOutputDir=$Dist" (Join-Path $PSScriptRoot "steward.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Write-Host "Built $(Join-Path $Dist "Steward-Setup-$Version.exe")"
