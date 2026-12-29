# Builds the app and then Eshu-Setup.exe. Needs Inno Setup: winget install -e --id JRSoftware.InnoSetup
# Use -SkipBuild to repackage an app that build.ps1 has already made.
param([switch]$SkipBuild)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$iscc = @("$env:LOCALAPPDATA\Programs", ${env:ProgramFiles(x86)}, $env:ProgramFiles) |
  ForEach-Object { "$_\Inno Setup 6\ISCC.exe"; "$_\Inno Setup 7\ISCC.exe" } |
  Where-Object { Test-Path $_ } | Select-Object -First 1
# Checked first, so a missing tool doesn't show up only after a long build
if (-not $iscc) { throw "Inno Setup isn't installed. Run:  winget install -e --id JRSoftware.InnoSetup" }
$version = [regex]::Match((Get-Content app\about.py -Raw), '(?m)^VERSION = "([^"]+)"').Groups[1].Value
if (-not $version) { throw "No VERSION in app\about.py" }
if (-not $SkipBuild) { .\build.ps1 }
if (-not (Test-Path dist\Eshu\Eshu.exe)) { throw "Build the app first: run this without -SkipBuild." }
& $iscc "/DAppVersion=$version" installer.iss
if ($LASTEXITCODE) { throw "Making the installer failed" }
Write-Host ""
Write-Host "Ready: Eshu-Setup.exe (version $version)"
