# Builds Eshu and packs it for a GitHub release. Raise VERSION in app\about.py first.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$about = Get-Content app\about.py -Raw
$version = [regex]::Match($about, '(?m)^VERSION = "([^"]+)"').Groups[1].Value
$repo = [regex]::Match($about, '(?m)^REPO = "([^"]*)"').Groups[1].Value
if (-not $repo) { throw 'Set REPO in app\about.py first, or this build will never look for updates.' }
.\installer.ps1
if (Test-Path Eshu-Windows.zip) { Remove-Item Eshu-Windows.zip }
tar -a -c -f Eshu-Windows.zip -C dist\Eshu Eshu.exe _internal
if ($LASTEXITCODE) { throw "Packing failed" }
Write-Host ""
Write-Host "Ready: Eshu-Setup.exe and Eshu-Windows.zip (version $version)"
Write-Host "1. Open https://github.com/$repo/releases/new"
Write-Host "2. Set the tag to v$version and describe what changed."
Write-Host "3. Attach both files, keeping their names, and publish."
Write-Host "   New users download Eshu-Setup.exe. The zip is what Update now downloads."
