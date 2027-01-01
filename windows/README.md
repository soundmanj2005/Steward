# Windows installer

Builds `Steward-Setup-<version>.exe`: Steward as a Windows service, with its own Python, so the
person installing it needs nothing else. The Docker image is separate and unchanged; both are
built from the same code.

| File | What it does |
|---|---|
| `build.ps1` | Puts the build together in `build\windows` and runs Inno Setup. Writes `dist\Steward-Setup-<version>.exe`. |
| `steward.iss` | The Inno Setup installer: files, Start menu shortcut, network option and password page, data folder permissions, firewall rule, service install and uninstall. |
| `steward-service.xml` | Service settings for [WinSW](https://github.com/winsw/winsw) (`steward-service.exe`): starts at boot, restarts if it crashes, logs to `C:\ProgramData\Steward\logs`. |
| `steward_service.py` | What the service runs. Reads `C:\ProgramData\Steward\installer.env` and `steward.env`, points Steward at `C:\ProgramData\Steward\data`, then starts it on port 8090. |

## Where things go

- `C:\Program Files\Steward`: the program. An update replaces it completely.
- `C:\ProgramData\Steward`: `data\` (database, `secret.key`, backups, uploads), `steward.env`
  (your settings, created once and never overwritten), `installer.env` (written by the installer:
  address, port and network password) and `logs\`. The installer limits this folder to SYSTEM
  and Administrators, because Steward's "owner only" file permissions (`chmod 600`) do nothing
  on Windows. Uninstalling leaves it in place.

## Building

GitHub Actions does it (`.github/workflows/windows.yml`) on every pull request and push to main:
it builds the installer, installs it on the Windows runner, checks Steward answers, updates it
with network access on, and uninstalls it. The installer is kept as a download on the run's page.
Pushing a version tag such as `v1.2.0` also attaches it to that GitHub release.

On your own Windows PC: install 64-bit Python 3.12+ and Inno Setup 6, then
`powershell -File windows\build.ps1 -Version 1.2.3`.

Silent install, for scripts: `Steward-Setup-1.2.3.exe /VERYSILENT` (this PC only) or
`Steward-Setup-1.2.3.exe /VERYSILENT /TASKS=lan /StewardPassword=<12+ characters>`.

## Code signing

Not signed yet, so SmartScreen shows "Windows protected your PC" and people press
**More info > Run anyway**. To sign it later, the simplest fit is Microsoft's Azure Artifact
Signing (about $9.99 a month, open to US individuals and companies). It signs from GitHub
Actions: add a signing step for `steward-service.exe` before Inno Setup runs and for the finished
installer after, using `azure/artifact-signing-action`. New releases can still warn for a while
until they build up a reputation.

## Not in the installer yet

- Reading receipt photos and PDFs (Tesseract and Poppler aren't bundled).
- A "new version available" notice; for now, download and run the newer installer.
