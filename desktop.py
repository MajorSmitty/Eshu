"""Run Eshu as a Windows desktop app, without Docker."""
import json, os, secrets, shutil, socket, sqlite3, sys, threading, time, urllib.request, webbrowser
from pathlib import Path

PORT, URL = 8081, "http://127.0.0.1:8081"  # replaced once the server picks a port
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DATA = Path(os.getenv("ESHU_HOME") or Path(os.getenv("APPDATA", Path.home())) / "Eshu")


def configure():
    DATA.mkdir(parents=True, exist_ok=True)
    env_file = DATA / ".env"
    if not env_file.exists():
        env_file.write_text(f"SESSION_SECRET={secrets.token_urlsafe(48)}\n", encoding="utf-8")
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and not key.startswith("#"):
            os.environ[key.strip()] = value.strip()
    # Always override the Docker paths, even if an old .env was copied in
    os.environ.update(
        DATA_DIR=str(DATA), DATABASE_URL="sqlite:///" + (DATA / "eshu.db").as_posix(),
        SKILLS_DIR=str(DATA / "skills"), EXPORTS_DIR=str(DATA / "exports"),
        OLLAMA_BASE_URL="http://127.0.0.1:11434")
    os.environ["PATH"] = str(BUNDLE / "bin") + os.pathsep + os.environ["PATH"]  # bundled FFmpeg
    office = Path(os.getenv("ProgramFiles", "")) / "LibreOffice" / "program"
    if office.is_dir():
        os.environ["PATH"] += os.pathsep + str(office)
    if sys.stdout is None:  # windowed exe has no console
        sys.stdout = sys.stderr = open(DATA / "eshu.log", "a", encoding="utf-8", buffering=1)
    os.chdir(BUNDLE)  # main.py looks for web/dist relative to here


def has_users():
    try:
        with sqlite3.connect(DATA / "eshu.db") as db:
            return db.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0
    except sqlite3.Error:
        return False


def ollama_state():
    try:
        urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=2)
        return "running"
    except OSError:
        default = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
        return "stopped" if shutil.which("ollama") or os.path.exists(default) else "missing"


def port_free(port):
    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex(("127.0.0.1", port)) == 0:
            return False
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def start_server():
    global PORT, URL
    try:
        wanted = int(os.getenv("ESHU_PORT", "8081"))
    except ValueError:
        wanted = 8081
    PORT = next((p for p in [wanted, *range(8081, 8131)] if 1024 <= p <= 65535 and port_free(p)), None)
    if PORT is None:
        raise RuntimeError("No free port was found. Restart your computer and try again.")
    URL = f"http://127.0.0.1:{PORT}"
    os.environ["ESHU_PORT"] = str(PORT)  # read by the Phone access page
    import uvicorn
    from app.main import app
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(600):
        if server.started:
            return server, thread
        if not thread.is_alive():
            break
        time.sleep(0.1)
    raise RuntimeError(f"Eshu didn't start. See {DATA / 'eshu.log'}")


SETUP = """<body style="font-family:Segoe UI;max-width:360px;margin:60px auto">
<h2>Set up Eshu</h2><p id="o"></p>
<p><input id="u" placeholder="Admin username"></p>
<p><input id="p" type="password" placeholder="Password (8+ characters)"></p>
<button onclick="go()">Create account</button> <p id="e"></p>
<script>
const text={running:"Ollama is running.",stopped:"Open Ollama before chatting.",
missing:"Ollama isn't installed. <button onclick='pywebview.api.get_ollama()'>Get Ollama</button>"};
addEventListener("pywebviewready",async()=>o.innerHTML=text[await pywebview.api.ollama()]);
async function go(){e.textContent="Starting...";
 e.textContent=await pywebview.api.create(u.value,p.value)||""}
</script>"""


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_enabled():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, "Eshu")[0] == startup_command()
    except OSError:
        return False


def startup_command():
    return f'"{sys.executable}" --startup'


def set_startup(on):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            winreg.SetValueEx(key, "Eshu", 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, "Eshu")
            except FileNotFoundError:
                pass


class Setup:
    def __init__(self):
        self._window = None
        self._server = None
        self._tray = None

    def ollama(self):
        return ollama_state()

    def get_ollama(self):
        webbrowser.open("https://ollama.com/download")

    # Saved login lives in Windows Credential Manager, never in Eshu's files
    def saved_login(self):
        import keyring
        found = keyring.get_password("Eshu", "login")
        return json.loads(found) if found else None

    def remember_login(self, user, password):
        import keyring
        keyring.set_password("Eshu", "login", json.dumps({"username": user, "password": password}))

    def forget_login(self):
        import keyring
        if keyring.get_password("Eshu", "login"):
            keyring.delete_password("Eshu", "login")

    # Settings that belong to this PC, offered only inside the desktop window
    def computer(self):
        return {"startup": startup_enabled() if getattr(sys, "frozen", False) and sys.platform == "win32" else None,
                "keep_running": not (DATA / "tray_off").exists() if self._tray else None}

    def set_startup(self, on):
        set_startup(bool(on))
        return self.computer()

    def set_keep_running(self, on):
        if self._tray and bool(on) == self._tray.off_file.exists():
            self._tray.toggle()
        return self.computer()

    def pick_folder(self):
        import webview
        chosen = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        return chosen[0] if chosen else None

    def create(self, user, password):
        if not user.strip() or len(password) < 8:
            return "Enter a username and at least 8 characters."
        os.environ.update(ESHU_ADMIN_USER=user.strip(), ESHU_ADMIN_PASS=password)
        try:
            self._server = start_server()
        except Exception as exc:
            return str(exc)
        self._window.load_url(URL)


# The AppId in installer.iss
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{7C1E4B52-9A3D-4F6E-B8D2-5E0A6C91D4F7}_is1"


def note_version():
    """After an update from inside Eshu, Windows' list of installed apps should show the new version."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    import winreg
    from app.about import VERSION
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            folder = winreg.QueryValueEx(key, "InstallLocation")[0]
            if Path(folder).resolve() == Path(sys.executable).resolve().parent:
                winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, VERSION)
    except OSError:
        pass  # not installed with the setup program


def main():
    configure()
    if "--server" in sys.argv:  # no window, for testing
        start_server()[1].join()
        return
    import webview
    if sys.platform == "win32":  # only one copy may use the database
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        lock = kernel.CreateMutexW(None, False, "EshuDesktop")
        if ctypes.get_last_error() == 183:
            from tray import ask_running_copy_to_show
            # Starting with Windows must never pop a window up over a copy that is already running.
            if "--startup" not in sys.argv and not ask_running_copy_to_show():
                ctypes.windll.user32.MessageBoxW(None, "Eshu is already open.", "Eshu", 0)
            return
    note_version()
    webview.settings["ALLOW_DOWNLOADS"] = True  # off by default in pywebview
    api = Setup()
    # Started by Windows: wait in the tray, unless there is no account yet or the tray is switched off.
    hidden = "--startup" in sys.argv and sys.platform == "win32" and not (DATA / "tray_off").exists()
    try:
        if has_users():
            api._server = start_server()
            api._window = webview.create_window("Eshu", URL, js_api=api, width=1280, height=850, hidden=hidden)
        else:
            api._window = webview.create_window("Eshu", html=SETUP, js_api=api, width=1280, height=850)
    except RuntimeError as exc:
        api._window = webview.create_window("Eshu", html=f"<p>{exc}</p>")
    tray = None
    if sys.platform == "win32":
        try:
            from tray import Tray
            tray = api._tray = Tray(api._window, BUNDLE, DATA, lambda: api._server is not None)
            from app import pcnotify
            pcnotify.show = tray.notify
        except Exception:  # without a tray, closing the window quits as before
            import logging
            logging.exception("Tray icon unavailable")
            if hidden:
                api._window.hidden = False

    def close_for_update():
        tray.quit() if tray else api._window.destroy()

    from app import about
    about.restart = close_for_update
    webview.start(private_mode=False, storage_path=str(DATA / "webview"))
    if tray:
        tray.stop()
    if api._server:
        api._server[0].should_exit = True
        api._server[1].join(timeout=10)


if __name__ == "__main__":
    main()
