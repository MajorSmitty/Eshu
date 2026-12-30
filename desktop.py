"""Run Eshu as a Windows desktop app, without Docker."""
# Major Smitty created Eshu and he can end it ;)
import base64, json, logging, os, secrets, shutil, socket, sqlite3, subprocess, sys, threading, time, urllib.request, webbrowser
from pathlib import Path

import portal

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


def page():
    """The window's address. It changes with each version, so screens cached by an older one aren't reused."""
    from app.about import VERSION
    return f"{URL}/?v={VERSION}"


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


SETUP = """<!doctype html><meta charset="utf-8"><title>Eshu</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box;margin:0}
body{min-height:100vh;display:grid;place-items:center;padding:24px;background:#101115;color:#e8e9ee;font:14px/1.55 system-ui,"Segoe UI",sans-serif}
form[hidden]{display:none}form{display:flex;flex-direction:column;gap:12px;width:100%;max-width:400px;padding:32px;text-align:center;background:#15161b;border:1px solid #2a2d35;border-radius:18px}
img{width:112px;height:112px;align-self:center}
h1{font-size:24px}.muted,#o{color:#9599a6}
input{width:100%;min-height:46px;padding:8px 12px;font:inherit;color:inherit;background:#101115;border:1px solid #3a3e49;border-radius:10px}
input:focus-visible,button:focus-visible{outline:2px solid #e0313f;outline-offset:1px}
label{display:flex;align-items:center;justify-content:center;gap:8px}label input{width:auto;min-height:0;accent-color:#c92a37}
button{min-height:46px;font:inherit;color:#fff;background:#c92a37;border:1px solid #e0313f;border-radius:10px;cursor:pointer}
button:hover{background:#da303e}button:disabled{opacity:.6;cursor:default}
#k{text-align:center;font:600 18px Consolas,monospace;letter-spacing:1px}
#ma,#mk,#fb,.way{background:transparent;border-color:#3a3e49}#ma:hover,#mk:hover,#fb:hover,.way:hover{background:#22242b}
.way{padding:14px 16px;text-align:left}.way:hover{border-color:#e0313f}.way b{display:block;font-size:16px}.way span{color:#9599a6}
#o button,#mt button{min-height:0;padding:2px 10px}
select{width:100%;min-height:46px;padding:8px;font:inherit;color:inherit;background:#101115;border:1px solid #3a3e49;border-radius:10px}
progress{width:100%;accent-color:#c92a37}[hidden]{display:none!important}#e{color:#ff8a93;min-height:1.55em}
</style>
<form id="w">
<img src="__LOGO__" alt="">
<h1>Welcome to Eshu</h1>
<p class="muted">How will you use this computer?</p>
<button type="button" class="way" id="wm"><b>Main PC</b><span>Runs the AI models and keeps your chats and files. Choose this if it's your only computer with Eshu.</span></button>
<button type="button" class="way" id="wp"><b>Portal PC</b><span>Uses the Eshu on your main PC. Set up the main PC first.</span></button>
<p class="muted">You can change this later in Settings, under Link.</p>
</form>
<form id="f" hidden>
<img src="__LOGO__" alt="">
<h1>Set up your main PC</h1>
<p class="muted">Create the admin account for this computer.</p>
<input id="u" placeholder="Admin username" aria-label="Admin username" autocomplete="username" autocapitalize="none" spellcheck="false" required>
<input id="p" type="password" placeholder="Password (8+ characters)" aria-label="Password" autocomplete="new-password" required>
<input id="c" type="password" placeholder="Confirm password" aria-label="Confirm password" autocomplete="new-password" required>
<label><input type="checkbox" id="s"> Show password</label>
<button id="b">Create account</button>
<button type="button" id="fb">Back</button>
<p id="e" role="alert"></p>
<p id="o"></p>
</form>
<form id="r" hidden>
<img src="__LOGO__" alt="">
<h1>Save your recovery code</h1>
<p class="muted">If you forget your password, this is the only way back into the admin account. It is shown once.</p>
<input id="k" readonly aria-label="Recovery code">
<button type="button" id="y">Copy code</button>
<label><input type="checkbox" required> I've saved it somewhere safe</label>
<button>Continue</button>
</form>
<form id="m" hidden>
<img src="__LOGO__" alt="">
<h1>Choose your first model</h1>
<p class="muted" id="mt"></p>
<select id="ms" aria-label="Model" hidden></select>
<progress id="mp" max="100" value="0" hidden></progress>
<button id="md" hidden>Download</button>
<button type="button" id="ma" hidden>Check again</button>
<button type="button" id="mk">Skip for now</button>
</form>
<script>
const text={running:"Ollama is running.",stopped:"Open Ollama before chatting.",
missing:"Ollama isn't installed. <button type='button' onclick='pywebview.api.get_ollama()'>Get Ollama</button>"};
addEventListener("pywebviewready",async()=>o.innerHTML=text[await pywebview.api.ollama()]);
wm.onclick=()=>{w.hidden=true; f.hidden=false; u.focus();};
fb.onclick=()=>{f.hidden=true; w.hidden=false; e.textContent="";};
wp.onclick=()=>pywebview.api.open_connect();
s.onchange=()=>p.type=c.type=s.checked?"text":"password";
f.onsubmit=async event=>{
 event.preventDefault();
 if(p.value.length<8) return e.textContent="Use at least 8 characters for the password.";
 if(p.value!==c.value) return e.textContent="The passwords don't match.";
 e.textContent=""; b.disabled=fb.disabled=true; b.textContent="Starting...";
 const result=await pywebview.api.create(u.value,p.value);
 if(result&&result.code){f.hidden=true; r.hidden=false; k.value=result.code;}
 else if(result){e.textContent=result; b.disabled=fb.disabled=false; b.textContent="Create account";}
};
y.onclick=()=>{k.select(); y.textContent=document.execCommand("copy")?"Copied":"Select the code and press Ctrl+C";};
r.onsubmit=event=>{event.preventDefault(); r.hidden=true; models();};
mk.onclick=()=>pywebview.api.open_app();
ma.onclick=()=>models();
async function models(){
 let found; try{found=await pywebview.api.model_offers();}catch{return pywebview.api.open_app();}
 if(found.have) return pywebview.api.open_app();
 m.hidden=false; const ready=!!found.offers; ms.hidden=md.hidden=!ready; ma.hidden=ready;
 if(!ready){mt.innerHTML=found.ollama==="missing"
   ?"Eshu needs Ollama to run models. <button type='button' onclick='pywebview.api.get_ollama()'>Get Ollama</button> Install it, then check again."
   :"Open Ollama, then check again."; return;}
 mt.textContent="These fit this computer. The download is large and happens once.";
 ms.replaceChildren(...found.offers.map(o=>new Option(o.name+" ("+o.gb+" GB): "+o.about,o.name,false,o.name===found.suggested)));
}
m.onsubmit=async event=>{
 event.preventDefault(); md.disabled=ms.disabled=true; mp.hidden=false; mk.textContent="Open Eshu and keep downloading";
 await pywebview.api.download_model(ms.value);
 const tick=setInterval(async()=>{
  const p=await pywebview.api.download_progress(); mp.value=p.percent; mt.textContent="Downloading... "+p.percent+"%";
  if(!p.done) return;
  clearInterval(tick);
  if(p.error){mt.textContent=p.error; md.disabled=ms.disabled=false; md.textContent="Try again";}
  else{mt.textContent="Your model is ready."; md.hidden=mp.hidden=true; mk.textContent="Open Eshu";}
 },800);
};
</script>"""


def with_logo(html):
    logo = base64.b64encode((BUNDLE / "eshu.ico").read_bytes()).decode()
    return html.replace("__LOGO__", "data:image/x-icon;base64," + logo)


def setup_page():
    return with_logo(SETUP)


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


def relaunch(close):
    """Closes this copy and starts another, which waits for this one to be gone."""
    program = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).resolve())]
    # The new copy must not think it is part of this one.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI", "ESHU_ADMIN_"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen([*program, "--after", str(os.getpid())], env=env, cwd=str(DATA))
    threading.Timer(1, close).start()  # long enough for the page to show its last message


def wait_for_exit(pid, seconds=60):
    if sys.platform == "win32":
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel.OpenProcess(0x00100000, False, pid))  # SYNCHRONIZE
        if handle:
            kernel.WaitForSingleObject(handle, seconds * 1000)
            kernel.CloseHandle(handle)
        return
    for _ in range(seconds * 10):
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.1)


class ThisPC:
    """What a page in the window may ask of this computer. A Portal shows another computer's pages, so it gets
    only this much. Never add anything here that reads files, passwords or keys."""
    def __init__(self):
        self._window = None
        self._server = None
        self._tray = None
        self._close = None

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


class Portal(ThisPC):
    def __init__(self, about):
        super().__init__()
        self._about = about
        self._alerts = None
        self._unlinked = False

    def computer(self):
        return {**super().computer(), "notifications": not self._alerts.off_file.exists() if self._alerts else None}

    def set_notifications(self, on):
        if self._alerts:
            if on:
                self._alerts.off_file.unlink(missing_ok=True)
            else:
                self._alerts.off_file.touch()
        return self.computer()

    def portal_info(self):
        from app import about
        target = about.install_dir()
        return {"version": about.VERSION, "can_update": bool(target) and about._writable(target), **{k: str(self._about.get(k, "")) for k in ("address", "host", "username")}}

    # The page asking for an update comes from another computer, so it can't choose what is installed:
    # only the main computer's version, only if newer, and only the file published on Eshu's GitHub page.
    def update_portal(self):
        from app import about
        target = about.install_dir()
        if not target or not about._writable(target):
            return "This copy can't update itself. Download the new version from GitHub."
        try:
            version = portal.main_version(self._about, portal.Store(DATA).token())
            if about.numbers(version) <= about.numbers(about.VERSION):
                return "This Portal is already up to date with the main PC."
            release = about.release_for(version)
        except (portal.PortalError, RuntimeError) as exc:
            return str(exc)
        if not release or not about.describe(release)["downloadable"]:
            return f"Eshu {version} isn't on GitHub yet. Try again later."
        if not about._lock.acquire(blocking=False):
            return None  # already on its way
        about._state.update(state="downloading", percent=0, error="")
        asset = next(a for a in release["assets"] if a.get("name") == about.ASSET)
        threading.Thread(target=about._install, args=(asset, target, has_users()), daemon=True).start()

    def update_progress(self):
        from app import about
        return {**about._state, "last": about._last_result()}

    def open_eshu(self):
        """Goes to the other computer's Eshu, or says what is in the way."""
        try:
            url = portal.sign_in(self._about, portal.Store(DATA).token())
        except portal.Unlinked as exc:
            self._unlinked = True
            return {"error": "It was unlinked from the main PC. Make a new link code there to use it again.", "unlinked": True}
        except portal.PortalError as exc:
            return {"error": str(exc), "unlinked": False}
        except Exception:
            logging.exception("Portal")
            return {"error": "Something went wrong. Try again.", "unlinked": False}
        self._window.load_url(url)

    def reconnect(self):
        self._window.load_html(with_logo(portal.OPENING))

    # Linking again, only after the main computer unlinked this one: a page must not be able to point it elsewhere.
    def link_again(self):
        if self._unlinked:
            self._window.load_html(with_logo(portal.CONNECT))

    def close_connect(self):
        self.reconnect()

    def connect_info(self):
        return {"name": socket.gethostname(), "has_data": False, "address": self._about["address"]}

    def connect(self, address, code, name):
        if not self._unlinked:
            return "This computer is already linked."
        try:
            about, token = portal.pair(address, code, name)
            portal.Store(DATA).save(about, token)
        except portal.PortalError as exc:
            return str(exc)
        except Exception:
            logging.exception("Portal")
            return "Something went wrong. Try again."
        self._unlinked = False
        self._about = about
        if self._alerts:
            self._alerts.relinked(about)
        self.reconnect()

    def disconnect(self):
        store = portal.Store(DATA)
        try:
            portal.ask("DELETE", self._about["address"], "/self", store.token())
        except Exception:  # it can still be unlinked from the other computer
            logging.info("Couldn't tell the main Eshu about disconnecting")
        store.forget()
        relaunch(self._close)


class Setup(ThisPC):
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

    # Turning this computer into a Portal
    def open_connect(self):
        self._window.load_html(with_logo(portal.CONNECT))

    def close_connect(self):
        if self._server:
            self._window.load_url(page())
        else:
            self._window.load_html(setup_page())

    def connect_info(self):
        return {"name": socket.gethostname(), "has_data": has_users()}

    def connect(self, address, code, name):
        try:
            about, token = portal.pair(address, code, name)
        except portal.PortalError as exc:
            return str(exc)
        except Exception:
            logging.exception("Portal")
            return "Something went wrong. Try again."
        try:
            portal.Store(DATA).save(about, token)
        except Exception:
            logging.exception("Portal key")
            try:
                portal.ask("DELETE", about["address"], "/self", token)
            except portal.PortalError:
                pass
            portal.Store(DATA).forget()
            return "Windows didn't let Eshu save the link, so nothing was changed."
        relaunch(self._close)

    def desktop_key(self):
        from app.about import DESKTOP_KEY
        return DESKTOP_KEY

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
        try:
            from app.db import get_conn
            from app.recovery import issue
            with get_conn() as c:
                admin = c.execute("SELECT id FROM users WHERE username=?", (user.strip(),)).fetchone()
                return {"code": issue(c, admin["id"])}
        except Exception:  # a code can still be made in Settings
            logging.exception("No recovery code")
            self.open_app()

    # Choosing a first model, right after the account is made
    _pull = None

    def model_offers(self):
        from app import catalog
        from app.hardware import limits
        try:
            if any(m["chat"] for m in catalog.installed()):
                return {"have": True}
        except Exception:
            return {"ollama": ollama_state()}
        budget = limits()["model_budget_gb"]
        chat = [(n, gb, about) for n, gb, about in catalog.RECOMMENDED if "embed" not in n]
        fits = [o for o in chat if o[1] <= budget * 0.92] or chat[:1]
        # The largest everyday model that fits; the specialist ones stay a choice.
        suggested = next((n for n, _, _ in reversed(fits) if n.startswith("qwen")), fits[0][0])
        return {"offers": [{"name": n, "gb": gb, "about": about} for n, gb, about in fits], "suggested": suggested}

    def download_model(self, name):
        from app import catalog
        if name not in [n for n, _, _ in catalog.RECOMMENDED] or (self._pull and not self._pull["done"]):
            return
        self._pull = state = {"percent": 0, "done": False, "error": ""}

        def run():
            import httpx
            try:
                with httpx.stream("POST", "http://127.0.0.1:11434/api/pull", json={"model": name}, timeout=None) as reply:
                    last = ""
                    for line in reply.iter_lines():
                        if not line:
                            continue
                        event = json.loads(line)
                        if event.get("error"):
                            raise RuntimeError(event["error"])
                        last = event.get("status", "")
                        if event.get("total"):
                            state["percent"] = round(100 * event.get("completed", 0) / event["total"])
                if last != "success":
                    raise RuntimeError("The download stopped early.")
            except Exception as exc:
                state["error"] = str(exc)[:200] or "The download failed."
            state["done"] = True
        threading.Thread(target=run, daemon=True).start()

    def download_progress(self):
        return dict(self._pull or {"percent": 0, "done": True, "error": ""})

    def open_app(self):
        self._window.load_url(page())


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


def newer_than_this(version):
    from app import about
    return about.numbers(version) > about.numbers(about.VERSION)


def main():
    configure()
    if "--after" in sys.argv:
        wait_for_exit(int(sys.argv[sys.argv.index("--after") + 1]))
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
    linked = portal.Store(DATA).load()  # set while this computer is a Portal
    api = Portal(linked) if linked else Setup()
    # Started by Windows: wait in the tray, unless there is no account yet or the tray is switched off.
    hidden = "--startup" in sys.argv and sys.platform == "win32" and not (DATA / "tray_off").exists()
    try:
        if linked:
            api._window = webview.create_window("Eshu Portal", html=with_logo(portal.OPENING), js_api=api, width=1280, height=850,
                                               background_color="#101115", hidden=hidden)
        elif has_users():
            api._server = start_server()
            api._window = webview.create_window("Eshu", page(), js_api=api, width=1280, height=850, hidden=hidden)
        else:
            api._window = webview.create_window("Eshu", html=setup_page(), js_api=api, width=1280, height=850,
                                               background_color="#101115")
    except RuntimeError as exc:
        api._window = webview.create_window("Eshu", html=f"<p>{exc}</p>")
    tray = None
    if sys.platform == "win32":
        try:
            from tray import Tray
            tray = api._tray = Tray(api._window, BUNDLE, DATA, lambda: linked or api._server is not None,
                                    [("Reconnect", api.reconnect)] if linked else [])
            if linked:
                api._alerts = portal.Alerts(linked, portal.Store(DATA), tray.notify, newer_than_this)
                api._alerts.start()
            else:
                from app import pcnotify
                pcnotify.show = tray.notify
        except Exception:  # without a tray, closing the window quits as before
            logging.exception("Tray icon unavailable")
            if hidden:
                api._window.hidden = False

    def close_for_update():
        tray.quit() if tray else api._window.destroy()

    api._close = close_for_update
    from app import about
    about.restart = close_for_update
    webview.start(private_mode=False, storage_path=str(DATA / ("webview-portal" if linked else "webview")))
    if linked and api._alerts:
        api._alerts.stop()
    if tray:
        tray.stop()
    if api._server:
        from app import alerts
        alerts.closing = True
        api._server[0].should_exit = True
        api._server[1].join(timeout=10)


if __name__ == "__main__":
    main()
