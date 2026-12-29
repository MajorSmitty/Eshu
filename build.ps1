# Builds dist\Eshu\Eshu.exe. Needs Python 3.12 and Node 22.
$ErrorActionPreference = "Stop"
function Check { if ($LASTEXITCODE) { throw "Build step failed" } }
Set-Location $PSScriptRoot
Push-Location web; npm ci; Check; npm run build; Check; Pop-Location
py -3.12 -m venv .venv; Check
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt pywebview pyinstaller imageio-ffmpeg keyring pystray==0.19.5; Check
$ff = & $py -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"; Check
New-Item -ItemType Directory -Force .venv\ffmpeg | Out-Null
Copy-Item $ff .venv\ffmpeg\ffmpeg.exe -Force
# Offline coding reference for Code Copilot (downloads about 130 MB the first time)
& $py build_reference.py .venv\reference; Check
# Python compiled to WebAssembly, for the sandbox
$wasm = ".venv\sandbox\python.wasm"
$hash = "e5dc5a398b07b54ea8fdb503bf68fb583d533f10ec3f930963e02b9505f7a763"
if (-not (Test-Path $wasm) -or (Get-FileHash $wasm).Hash -ne $hash) {
  New-Item -ItemType Directory -Force .venv\sandbox | Out-Null
  curl.exe -fL -o $wasm "https://github.com/vmware-labs/webassembly-language-runtimes/releases/download/python%2F3.12.0%2B20231211-040d5a6/python-3.12.0.wasm"; Check
  if ((Get-FileHash $wasm).Hash -ne $hash) { throw "python.wasm download is damaged" }
}
& $py -m PyInstaller desktop.py --name Eshu --icon eshu.ico --noconsole --noconfirm --clean `
  --add-data "web/dist;web/dist" --add-data "eshu.ico;." --add-data ".venv/reference/reference.db;reference" --add-data ".venv/reference/NOTICE.txt;reference" --add-binary ".venv/ffmpeg/ffmpeg.exe;bin" --add-data ".venv/sandbox/python.wasm;sandbox" `
  --add-binary ".venv/Lib/site-packages/wasmtime/win32-x86_64/_wasmtime.dll;wasmtime/win32-x86_64" --collect-all wasmtime --collect-all pyflakes --collect-submodules app --collect-submodules uvicorn --collect-submodules keyring.backends --collect-submodules pystray `
  --collect-all faster_whisper --collect-all ctranslate2 --collect-all av `
  --collect-all kokoro_onnx --collect-all espeakng_loader --collect-all language_tags `
  --collect-all ddgs --collect-all discord --collect-all pillow_heif --collect-data tzdata; Check
Write-Host "Done: dist\Eshu\Eshu.exe"
