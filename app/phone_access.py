"""Phone access through Tailscale, and the desktop port setting."""
import json, os, re, shutil, socket, subprocess

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.auth import require_admin
from app.backup import log
from app.config import BASE_DATA_DIR
from app.db import get_conn

router = APIRouter(prefix="/api/phone", tags=["phone"], dependencies=[Depends(require_admin)])
ENV_FILE = BASE_DATA_DIR / ".env"


def current_port():
    return int(os.getenv("ESHU_PORT", "8081"))


def _setting(name):
    try:
        found = re.findall(rf"^{name}=(\d+)", ENV_FILE.read_text(encoding="utf-8-sig"), re.M)
        return int(found[-1]) if found else None
    except OSError:
        return None


def _save(name, value):
    lines = ENV_FILE.read_text(encoding="utf-8-sig").splitlines() if ENV_FILE.exists() else []
    lines = [x for x in lines if not x.startswith(name + "=")] + [f"{name}={value}"]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def saved_port():
    return _setting("ESHU_PORT") or 8081


def _exe():
    default = r"C:\Program Files\Tailscale\tailscale.exe"
    return shutil.which("tailscale") or (default if os.path.exists(default) else None)


def _run(*args, timeout=10):
    return subprocess.run([_exe(), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


HTTPS_PORTS = (443, 8443, 10000)


def _serve() -> dict:
    return json.loads(_run("serve", "status", "--json").stdout or "{}")


def _https_ports(serve: dict, port: int) -> list[int]:
    """The secure ports that lead to Eshu on this local port."""
    found = []
    for address, site in (serve.get("Web") or {}).items():
        proxy = ((site.get("Handlers") or {}).get("/") or {}).get("Proxy", "")
        number = address.rsplit(":", 1)[-1]
        if proxy.rstrip("/").endswith(f"127.0.0.1:{port}") and number.isdigit():
            found.append(int(number))
    return found


def status_data():
    port = current_port()
    result = {"port": port, "saved_port": saved_port(), "installed": bool(_exe()),
              "signed_in": False, "enabled": False, "url": None,
              "secure": {"available": False, "enabled": False, "url": None}}
    if not result["installed"]:
        return result
    try:
        data = json.loads(_run("status", "--json").stdout or "{}")
        if data.get("BackendState") != "Running":
            return result
        result["signed_in"] = True
        ips = data.get("Self", {}).get("TailscaleIPs") or []
        ip = next((x for x in ips if "." in x), None)  # this computer's IPv4
        result["url"] = f"http://{ip}:{port}" if ip else None
        serve = _serve()
        forward = (serve.get("TCP") or {}).get(str(port), {}).get("TCPForward")
        result["enabled"] = forward == f"127.0.0.1:{port}"
        # Listed only once HTTPS certificates are turned on for the Tailscale account.
        name = next(iter(data.get("CertDomains") or []), "").rstrip(".")
        result["secure"]["available"] = bool(name)
        ports = _https_ports(serve, port)
        if name and ports:
            number = min(ports)
            result["secure"].update(enabled=True, url=f"https://{name}" + ("" if number == 443 else f":{number}"))
    except (subprocess.TimeoutExpired, ValueError, OSError, AttributeError):
        pass
    return result


def _command(*args) -> str:
    """Runs a tailscale command and returns what went wrong, or nothing."""
    try:
        done = _run(*args, timeout=15)
    except subprocess.TimeoutExpired:
        return "Tailscale didn't respond. Try again."
    return (done.stdout + done.stderr).strip()[:300] or "Tailscale refused." if done.returncode else ""


def _note(admin: int, action: str, detail: str) -> None:
    with get_conn() as c:
        log(c, admin, action, detail)


@router.get("")
def status():
    return status_data()


@router.post("/enable")
def enable(admin: int = Depends(require_admin)):
    if not status_data()["signed_in"]:
        raise HTTPException(409, "Install Tailscale and sign in first.")
    port, old = current_port(), _setting("ESHU_PHONE_PORT")
    problem = _command("serve", "--bg", f"--tcp={port}", f"tcp://127.0.0.1:{port}")
    if problem:
        return {**status_data(), "error": problem}
    if old and old != port:  # remove the forward Eshu made for its previous port
        _command("serve", f"--tcp={old}", "off")
    _save("ESHU_PHONE_PORT", port)
    _note(admin, "turned on Remote Access, port", str(port))
    return status_data()


def _secure_off() -> str:
    """Removes Eshu's secure address, including one left on a previous port."""
    try:
        serve = _serve()
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return "Tailscale didn't respond. Try again."
    ports = {current_port(), _setting("ESHU_PHONE_PORT") or current_port(), _setting("ESHU_HTTPS_TARGET") or current_port()}
    problems = [_command("serve", f"--https={n}", "off") for port in ports for n in _https_ports(serve, port)]
    return next((p for p in problems if p), "")


@router.post("/disable")
def disable(admin: int = Depends(require_admin)):
    now = status_data()
    if not now["signed_in"]:
        raise HTTPException(409, "Tailscale isn't running, so there is nothing to reach Eshu through.")
    problem = _secure_off() if _exe() else ""
    if now["enabled"]:
        problem = _command("serve", f"--tcp={current_port()}", "off") or problem
    _note(admin, "turned off Remote Access, port", str(current_port()))
    return {**status_data(), **({"error": problem} if problem else {})}


@router.post("/secure/enable")
def secure_enable(admin: int = Depends(require_admin)):
    now = status_data()
    if not now["signed_in"]:
        raise HTTPException(409, "Install Tailscale and sign in first.")
    if not now["secure"]["available"]:
        raise HTTPException(409, "Turn on HTTPS Certificates in your Tailscale account first, then press Check again.")
    port = current_port()
    problem = _secure_off()
    if not problem:
        try:
            used = {int(n) for n in (_serve().get("TCP") or {}) if str(n).isdigit()}
        except (subprocess.TimeoutExpired, ValueError, OSError):
            used = set()
        number = next((n for n in HTTPS_PORTS if n not in used and n != port), None)
        problem = _command("serve", "--bg", f"--https={number}", f"http://127.0.0.1:{port}") if number else \
            "Tailscale is already using all of its secure ports for other things."
    if problem:
        return {**status_data(), "error": problem}
    _save("ESHU_HTTPS_TARGET", port)
    _note(admin, "turned on the secure Remote Access address, port", str(port))
    return status_data()


@router.post("/secure/disable")
def secure_disable(admin: int = Depends(require_admin)):
    if not status_data()["signed_in"]:
        raise HTTPException(409, "Tailscale isn't running.")
    problem = _secure_off()
    _note(admin, "turned off the secure Remote Access address, port", str(current_port()))
    return {**status_data(), **({"error": problem} if problem else {})}


class PortIn(BaseModel):
    port: int


@router.post("/port")
def set_port(body: PortIn, admin: int = Depends(require_admin)):
    if not 1024 <= body.port <= 65535:
        raise HTTPException(400, "Choose a port from 1024 to 65535.")
    if body.port != current_port():
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", body.port))
            except OSError:
                raise HTTPException(409, f"Port {body.port} is taken. Try another.")
    _save("ESHU_PORT", body.port)
    with get_conn() as c:
        log(c, admin, "changed the Eshu port to", str(body.port))
    return status_data()
