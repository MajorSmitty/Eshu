"""Eshu Portal: this copy of Eshu as a window onto the Eshu running on another computer.

Nothing runs or is stored here except the other computer's address and this device's key."""
import ipaddress, json, logging, re, socket, threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

# Only Tailscale's own addresses (or this computer, for testing) may be used without https.
PRIVATE = [ipaddress.ip_network(n) for n in ("100.64.0.0/10", "fd7a:115c:a1e0::/48", "127.0.0.0/8", "::1/128")]
MISSING = "Couldn't reach Eshu there. Check that Tailscale is on for both computers, and that Eshu is running with Remote Access turned on."
SERVICE, ENTRY = "Eshu", "portal"  # where Windows Credential Manager keeps the key


class PortalError(Exception):
    """Something to show the person as it is."""


class Unlinked(PortalError):
    pass


def read_address(text: str) -> tuple[str, str]:
    """The address to connect to, and the code if a whole link was pasted."""
    text = text.strip()
    typed = re.match(r"https?://", text, re.I)
    try:
        parts = urlsplit(text if typed else "http://" + text)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        raise PortalError("That address doesn't look right.")
    if not host or parts.username or parts.password or not re.fullmatch(r"[A-Za-z0-9.:_-]+", host):
        raise PortalError("Enter the address shown in Eshu's Settings, under Link.")
    scheme = parts.scheme.lower() if typed else "https" if host.lower().endswith(".ts.net") and not port else "http"
    shown = f"[{host}]" if ":" in host else host
    if scheme == "http":
        port = port or 8081
    code = parse_qs(parts.fragment).get("link", [""])[0]
    return f"{scheme}://{shown}" + (f":{port}" if port else ""), code


def check_private(address: str) -> None:
    """Checked before every connection, since a name can lead somewhere else on another network."""
    parts = urlsplit(address)
    if parts.scheme == "https":
        return
    try:
        found = {ipaddress.ip_address(r[4][0].split("%")[0]) for r in socket.getaddrinfo(parts.hostname, None)}
    except (OSError, ValueError):
        raise PortalError(MISSING)
    if not found or not all(any(ip in net for net in PRIVATE) for ip in found):
        raise PortalError("That isn't a Tailscale address. Use the one shown in Eshu's Settings, under Link.")


def ask(method: str, address: str, path: str, token: str = "", patience: int = 15, **body) -> httpx.Response:
    check_private(address)
    try:
        with httpx.Client(timeout=httpx.Timeout(patience, connect=8), trust_env=False) as client:
            response = client.request(method, address + "/api/link" + path, json=body or None,
                                      headers={"Authorization": "Bearer " + token} if token else {})
    except httpx.HTTPError:
        raise PortalError(MISSING)
    if response.status_code in (502, 503, 504):  # Tailscale's secure address answers this way when Eshu is closed
        raise PortalError(MISSING)
    return response


def answer(response: httpx.Response) -> dict:
    try:
        data = response.json()
    except ValueError:
        data = None
    if response.is_success and isinstance(data, dict):
        return data
    detail = data.get("detail") if isinstance(data, dict) else None
    raise PortalError(detail if isinstance(detail, str) else f"Eshu gave an unexpected answer ({response.status_code}).")


def pair(address: str, code: str, name: str) -> tuple[dict, str]:
    """Links this computer. Returns what to remember about the other one, and this device's key."""
    address, found = read_address(address)
    code = code.strip() or found
    if not code:
        raise PortalError("Enter the link code too.")
    hello = ask("GET", address, "/hello")
    try:
        known = hello.is_success and hello.json().get("app") == "eshu"
    except (ValueError, AttributeError):
        known = False
    if not known:
        raise PortalError("There is no Eshu 7 at that address. Update Eshu on the main computer first, then check the address.")
    data = answer(ask("POST", address, "/pair", code=code, name=name, kind="portal"))
    return {"address": address, "host": data["host"], "username": data["username"]}, data["token"]


class Store:
    """portal.json says that this computer is a Portal. The key itself is in Windows Credential Manager."""
    def __init__(self, folder: Path):
        self.file = folder / "portal.json"

    def load(self) -> dict | None:
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            return saved if saved.get("address") else None
        except (OSError, ValueError, AttributeError):
            return None

    def save(self, about: dict, token: str) -> None:
        import keyring
        keyring.set_password(SERVICE, ENTRY, token)
        self.file.write_text(json.dumps(about), encoding="utf-8")

    def token(self) -> str:
        import keyring
        return keyring.get_password(SERVICE, ENTRY) or ""

    def forget(self) -> None:
        self.file.unlink(missing_ok=True)
        try:
            import keyring
            keyring.delete_password(SERVICE, ENTRY)
        except Exception:  # it was never saved
            logging.info("No Portal key to remove")


def main_version(about: dict, token: str) -> str:
    """The Eshu version on the main computer."""
    response = ask("GET", about["address"], "/alerts", token)
    if response.status_code == 401:
        raise Unlinked("This computer was unlinked from the main one.")
    return str(answer(response).get("version", ""))


def sign_in(about: dict, token: str) -> str:
    """An address that opens Eshu already signed in."""
    response = ask("POST", about["address"], "/session", token, window=True)
    if response.status_code == 401:
        raise Unlinked("This computer was unlinked from the main one.")
    data = answer(response)
    # A new query each time, or the window would only see the part after # change and not load anything.
    return f"{about['address']}/?portal={data['ticket'][:8]}#enter={data['ticket']}"


class Alerts:
    """Shows the main Eshu's Windows pop-ups on this computer too, also while the window is closed to the tray."""
    MANY = 3  # more than this at once become a single pop-up

    def __init__(self, about: dict, store: Store, show, is_newer=lambda version: False):
        self.about, self.store, self.show, self.is_newer = about, store, show, is_newer
        self.off_file, self.stopped = store.file.with_name("portal_quiet"), threading.Event()
        self.told_file = store.file.with_name("portal_told")  # the last version a pop-up was shown for
        self.boot, self.after = "", 0
        self.wake = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self) -> None:
        self.stopped.set()
        self.wake.set()

    def relinked(self, about: dict) -> None:
        self.about, self.boot = about, ""
        self.wake.set()  # don't sit out the pause that being unlinked started

    def _run(self) -> None:
        pause = 0
        while True:
            self.wake.wait(pause)
            self.wake.clear()
            if self.stopped.is_set():
                return
            try:
                pause = self.once()
            except Unlinked:
                pause = 60
            except PortalError:  # asleep, off or out of reach; it is asked again soon
                pause = 15
            except Exception:
                logging.exception("Portal pop-ups")
                pause = 60

    def once(self) -> int:
        """Waits for the next pop-ups and shows them. Returns the seconds to leave before asking again."""
        if self.off_file.exists():
            self.boot = ""  # when switched back on, begin with what comes next
            return 3
        reply = ask("GET", self.about["address"], f"/alerts?boot={self.boot}&after={self.after}", self.store.token(), patience=40)
        if reply.status_code == 401:
            raise Unlinked("This computer was unlinked from the main one.")
        data = answer(reply)
        self.boot, self.after = str(data["boot"]), int(data["after"])
        found = data["alerts"]
        if self.off_file.exists() or self.stopped.is_set():
            return 1
        version = str(data.get("version", ""))
        if self.is_newer(version) and not (self.told_file.exists() and self.told_file.read_text(encoding="utf-8") == version):
            self.told_file.write_text(version, encoding="utf-8")
            found = [{"title": "Update this Portal", "body": f"Your main PC now has Eshu {version}. Open Settings → Link here to match it."}, *found]
        if len(found) > self.MANY:
            self.show("Eshu", f"{len(found)} new notifications. Open Eshu to read them.")
        else:
            for number, item in enumerate(found):
                if number and self.stopped.wait(2):  # or Windows shows only the last one
                    break
                self.show(str(item["title"]), str(item["body"]))
        return 1


STYLE = """<!doctype html><meta charset="utf-8"><title>Eshu</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box;margin:0}
body{min-height:100vh;display:grid;place-items:center;padding:24px;background:#101115;color:#e8e9ee;font:14px/1.55 system-ui,"Segoe UI",sans-serif}
form,main{display:flex;flex-direction:column;gap:12px;width:100%;max-width:420px;padding:32px;text-align:center;background:#15161b;border:1px solid #2a2d35;border-radius:18px}
img{width:96px;height:96px;align-self:center}
h1{font-size:24px}.muted{color:#9599a6}label{text-align:left}ol{padding-left:20px;text-align:left}
input{display:block;width:100%;min-height:46px;margin-top:4px;padding:8px 12px;font:inherit;color:inherit;background:#101115;border:1px solid #3a3e49;border-radius:10px}
input:focus-visible,button:focus-visible{outline:2px solid #e0313f;outline-offset:1px}
#code{font:600 18px Consolas,monospace;letter-spacing:2px;text-transform:uppercase}#code::placeholder{font-weight:400;opacity:.5}
button{min-height:46px;font:inherit;color:#fff;background:#c92a37;border:1px solid #e0313f;border-radius:10px;cursor:pointer}
button:hover{background:#da303e}button:disabled{opacity:.6;cursor:default}
button.quiet{background:transparent;border-color:#3a3e49}button.quiet:hover{background:#22242b}
[hidden]{display:none!important}#error{color:#ff8a93;min-height:1.55em}
</style>"""

CONNECT = STYLE + """
<form id="form">
<img src="__LOGO__" alt="">
<h1>Connect to your Eshu</h1>
<p class="muted">Use the Eshu that runs on another computer. Its models do the work, and your chats and files stay there.</p>
<ol class="muted"><li>Turn on Tailscale on both computers, with the same account.</li>
<li>On the main computer, open Eshu and go to <b>Settings &rarr; Link</b>.</li>
<li>Press <b>Create link code</b>, then enter what it shows.</li></ol>
<label>Address<input id="address" placeholder="100.x.y.z:8081" autocomplete="off" autocapitalize="none" spellcheck="false" autofocus required></label>
<label>Link code<input id="code" placeholder="ABCD-EFGH" autocomplete="off" spellcheck="false" maxlength="32"></label>
<label>Name for this computer<input id="name" maxlength="60" required></label>
<p class="muted" id="pause" hidden>Eshu on this computer will be paused, including its reminders, automations and Discord bot. Its chats and files are kept, and come back when you disconnect.</p>
<button id="go">Connect</button>
<button type="button" class="quiet" id="back">Back</button>
<p id="error" role="alert"></p>
</form>
<script>
const $=id=>document.getElementById(id);
addEventListener("pywebviewready",async()=>{const about=await pywebview.api.connect_info(); $("name").value=about.name; $("pause").hidden=!about.has_data; if(about.address) $("address").value=about.address; $(about.address?"code":"address").focus();});
$("address").oninput=()=>{const found=$("address").value.match(/#link=([\\w-]+)/); if(found) $("code").value=found[1];};
$("back").onclick=()=>pywebview.api.close_connect();
$("form").onsubmit=async event=>{
 event.preventDefault(); $("error").textContent=""; $("go").disabled=true; $("go").textContent="Connecting...";
 let problem; try{problem=await pywebview.api.connect($("address").value,$("code").value,$("name").value);}catch{problem="Something went wrong. Try again.";}
 if(problem){$("error").textContent=problem; $("go").disabled=false; $("go").textContent="Connect";}
 else $("go").textContent="Linked. Opening Eshu...";
};
</script>"""

OPENING = STYLE + """
<main>
<img src="__LOGO__" alt="">
<h1 id="title">Connecting...</h1>
<p class="muted" id="where"></p>
<p id="error" role="alert"></p>
<button id="again" hidden>Try again</button>
<button id="relink" hidden>Link again</button>
<button class="quiet" id="leave" hidden>Disconnect this computer</button>
</main>
<script>
const $=id=>document.getElementById(id); let timer;
async function open_(){
 clearTimeout(timer); $("again").disabled=true;
 const about=await pywebview.api.portal_info(); $("where").textContent=about.host+" ("+about.address+")";
 const result=await pywebview.api.open_eshu();
 $("again").disabled=false; if(!result) return;
 $("title").textContent=result.unlinked?"This computer isn't linked":"Can't reach your Eshu";
 $("relink").hidden=!result.unlinked;
 $("error").textContent=result.error; $("again").hidden=result.unlinked; $("leave").hidden=false;
 $("leave").textContent="Stop using this computer as a Portal";
 if(!result.unlinked) timer=setTimeout(open_,10000);
}
$("again").onclick=open_;
$("relink").onclick=()=>pywebview.api.link_again();
$("leave").onclick=()=>{if(confirm("Stop using this computer as a Portal? Nothing on the main computer is deleted.")){$("leave").disabled=true; pywebview.api.disconnect();}};
addEventListener("pywebviewready",open_);
</script>"""
