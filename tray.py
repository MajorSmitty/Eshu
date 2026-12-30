"""Keeps Eshu running in the Windows system tray after its window is closed."""
import ctypes
import threading
from pathlib import Path

SHOW_EVENT = "EshuShowWindow"


def ask_running_copy_to_show() -> bool:
    """Called by a second launch: tell the first one to open its window."""
    kernel = ctypes.windll.kernel32
    kernel.OpenEventW.restype = ctypes.c_void_p
    handle = kernel.OpenEventW(0x0002, False, SHOW_EVENT)  # EVENT_MODIFY_STATE
    if not handle:
        return False
    kernel.SetEvent(ctypes.c_void_p(handle))
    return True


class Tray:
    def __init__(self, window, bundle: Path, data: Path, server_running, extra=()):
        import pystray
        from PIL import Image
        self.window, self.server_running, self.quitting = window, server_running, False
        self.off_file, self.told_file = data / "tray_off", data / "tray_told"

        def item(label, act):  # pystray refuses a function that takes more than these two
            return pystray.MenuItem(label, lambda _icon, _item: act())
        menu = pystray.Menu(
            pystray.MenuItem("Open Eshu", self.show, default=True),
            *(item(label, act) for label, act in extra),
            pystray.MenuItem("Keep running when closed", self.toggle, checked=lambda _item: not self.off_file.exists()),
            pystray.MenuItem("Quit Eshu", self.quit))
        self.icon = pystray.Icon("Eshu", Image.open(bundle / "eshu.ico"), "Eshu", menu)
        self.icon.run_detached()
        threading.Thread(target=self._wait_for_second_launch, daemon=True).start()
        window.events.closing += self.on_closing

    def _wait_for_second_launch(self):
        kernel = ctypes.windll.kernel32
        kernel.CreateEventW.restype = ctypes.c_void_p
        event = ctypes.c_void_p(kernel.CreateEventW(None, False, False, SHOW_EVENT))
        while kernel.WaitForSingleObject(event, 0xFFFFFFFF) == 0:
            self.show()

    def show(self, *_):
        self.window.show()
        self.window.restore()

    def toggle(self, *_):
        if self.off_file.exists():
            self.off_file.unlink()
        else:
            self.off_file.touch()
        self.icon.update_menu()

    def notify(self, title, body):
        self.icon.notify(body[:250] or " ", title[:60])

    def quit(self, *_):
        self.quitting = True
        self.window.destroy()

    def on_closing(self):
        shutting_down = ctypes.windll.user32.GetSystemMetrics(0x2000)  # never hold up Windows shutdown
        if self.quitting or shutting_down or self.off_file.exists() or not self.server_running():
            return True
        threading.Timer(0.05, self._hide).start()  # hiding inside the close event can freeze the window
        return False

    def _hide(self):
        self.window.hide()
        if not self.told_file.exists():
            self.told_file.touch()
            self.icon.notify("Eshu is still running. Right-click its tray icon to quit.", "Eshu")

    def stop(self):
        self.icon.stop()
