"""End-to-end tests of the installed Compresso app, driven through its real UI
like a user would: native file dialogs, buttons, popups. Outputs are checked
on disk with the app's own bundled ffmpeg and mediainfo.

Windows: UI Automation (pywinauto). macOS: the webview isn't exposed to
accessibility, so text on screen is found with Vision OCR and clicked with
real mouse events.

Usage: python e2e.py --app <exe or .app> --media <dir> --out <dir>
            --ffmpeg <path> --mediainfo <path> --version <x.y.z>
Env: E2E_LICENSE_KEY (real license key; the license cases fail without it).
     E2E_PROGRESS=true: the build has the progress screen that follows the
     work (percentage, time passed / left); its cases are skipped otherwise.
The key is never printed: screenshots taken while it's on screen are deleted
and any text read from the screen is redacted.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"

ap = argparse.ArgumentParser()
ap.add_argument("--app", required=True)
ap.add_argument("--media", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--ffmpeg", required=True)
ap.add_argument("--mediainfo", required=True)
ap.add_argument("--version", required=True)
ap.add_argument("--only", default="", help="comma-separated step names (one shard of the run)")
ap.add_argument("--shard", default="", help="shard name, for the summary")
A = ap.parse_args()
os.makedirs(A.out, exist_ok=True)

KEY = os.environ.get("E2E_LICENSE_KEY", "").strip()
WRONG_KEY = "COMPRESSO-PRO-E2E-TEST-00000000"
PROGRESS = os.environ.get("E2E_PROGRESS", "").strip().lower() == "true"
DOWNLOADS = os.path.join(os.path.expanduser("~"), "Downloads", "Compresso")
HERE = os.path.dirname(os.path.abspath(__file__))


def redact(text):
    if KEY:
        text = text.replace(KEY, "****")
    return re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", text)


def log(*a):
    print(redact(" ".join(str(x) for x in a)), flush=True)


def sh(*cmd, check=False):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise Failure(f"{cmd[0]} failed: {(r.stdout + r.stderr)[-500:]}")
    return r


class Failure(Exception):
    pass


def wait_until(fn, timeout, every=1.0):
    end = time.time() + timeout
    while True:
        v = fn()
        if v or time.time() > end:
            return v
        time.sleep(every)


# ---------------------------------------------------------------------------
# Platform drivers. Both offer the same small set of user actions.
# ---------------------------------------------------------------------------

class MacUI:
    BUNDLE = "com.lovish888.compresso"

    def __init__(self):
        self.items = []
        self.shot = 0
        self.secret = False  # the key or the owner's details are on screen
        self.bin = os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "e2e-bin")
        os.makedirs(self.bin, exist_ok=True)
        for name in ("mac_ocr", "mac_click"):
            sh("swiftc", "-O", "-o", os.path.join(self.bin, name), os.path.join(HERE, name + ".swift"), check=True)

    # --- app
    def start(self):
        sh("open", A.app)
        if not wait_until(lambda: sh("pgrep", "-f", "Compresso.app/Contents/MacOS").returncode == 0, 30):
            raise Failure("App did not start")
        time.sleep(6)
        self.focus()
        # Keep the whole window on screen, top-left
        proc = f'(first process whose bundle identifier is "{self.BUNDLE}")'
        self.osa(f'tell application "System Events" to tell {proc} to set position of window 1 to {{0, 30}}')
        log("window:", self.osa(f'tell application "System Events" to tell {proc} to get {{position, size}} of window 1'),
            "desktop:", self.osa('tell application "Finder" to get bounds of window of desktop'))
        time.sleep(1)

    def quit(self):
        self.osa('tell application "Compresso" to quit')
        time.sleep(2)
        sh("pkill", "-f", "Compresso.app/Contents/MacOS")
        time.sleep(2)

    def running(self):
        return sh("pgrep", "-f", "Compresso.app/Contents/MacOS").returncode == 0

    def focus(self):
        self.osa(f'tell application "System Events" to set frontmost of (first process whose bundle identifier is "{self.BUNDLE}") to true')
        time.sleep(1)

    def osa(self, script):
        r = sh("osascript", "-e", script)
        return (r.stdout + r.stderr).strip()

    # --- screen
    def screenshot(self, name):
        path = os.path.join(A.out, name + ".png")
        sh("screencapture", "-x", path)
        return path

    def read(self):
        self.shot += 1
        png = self.screenshot(f"screen-{self.shot:03}")
        r = sh(os.path.join(self.bin, "mac_ocr"), png)
        self.items = [json.loads(l) for l in r.stdout.splitlines() if l.strip()]
        self.png = png
        if not hasattr(self, "_px"):
            r = sh("sips", "-g", "pixelWidth", "-g", "pixelHeight", png)
            self._px = [int(l.split(":")[1]) for l in r.stdout.splitlines() if "pixel" in l]
        if self.secret or (KEY and any(KEY[-6:] in i["text"] for i in self.items)):
            os.remove(png)  # never keep a picture of the key or the owner's details
        return self.items

    def texts(self):
        return [i["text"] for i in self.read()]

    def _scale(self):
        b = self.osa('tell application "Finder" to get bounds of window of desktop')
        x0, y0, x1, y1 = [int(v) for v in b.split(", ")]
        return (x1 - x0) / self._px[0], (y1 - y0) / self._px[1]

    @staticmethod
    def _norm(text):
        # OCR reads button icons as a leading "•", "©" or a lone letter ("G Done"):
        # drop them
        return re.sub(r"^(?:[^\w(]+|[A-Za-z]\s+(?=[A-Z]))", "", text.strip()).lower()

    def _find(self, text, exact, last, read=True):
        if read:
            self.read()
        t = text.lower()
        c = [i for i in self.items if (self._norm(i["text"]) == t if exact else t in i["text"].lower())]
        if not c:
            return None
        c.sort(key=lambda i: (i["y"], i["x"]))
        return c[-1] if last else c[0]

    def click_confirm(self, label):
        """The popup's own button: the one on the same row as the popup's Cancel."""
        self.read()
        cancel = self._find("Cancel", True, True, read=False)
        c = [i for i in self.items if self._norm(i["text"]) == label.lower()]
        if not c or not cancel:
            raise Failure(f"Popup button '{label}' not found: {self.screen_text()[:600]}")
        item = min(c, key=lambda i: abs(i["y"] - cancel["y"]) + abs(i["x"] - cancel["x"]) / 10)
        log(f"click popup '{item['text']}'")
        self.click_at(item)

    def dump_screen(self, why):
        """Prints a small JPEG of the screen into the log (base64), for debugging
        from places that can't download artifacts."""
        if self.secret or not getattr(self, "png", None) or not os.path.exists(self.png):
            return
        jpg = os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "dump.jpg")
        sh("sips", "-Z", "900", "-s", "format", "jpeg", "-s", "formatOptions", "40", self.png, "--out", jpg)
        import base64
        with open(jpg, "rb") as f:
            data = base64.b64encode(f.read()).decode()
        print(f"E2E-SHOT-BEGIN {why}")
        for i in range(0, len(data), 4000):
            print(data[i:i + 4000])
        print("E2E-SHOT-END", flush=True)

    def click_at(self, item, double=False):
        sx, sy = self._scale()
        x = (item["x"] + item["w"] / 2) * sx
        y = (item["y"] + item["h"] / 2) * sy
        sh(os.path.join(self.bin, "mac_click"), str(round(x)), str(round(y)))
        if double:
            time.sleep(0.05)
            sh(os.path.join(self.bin, "mac_click"), str(round(x)), str(round(y)))
        time.sleep(0.8)

    def scroll(self, lines, right=False):
        """Scroll the app window (negative: down). right=True scrolls the right-hand
        column (the Settings panel), else the middle of the window."""
        sx, sy = self._scale()
        title = self._find("Compresso", True, True, read=False)  # window title, below the menu bar
        if title:
            cx, cy = (title["x"] + title["w"] / 2) * sx, title["y"] * sy + 400
        else:
            cx, cy = self._px[0] * sx / 2, self._px[1] * sy / 2
        if right:
            cx += 330  # the window is 1000 pt wide; Settings is its right third
        sh(os.path.join(self.bin, "mac_click"), str(round(cx)), str(round(cy)), "scroll", str(lines))
        time.sleep(1)

    def click(self, text, exact=False, last=False, timeout=15):
        item = wait_until(lambda: self._find(text, exact, last), timeout, every=1.5)
        for right in (True, False, True, False):  # below the fold? scroll down and look again
            if item:
                break
            self.scroll(-10, right=right)
            item = self._find(text, exact, last)
        if not item:
            where = sorted(self.items, key=lambda i: -i["y"])[:8]
            log("lowest text on screen (px):", [(i["text"][:20], round(i["x"]), round(i["y"])) for i in where],
                "screenshot px:", getattr(self, "_px", None))
            self.dump_screen(f"'{text}' not found")
            raise Failure(f"'{text}' not on screen. Screen: {self.screen_text()[:600]}")
        log(f"click '{item['text']}'")
        self.click_at(item)

    def screen_text(self):
        return redact(" | ".join(i["text"] for i in self.items))

    def key(self, name):
        codes = {"enter": 36, "esc": 53, "delete": 51, "tab": 48}
        self.osa(f'tell application "System Events" to key code {codes[name]}')
        time.sleep(0.5)

    def select_all(self):
        self.osa('tell application "System Events" to keystroke "a" using {command down}')
        time.sleep(0.5)

    def type(self, s):
        s = s.replace("\\", "\\\\").replace('"', '\\"')
        self.osa(f'tell application "System Events" to keystroke "{s}"')
        time.sleep(0.5)

    # --- native panels
    def _goto(self, path):
        self.osa('tell application "System Events" to keystroke "g" using {command down, shift down}')
        time.sleep(1.5)
        self.select_all()
        self.type(path)
        time.sleep(1)
        self.key("enter")
        time.sleep(2.5)

    def pick_files(self, folder, anchor):
        if not wait_until(lambda: self._find("Cancel", True, True), 15, every=1.5):
            raise Failure("File panel did not open: " + self.screen_text()[:400])
        self._goto(folder)
        item = wait_until(lambda: self._find(anchor, False, False), 10, every=1.5)
        if not item:
            raise Failure(f"'{anchor}' not listed in the file panel: " + self.screen_text()[:600])
        self.click_at(item)
        self.select_all()
        self.click("Open", exact=True, last=True)
        time.sleep(3)

    def pick_folder(self, path):
        if not wait_until(lambda: self._find("Cancel", True, True), 15, every=1.5):
            raise Failure("Folder panel did not open: " + self.screen_text()[:400])
        parent, name = os.path.split(path)
        self._goto(parent)
        item = wait_until(lambda: self._find(name, True, False), 10, every=1.5)
        if not item:
            raise Failure(f"'{name}' not listed in the folder panel: " + self.screen_text()[:600])
        self.click_at(item)
        self.click("Open", exact=True, last=True)
        time.sleep(3)

    # --- page controls
    def choose(self, index, current, letters, wanted):
        self.click(current)
        time.sleep(1)
        self.type(letters)
        self.key("enter")
        time.sleep(1)
        if not wait_until(lambda: self._find(wanted, False, False), 5):
            raise Failure(f"'{wanted}' not selected: " + self.screen_text()[:400])

    def value_of(self, label):
        lab = self._find(label, True, False, read=False) or self._find(label, False, False, read=False)
        if not lab:
            return None
        below = [i for i in self.items
                 if i["y"] > lab["y"] + lab["h"] * 0.5 and i["y"] < lab["y"] + lab["h"] * 5
                 and i["x"] < lab["x"] + lab["w"] and i["x"] + i["w"] > lab["x"] - lab["h"]
                 and i is not lab]
        below.sort(key=lambda i: i["y"])
        return below[0]["text"] if below else None

    def type_key(self, key):
        # Click into the key field first: after a failed attempt the focus is
        # elsewhere, and typing would not replace the wrong key
        self.read()
        field = (self._find("Enter your license key", False, False, read=False)
                 or self._find(WRONG_KEY[:12], False, False, read=False))
        if field:
            self.click_at(field)
        self.select_all()
        self.key("delete")
        self.type(key)

    # --- machine
    def ffmpeg_running(self):
        return sh("pgrep", "-x", "ffmpeg").returncode == 0

    def shift_clock(self, hours):
        sh("sudo", "systemsetup", "-setusingnetworktime", "off")
        now = time.time() + hours * 3600
        sh("sudo", "date", "-u", time.strftime("%m%d%H%M%Y.%S", time.gmtime(now)))

    def block_hosts(self, hosts):
        lines = "".join(f"127.0.0.1 {h}\n" for h in hosts)
        sh("sudo", "sh", "-c", f"cp /etc/hosts /tmp/hosts.e2e && printf '{lines}' >> /etc/hosts")
        sh("sudo", "dscacheutil", "-flushcache")
        sh("sudo", "killall", "-HUP", "mDNSResponder")

    def unblock_hosts(self):
        sh("sudo", "sh", "-c", "[ -f /tmp/hosts.e2e ] && cp /tmp/hosts.e2e /etc/hosts")
        sh("sudo", "dscacheutil", "-flushcache")
        sh("sudo", "killall", "-HUP", "mDNSResponder")


class _Pid:
    """A process we didn't start ourselves (the Store app, started through its alias)."""
    def __init__(self, pid):
        self.pid = pid

    def poll(self):
        r = subprocess.run(["tasklist", "/FI", f"PID eq {self.pid}", "/NH"], capture_output=True, text=True)
        return None if str(self.pid) in r.stdout else 0


class WinUI:
    def __init__(self):
        from pywinauto import Desktop, keyboard
        self.Desktop = Desktop
        self.kb = keyboard
        self.win = None
        self.proc = None
        self.lines = []
        self.secret = False

    # --- app
    def start(self):
        launcher = subprocess.Popen([A.app])
        self.win = None
        end = time.time() + 60
        while time.time() < end:
            ws = self.Desktop(backend="uia").windows(process=launcher.pid, title="Compresso") \
                or self.Desktop(backend="uia").windows(title="Compresso")
            if ws:
                self.win = ws[0]
                break
            time.sleep(1)
        if not self.win:
            raise Failure("App window not found")
        pid = self.win.process_id()
        self.proc = launcher if pid == launcher.pid else _Pid(pid)
        time.sleep(6)
        try:
            self.win.maximize()
        except Exception as e:
            log("maximize:", e)
        self.focus()

    def quit(self):
        # Close the window like a user does, so the webview saves its storage
        # (a forced kill can lose the last writes, e.g. a just-activated license)
        if self.proc and self.proc.poll() is None:
            sh("taskkill", "/PID", str(self.proc.pid))
            if not wait_until(lambda: self.proc.poll() is not None, 15):
                log("The app did not close; killing it")
                sh("taskkill", "/PID", str(self.proc.pid), "/T", "/F")
        time.sleep(3)

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def focus(self):
        try:
            self.win.set_focus()
        except Exception as e:
            log("focus:", e)
        time.sleep(0.5)

    # --- screen
    def screenshot(self, name):
        if self.secret:
            return None
        from PIL import ImageGrab
        path = os.path.join(A.out, name + ".png")
        ImageGrab.grab().save(path)
        return path

    def _elements(self, root=None):
        root = root or self.win
        try:
            return root.descendants()
        except Exception:
            return []

    def read(self):
        out = []
        for e in self._elements():
            try:
                name = e.window_text()
                if e.element_info.control_type == "ComboBox":
                    try:
                        name = e.iface_value.CurrentValue or name
                    except Exception:
                        pass
                if name:
                    out.append((name, e))
            except Exception:
                pass
        self.lines = out
        return out

    def texts(self):
        return [t for t, _ in self.read()]

    def screen_text(self):
        return redact(" | ".join(t for t, _ in self.lines))

    def _find(self, text, exact, last, read=True):
        if read:
            self.read()
        t = text.lower()
        c = [(n, e) for n, e in self.lines if (n.strip().lower() == t if exact else t in n.lower())]
        if not c:
            return None
        buttons = [x for x in c if x[1].element_info.control_type == "Button"]
        c = buttons or c
        return c[-1][1] if last else c[0][1]

    def click_confirm(self, label):
        """The popup's own button (it comes after the page's buttons)."""
        self.click(label, exact=True, last=True)

    def _visible(self, el):
        r, w = el.rectangle(), self.win.rectangle()
        return r.width() > 0 and r.top >= w.top and r.bottom <= w.bottom - 4

    def scroll(self, lines, right=False):
        from pywinauto import mouse
        w = self.win.rectangle()
        mouse.scroll(coords=((w.left + w.right) // 2, (w.top + w.bottom) // 2), wheel_dist=lines)
        time.sleep(1)

    def click(self, text, exact=False, last=False, timeout=15):
        el = wait_until(lambda: self._find(text, exact, last), timeout, every=1)
        if not el:
            raise Failure(f"'{text}' not on screen. Screen: {self.screen_text()[:1500]}")
        self.focus()
        for _ in range(6):  # below the fold? scroll it into the window
            if self._visible(el):
                break
            self.scroll(-5)
            el = self._find(text, exact, last) or el
        if self._fg_pid() != self.proc.pid:
            self.clear_overlays()
            self.focus()
        log(f"click '{text}'")
        el.click_input()
        time.sleep(1)

    def key(self, name):
        self.kb.send_keys({"enter": "{ENTER}", "esc": "{ESC}", "delete": "{DEL}", "tab": "{TAB}"}[name])
        time.sleep(0.5)

    def select_all(self):
        self.kb.send_keys("^a")

    def type(self, s):
        s = re.sub(r"([{}+^%~()\[\]])", r"{\1}", s)
        self.kb.send_keys(s, with_spaces=True, pause=0.02)
        time.sleep(0.5)

    @staticmethod
    def _exe(pid):
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True)
        return r.stdout.split(",")[0].strip('"').lower()

    def _overlays(self):
        out = []
        for w in self.Desktop(backend="uia").windows():
            i = w.element_info
            if i.class_name == "Windows.UI.Core.CoreWindow" and i.process_id != self.proc.pid:
                exe = self._exe(i.process_id)
                if exe and exe != "explorer.exe":
                    out.append((i.process_id, exe, i.name))
        return out

    def clear_overlays(self):
        """Windows sometimes covers the whole screen with a "Microsoft account" setup
        window (seen on the Arm64 runner image, run by wwahost.exe); it takes every
        mouse click and comes back once when closed. Close it until it stays closed."""
        try:
            for _ in range(8):
                found = self._overlays()
                if not found:
                    return
                for pid, exe, name in found:
                    log(f"closing overlay '{name}' ({exe})")
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
                time.sleep(4)
            log(f"overlay still there: {self._overlays()}")
        except Exception as e:
            log(f"overlay check failed: {e}")

    @staticmethod
    def _fg_pid():
        import ctypes, ctypes.wintypes
        pid = ctypes.wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.windll.user32.GetForegroundWindow(), ctypes.byref(pid))
        return pid.value

    # --- native dialogs
    def _dialog(self):
        def find():
            try:
                for w in self.win.children(control_type="Window"):
                    return w
            except Exception:
                pass
            return None
        def find_top():  # some systems show the picker as a top-level window
            try:
                for w in self.Desktop(backend="uia").windows():
                    i = w.element_info
                    if i.process_id == self.proc.pid and i.class_name == "#32770":
                        return w
            except Exception:
                pass
            return None
        d = wait_until(lambda: find() or find_top(), 60, every=0.5)
        if not d:
            try:
                for w in self.Desktop(backend="uia").windows():
                    i = w.element_info
                    log(f"  top window: pid={i.process_id} class={i.class_name!r} title={i.name!r}")
                for w in self.win.descendants(control_type="Window"):
                    log(f"  inner window: class={w.element_info.class_name!r} title={w.element_info.name!r}")
                log(f"  app pid={self.proc.pid}; screen: {self.screen_text()[:600]}")
                import ctypes, ctypes.wintypes
                u = ctypes.windll.user32
                r = self.win.rectangle()
                for x, y in (((r.left + r.right) // 2, (r.top + r.bottom) // 2), (r.left + 40, r.top + 15)):
                    h = u.GetAncestor(u.WindowFromPoint(ctypes.wintypes.POINT(x, y)), 2)
                    buf = ctypes.create_unicode_buffer(256)
                    u.GetClassNameW(h, buf, 256)
                    pid = ctypes.wintypes.DWORD()
                    u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                    log(f"  window under ({x},{y}): class={buf.value!r} pid={pid.value}")
                fg = self._fg_pid()
                log(f"  foreground: pid={fg} exe={self._exe(fg)}")
            except Exception as e:
                log(f"  window dump failed: {e}")
            raise Failure("Dialog did not open")
        time.sleep(1.5)
        return d

    def _by_id(self, dlg, auto_id, control_type=None):
        out = []
        for e in self._elements(dlg):
            info = e.element_info
            if info.automation_id == auto_id and (control_type is None or info.control_type == control_type):
                out.append(e)
        return out

    def _set_name(self, dlg, text, ids=("1148", "1152")):
        boxes = []
        for i in ids:
            boxes += self._by_id(dlg, i, "Edit")
        if not boxes:
            boxes = [e for e in self._elements(dlg) if e.element_info.control_type == "Edit"]
        if not boxes:
            raise Failure("No name box in the dialog")
        box = boxes[-1]
        box.iface_value.SetValue(text)
        box.set_focus()
        time.sleep(0.3)

    def _press_ok(self, dlg):
        ok = self._by_id(dlg, "1", "Button")
        if not ok:
            raise Failure("No Open/Select button in the dialog")
        ok[0].click_input()
        time.sleep(3)

    def pick_files(self, folder, anchor):
        dlg = self._dialog()
        self._set_name(dlg, folder)
        self.key("enter")
        time.sleep(2.5)
        items = [e for e in self._elements(dlg) if e.element_info.control_type == "ListItem"]
        if not items:
            raise Failure("No files listed in the dialog")
        items[0].click_input()
        self.select_all()
        time.sleep(0.5)
        self._press_ok(dlg)

    def pick_folder(self, path):
        dlg = self._dialog()
        self._set_name(dlg, path)
        self._press_ok(dlg)

    # --- page controls
    def choose(self, index, current, letters, wanted):
        combos = [e for e in self._elements() if e.element_info.control_type == "ComboBox"]
        if len(combos) <= index:
            raise Failure(f"Only {len(combos)} dropdowns on screen")
        self.focus()
        combos[index].click_input()
        time.sleep(1)
        self.type(letters)
        self.key("enter")
        time.sleep(1)
        if not wait_until(lambda: self._find(wanted, False, False), 5):
            raise Failure(f"'{wanted}' not selected: " + self.screen_text()[:400])

    def value_of(self, label):
        names = [n for n, _ in self.lines]
        for i, n in enumerate(names):
            if n.strip() == label and i + 1 < len(names):
                return names[i + 1]
        return None

    def type_key(self, key):
        edits = [e for e in self._elements() if e.element_info.control_type == "Edit"]
        if not edits:
            raise Failure("License key field not found")
        self.focus()
        edits[-1].click_input()
        self.select_all()
        self.key("delete")
        self.type(key)

    # --- machine
    def ffmpeg_running(self):
        r = sh("tasklist", "/FI", "IMAGENAME eq ffmpeg.exe", "/NH")
        return "ffmpeg.exe" in r.stdout

    def shift_clock(self, hours):
        sh("powershell", "-NoProfile", "-Command",
           f"Stop-Service w32time -ErrorAction SilentlyContinue; Set-Date -Adjust ([TimeSpan]::FromHours({hours})) | Out-Null")

    HOSTS = r"C:\Windows\System32\drivers\etc\hosts"

    def block_hosts(self, hosts):
        shutil.copy(self.HOSTS, os.path.join(A.out, "..", "hosts.e2e"))
        with open(self.HOSTS, "a") as f:
            f.write("\n" + "".join(f"127.0.0.1 {h}\n" for h in hosts))
        sh("ipconfig", "/flushdns")

    def unblock_hosts(self):
        saved = os.path.join(A.out, "..", "hosts.e2e")
        if os.path.exists(saved):
            shutil.copy(saved, self.HOSTS)
        sh("ipconfig", "/flushdns")


ui = MacUI() if IS_MAC else WinUI()

# ---------------------------------------------------------------------------
# Output checks (bundled ffmpeg / mediainfo)
# ---------------------------------------------------------------------------


def media_info(path):
    r = sh(A.mediainfo, "--Output=JSON", path)
    try:
        tracks = json.loads(r.stdout)["media"]["track"]
    except Exception:
        return {}
    info = {}
    for t in tracks:
        info.setdefault(t.get("@type"), t)
    return info


def decodes(path):
    r = sh(A.ffmpeg, "-v", "error", "-i", path, "-f", "null", "-")
    return r.returncode == 0 and not r.stderr.strip()


def check_image(path, width=None, height=None):
    info = media_info(path)
    img = info.get("Image") or info.get("Video") or {}
    problems = []
    if img.get("Format") != "JPEG":
        problems.append(f"format {img.get('Format')}")
    if width and int(img.get("Width", 0)) != width:
        problems.append(f"width {img.get('Width')} != {width}")
    if height and int(img.get("Height", 0)) != height:
        problems.append(f"height {img.get('Height')} != {height}")
    if not decodes(path):
        problems.append("does not decode")
    return problems


def check_video(path, width=None, height=None, audio=True, crf=None, subme=None):
    info = media_info(path)
    v, a = info.get("Video", {}), info.get("Audio")
    problems = []
    if v.get("Format") != "AVC":
        problems.append(f"video {v.get('Format')}")
    if width and int(v.get("Width", 0)) != width:
        problems.append(f"width {v.get('Width')} != {width}")
    if height and int(v.get("Height", 0)) != height:
        problems.append(f"height {v.get('Height')} != {height}")
    if audio:
        if not a or a.get("Format") != "AAC":
            problems.append(f"audio {a and a.get('Format')}")
        elif int(float(a.get("BitRate", 0))) > 150000:
            problems.append(f"audio bitrate {a.get('BitRate')}")
    elif a:
        problems.append("has audio, expected none")
    settings = v.get("Encoded_Library_Settings", "")
    if crf is not None and f"crf={crf:.1f}" not in settings:
        problems.append(f"crf {re.search(r'crf=[0-9.]+', settings)} != {crf}")
    if subme is not None and f"subme={subme}" not in settings:
        problems.append(f"preset (subme) {re.search(r'subme=[0-9]+', settings)} != {subme}")
    if not decodes(path):
        problems.append("does not decode")
    return problems


def listing(folder):
    out = {}
    for d, _, files in os.walk(folder):
        for f in files:
            p = os.path.join(d, f)
            out[os.path.relpath(p, folder).replace("\\", "/")] = os.path.getsize(p)
    return out


def digest(folder):
    h = hashlib.sha256()
    for rel in sorted(listing(folder)):
        h.update(rel.encode())
        with open(os.path.join(folder, rel), "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()


def size_bytes(text):
    m = re.search(r"([\d.]+)\s*(Bytes|KB|MB|GB)", text or "")
    if not m:
        return None
    return float(m.group(1)) * {"Bytes": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3}[m.group(2)]


def number(text):
    m = re.match(r"\s*(\d+)", text or "")
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------

results = []
state = {"trial_runs": 0, "activated": False}


def screen():
    """All text on screen, as one line."""
    return " ".join(ui.texts())


def record(case, name, ok, detail=""):
    results.append({"case": case, "name": name, "ok": bool(ok), "detail": redact(str(detail))[:1500]})
    log(("PASS" if ok else "FAIL"), f"[{case}] {name}", detail if not ok else "")


def skip(case, name, why):
    results.append({"case": case, "name": name, "ok": True, "skipped": why})
    log("SKIP", f"[{case}] {name}: {why}")


def media(*p):
    return os.path.join(A.media, *p)


def to_dashboard():
    """Back to the Files screen from wherever the app is."""
    for _ in range(3):
        t = screen()
        if "Choose Files" in t and "Activate" not in t and "Cancel" not in t:
            return
        # Only labels that are on screen now (looking for absent ones scrolls
        # and retries, which wastes a minute)
        for label in ("Done", "Cancel", "Back", "Go Back", "Sure", "OK"):
            if label in t and ui._find(label, True, True, read=False):
                try:
                    ui.click(label, exact=True, last=True, timeout=2)
                    break
                except Failure:
                    pass
        else:
            ui.key("esc")
        time.sleep(1.5)
        if "Files" in ui.texts():
            try:
                ui.click("Files", exact=True, timeout=2)
            except Failure:
                pass
    if "Choose Files" not in screen():
        log("Restarting the app to get back to the dashboard")
        ui.quit()
        ui.start()


def start_compression(button="Compress All"):
    """Click Compress All / Start Compression. A free run counts towards the
    trial as soon as it starts (unless the trial is used up)."""
    def started():
        t = screen()
        return any(k in t for k in ("Stop Compression", "Space Saved", "Already Compressed", "trial limit", "Compression Complete"))
    ui.click(button)
    if not wait_until(started, 20, every=2):
        log(f"'{button}' didn't start anything; clicking it again")
        ui.click(button)
        if not wait_until(started, 20, every=2):
            raise Failure(f"'{button}' did nothing. Screen: {ui.screen_text()[:1500]}")
    if not state["activated"] and state["trial_runs"] < 5 and "trial limit" not in screen():
        state["trial_runs"] += 1


def compress_files(folder, anchor):
    ui.click("Choose Files")
    ui.pick_files(folder, anchor)
    start_compression()


def wait_results(timeout=900):
    found = wait_until(lambda: any(k in screen() for k in
                                   ("Space Saved", "Already Compressed", "trial limit")), timeout, every=4)
    ui.screenshot(f"results-{len(results):02}")
    if not found:
        raise Failure("Results screen not shown: " + ui.screen_text()[:1500])
    t = screen()
    if "trial limit" in t:
        raise Failure("Free trial blocked this run: " + ui.screen_text()[:300])
    return {k: ui.value_of(k) for k in ("Original Size", "Compressed Size", "Images Compressed",
                                       "Videos Compressed", "Files Copied")}


def new_outputs(before):
    after = listing(DOWNLOADS)
    return {k: v for k, v in after.items() if k not in before}


def step(name):
    def wrap(fn):
        fn.step = name
        return fn
    return wrap


@step("launch")
def t_launch():
    ui.start()
    ok = wait_until(lambda: "Choose Files" in screen(), 30, every=2)
    ui.screenshot("launch")
    record(28, "Installs and launches", ui.running() and ok, ui.screen_text()[:400])
    time.sleep(5)  # version popups appear 2-3 s after start
    t = screen()
    record(26, "Not blocked by min_supported_version (live Firestore)",
           "No Longer Supported" not in t, ui.screen_text()[:300])
    record(25, "No update notice for the newest version (live Firestore)",
           "Update Available" not in t, ui.screen_text()[:300])


@step("free-limit")
def t_free_limit():
    ui.click("Choose Files")
    ui.pick_files(media("free-limit"), "base.jpg")
    t = screen()
    ok = "limited to 10 files" in t or "limited to 10" in t
    ui.screenshot("free-limit")
    record(14, "Free: more than 10 files at once asks to upgrade", ok, ui.screen_text()[:400])
    to_dashboard()


@step("images")
def t_images():
    before = listing(DOWNLOADS)
    src = digest(media("images"))
    compress_files(media("images"), "photo.jpg")
    shown = wait_results()
    out = new_outputs(before)
    log("outputs:", out)
    expected = {
        "photo.jpg": (1500, 1000), "pic.jpg": (1280, 960), "noise.jpg": (1500, 1000),
        "art.jpg": (1280, None), "My Photo é (copy).jpg": (1280, 960),
        "a-very-long-file-name-" + "x" * 90 + ".jpg": (1000, 800),
    }
    if IS_MAC:
        expected["phone.jpg"] = (1500, 1000)
    problems = []
    for name, (w, h) in expected.items():
        if name not in out:
            problems.append(f"missing {name}")
        else:
            p = check_image(os.path.join(DOWNLOADS, name), w, h)
            if p:
                problems.append(f"{name}: {', '.join(p)}")
    record(1, "Images jpg/jpeg/png/webp" + ("/heic" if IS_MAC else "") + " become valid, resized JPGs",
           not problems, problems)
    # Small and empty files are copied, not compressed
    copied_ok = "tiny.jpg" in out and out["tiny.jpg"] == os.path.getsize(media("images", "tiny.jpg")) and "empty.jpg" in out
    record(5, "Small files are copied as they are", copied_ok, {k: v for k, v in out.items() if k.startswith(("tiny", "empty"))})
    bad = [k for k in out if k.startswith(("broken", "notes"))]
    record(9, "Broken image and unsupported file: no output, no crash",
           not bad and ui.running(), f"unexpected outputs: {bad}" if bad else "")
    record(10, "Odd names (spaces, accents, brackets, long names) work",
           "My Photo é (copy).jpg" in out and any(k.startswith("a-very-long") for k in out), list(out))
    n_img = len(expected)
    counts = (number(shown["Images Compressed"]), number(shown["Files Copied"]))
    comp = sum(v for k, v in out.items() if not k.startswith(("tiny", "empty")))
    shown_comp = size_bytes(shown["Compressed Size"])
    size_ok = shown_comp is not None and abs(shown_comp - comp) <= max(0.01 * comp, 20 * 1024)
    record(6, "Results screen counts and sizes match the files on disk",
           counts == (n_img, 2) and size_ok,
           f"shown {shown}, expected {n_img} images / 2 copied / {comp} B on disk")
    untouched = digest(media("images")) == src
    record(7, "Output goes to Downloads/Compresso; originals untouched", untouched and len(out) >= n_img,
           "" if untouched else "original files changed")
    to_dashboard()


@step("videos")
def t_videos():
    before = listing(DOWNLOADS)
    src = digest(media("videos"))
    compress_files(media("videos"), "clip.mp4")
    shown = wait_results()
    out = new_outputs(before)
    log("outputs:", out)
    clips = ["clip.mp4"] + [f"clip({i}).mp4" for i in range(1, 7)]
    problems = []
    for name in clips:
        if name not in out:
            problems.append(f"missing {name}")
        else:
            p = check_video(os.path.join(DOWNLOADS, name), 1280, 720, crf=26, subme=6)
            if p:
                problems.append(f"{name}: {', '.join(p)}")
    record(2, "Videos mp4/mov/avi/mkv/webm/mpg/mpeg become H.264 + AAC 128k MP4s (7 same-named files, none overwritten)",
           not problems, problems)
    p1 = check_video(os.path.join(DOWNLOADS, "noaudio.mp4"), 1280, 720, audio=False) if "noaudio.mp4" in out else ["missing"]
    p2 = check_video(os.path.join(DOWNLOADS, "odd.mp4"), 1278, 718) if "odd.mp4" in out else ["missing"]
    record(2, "Video without audio, and with odd dimensions (1279x719)", not p1 and not p2,
           f"noaudio: {p1}; odd: {p2}")
    record(9, "Broken video: no output, no crash", "broken.mp4" not in out and ui.running(), list(out))
    record(6, "Video counts on the results screen", number(shown["Videos Compressed"]) == 9, shown)
    record(7, "Original videos untouched", digest(media("videos")) == src)
    to_dashboard()


@step("phone")
def t_phone():
    """Real footage as phones record it: HEVC .mov, portrait (rotation flag),
    4K, variable frame rate, AV1. Sizes follow the app's rule: 2560 px and up
    is halved, 1280-2560 px becomes 1280 on the longest side."""
    before = listing(DOWNLOADS)
    src = digest(media("phone"))
    compress_files(media("phone"), "4k.mp4")
    shown = wait_results()
    out = new_outputs(before)
    log("outputs:", out)
    expect = {  # output name: (width, height, has audio)
        "iphone-hevc.mp4": (1280, 720, True),
        "4k.mp4": (1920, 1080, True),
        "vfr.mp4": (1280, 720, True),
        "av1.mp4": (1280, 720, False),
    }
    problems = []
    for name, (w, h, audio) in expect.items():
        p = check_video(os.path.join(DOWNLOADS, name), w, h, audio=audio) if name in out else ["missing"]
        if p:
            problems.append(f"{name}: {', '.join(p)}")
    record(2, "Phone videos: HEVC .mov, 4K, variable frame rate, AV1 become H.264 + AAC MP4s at the right size",
           not problems, problems)
    # Portrait: the output must still play upright (720x1280, or 1280x720 with a 90/270 rotation flag)
    pp = os.path.join(DOWNLOADS, "portrait.mp4")
    p = check_video(pp) if "portrait.mp4" in out else ["missing"]
    if not p:
        v = media_info(pp).get("Video", {})
        w, h, rot = int(v.get("Width", 0)), int(v.get("Height", 0)), round(float(v.get("Rotation", 0) or 0))
        upright = (w, h) == (720, 1280) and rot in (0, 180) or (w, h) == (1280, 720) and rot in (90, 270)
        if not upright:
            p = [f"{w}x{h}, rotation {rot}: would play sideways or at the wrong size"]
    record(2, "Portrait phone video stays upright", not p, p)
    record(6, "Phone video count on the results screen", number(shown["Videos Compressed"]) == 5, shown)
    record(7, "Original phone videos untouched", digest(media("phone")) == src)
    to_dashboard()


@step("folder")
def t_folder():
    out_dir = media("album_compressed")
    shutil.rmtree(out_dir, ignore_errors=True)
    src = digest(media("album"))
    ui.click("Folders", exact=True)
    ui.click("Select Folder", last=True)
    ui.pick_folder(media("album"))
    found = wait_until(lambda: "Scan Results" in screen(), 120, every=2)
    ui.screenshot("scan-results")
    record(11, "Scans a folder with subfolders", found, ui.screen_text()[:400])
    if not found:
        raise Failure("No scan results")
    start_compression("Start Compression")
    wait_results()
    out = listing(out_dir)
    log("folder output:", out)
    long_rel = "a-long-folder-name-" + "y" * 40 + "/another-long-folder-name-" + "z" * 40 + "/deep-photo-" + "w" * 40 + ".jpg"
    expected = {"cover.jpg", "trip/beach.jpg", "trip/beach(1).jpg", "trip/day two/waves.mp4", long_rel}
    problems = []
    if set(out) != expected:
        problems.append(f"files {sorted(out)} != {sorted(expected)}")
    for rel in expected & set(out):
        p = check_video(os.path.join(out_dir, rel)) if rel.endswith(".mp4") else check_image(os.path.join(out_dir, rel))
        if p:
            problems.append(f"{rel}: {', '.join(p)}")
    record(13, "Output folder mirrors the folder structure (incl. long paths, name clash)", not problems, problems)
    record(7, "Original folder untouched", digest(media("album")) == src)
    to_dashboard()


@step("folder-limit")
def t_folder_limit():
    ui.click("Folders", exact=True)
    ui.click("Select Folder", last=True)
    ui.pick_folder(media("huge"))
    ok = wait_until(lambda: "Folder too large" in screen(), 60, every=2)
    ui.screenshot("folder-limit")
    record(14, "Free: folders over 1 GB ask to upgrade", ok, ui.screen_text()[:400])
    to_dashboard()


@step("scan-stop")
def t_scan_stop():
    ui.click("Folders", exact=True)
    ui.click("Select Folder", last=True)
    ui.pick_folder(media("many"))
    if not wait_until(lambda: "Stop Scan" in screen(), 60, every=1):
        raise Failure("Scan didn't start or ended too fast: " + ui.screen_text()[:400])
    ui.click("Stop Scan")
    ui.click_confirm("Stop Scanning")
    back = wait_until(lambda: any(k in screen() for k in ("Select Folder", "Choose Files")), 30, every=2)
    ui.screenshot("scan-stopped")
    record(12, "Stop a folder scan", back and ui.running(), ui.screen_text()[:400])
    to_dashboard()


@step("stop")
def t_stop():
    before = listing(DOWNLOADS)
    compress_files(media("stop"), "long1.mp4")
    if not wait_until(lambda: "Stop Compression" in screen(), 60, every=1):
        raise Failure("Compression didn't start: " + ui.screen_text()[:400])
    ui.click("Stop Compression")
    ui.click_confirm("Stop Compression")
    shown = wait_until(lambda: any(k in screen() for k in ("Space Saved", "Already Compressed", "Choose Files")), 120, every=2)
    time.sleep(3)
    out = new_outputs(before)
    broken = {k: p for k in out if (p := check_video(os.path.join(DOWNLOADS, k)))}
    ui.screenshot("stopped")
    record(8, "Stop mid-way: app responsive, ffmpeg stopped, no half-written files",
           shown and ui.running() and not ui.ffmpeg_running() and not broken and len(out) < 3,
           f"outputs {out}, broken {broken}, ffmpeg running {ui.ffmpeg_running()}")
    to_dashboard()


def watch_progress(timeout=900):
    """Reads the progress screen until the results show. One sample per read:
    whole-batch percent, this video's percent, which file, and the time line."""
    samples = []
    end = time.time() + timeout
    while time.time() < end:
        t = screen()
        if any(k in t for k in ("Space Saved", "Already Compressed", "trial limit")):
            break
        overall = re.search(r"(\d{1,3})\s*% Complete", t)
        video = re.search(r"This video:\s*(\d{1,3})\s*%", t)
        count = re.search(r"Compressing \((\d+)/(\d+)\)", t)
        samples.append({
            "s": round(time.time() - end + timeout, 1),
            "overall": int(overall.group(1)) if overall else None,
            "video": int(video.group(1)) if video else None,
            "file": f"{count.group(1)}/{count.group(2)}" if count else None,
            "passed": "Time passed" in t,
            "left": bool(re.search(r"(few seconds|less than a minute|about \d+ (min|h)\b[^|]*?) left", t, re.I)),
        })
        time.sleep(0.5)
    return samples


def went_back(values):
    """Drops in the percentage that the next reading confirms (a single odd
    OCR reading on macOS is not a drop; a real one stays down)."""
    drops, high = [], -1
    for i, v in enumerate(values):
        if v < high and (i + 1 == len(values) or values[i + 1] < high):
            drops.append(f"{high}% -> {v}%")
        high = max(high, v)
    return drops


def brief(samples):
    return " ".join(f"{s['s']}s:{s['overall']}%/{s['video']}%({s['file']})" for s in samples)[:1200]


@step("progress-long")
def t_progress_long():
    name = "Long video: the percentage moves before it's done, never goes back, time passed and left show"
    if not PROGRESS:
        skip(32, name, "build without the progress screen that follows the work")
        return
    before = listing(DOWNLOADS)
    compress_files(media("progress"), "long.mp4")
    samples = watch_progress()
    shown = wait_results()
    out = new_outputs(before)
    overall = [s["overall"] for s in samples if s["overall"] is not None]
    moving = [v for v in overall if 0 < v < 100]
    drops = went_back(overall)
    p = check_video(os.path.join(DOWNLOADS, "long.mp4"), 1280, 720) if "long.mp4" in out else ["missing"]
    record(32, name,
           len(set(moving)) >= 3 and not drops and any(s["passed"] for s in samples)
           and any(s["left"] for s in samples) and not p and number(shown["Videos Compressed"]) == 1,
           f"percent readings {len(overall)}, distinct between 0 and 100: {sorted(set(moving))[:30]}, "
           f"went back: {drops}, time passed shown: {any(s['passed'] for s in samples)}, "
           f"time left shown: {any(s['left'] for s in samples)}, output: {p}, results: {shown}; {brief(samples)}")
    to_dashboard()


@step("progress-batch")
def t_progress_batch():
    name = "Mixed batch (one long video, 9 small photos): the percentage follows the work, not the file count"
    if not PROGRESS:
        skip(33, name, "build without the progress screen that follows the work")
        return
    before = listing(DOWNLOADS)
    compress_files(media("progress-batch"), "a-long.mp4")
    samples = watch_progress()
    shown = wait_results()
    out = new_outputs(before)
    # The video is about 98% of the work. While it encodes, the batch percent
    # must track the video's own percent (by file count it would be ~45 points
    # off: about 5% if the video goes first, about 95% if it goes last)
    mid = [s for s in samples if s["video"] is not None and s["overall"] is not None and 20 <= s["video"] <= 80]
    off = [f"batch {s['overall']}% vs video {s['video']}%" for s in mid if abs(s["overall"] - s["video"]) > 12]
    drops = went_back([s["overall"] for s in samples if s["overall"] is not None])
    photos = (number(shown["Images Compressed"]) or 0) + (number(shown["Files Copied"]) or 0)
    record(33, name,
           len(mid) >= 2 and not off and not drops and "a-long.mp4" in out
           and number(shown["Videos Compressed"]) == 1 and photos == 9,
           f"readings while the video was 20-80% done: {len(mid)}, off by more than 12 points: {off}, "
           f"went back: {drops}, results: {shown}; {brief(samples)}")
    to_dashboard()


@step("settings")
def t_settings():
    before = listing(DOWNLOADS)
    ui.click("Choose Files")
    ui.pick_files(media("settings"), "big-photo.jpg")
    ui.choose(0, "High (social", "U", "Ultra (professional")
    ui.choose(1, "Reduce slightly", "S", "Same as original")
    ui.choose(2, "Super-fast", "F", "Fast (balanced)")
    ui.screenshot("settings")
    start_compression()
    wait_results()
    out = new_outputs(before)
    p1 = check_image(os.path.join(DOWNLOADS, "big-photo.jpg"), 3000, 2000) if "big-photo.jpg" in out else ["missing"]
    p2 = check_video(os.path.join(DOWNLOADS, "big-clip.mp4"), 1920, 1080, crf=24, subme=7) if "big-clip.mp4" in out else ["missing"]
    record(3, "Quality 'Ultra' is used (crf 24)", not [p for p in p2 if "crf" in p], p2)
    record(4, "Size 'Same as original' keeps dimensions; speed 'Fast' uses the medium preset",
           not p1 and not [p for p in p2 if "crf" not in p], f"image {p1}; video {p2}")
    to_dashboard()


@step("trial")
def t_trial():
    # Use up the 5 free runs (earlier steps used some), then the 6th is blocked
    while state["trial_runs"] < 5:
        before = listing(DOWNLOADS)
        compress_files(media("one"), "single.jpg")
        wait_results()
        new_outputs(before)
        to_dashboard()
    ui.click("Choose Files")
    ui.pick_files(media("one"), "single.jpg")
    ui.click("Compress All")  # the 6th run
    blocked = wait_until(lambda: "trial limit" in screen(), 20, every=2)
    ui.screenshot("trial-blocked")
    record(14, "Free: 5 runs (files and folders together), the 6th is blocked", blocked, ui.screen_text()[:400])
    to_dashboard()


@step("license")
def t_license():
    ui.click("Upgrade to Pro")
    t = screen()
    record(24, "Purchase License and Restore License buttons are shown",
           "Purchase License" in t and "Restore License" in t, ui.screen_text()[:400])
    ui.type_key(WRONG_KEY)
    ui.click_confirm("Activate")
    msg = wait_until(lambda: next((m for m in ("Incorrect License Key", "Something went wrong", "revoked")
                                   if m in screen()), None), 40, every=2)
    record(16, "Wrong key shows 'Incorrect License Key' (real Polar)", msg == "Incorrect License Key", msg)
    if not KEY:
        record(17, "Activate a real key", False, "E2E_LICENSE_KEY secret is not set")
        to_dashboard()
        return
    ui.secret = True
    try:
        ui.type_key(KEY)
        ui.click_confirm("Activate")
        shown = wait_until(lambda: next((m for m in ("Manage License", "Incorrect", "Something went wrong", "revoked", "limit")
                                         if m in screen()), None), 60, every=2)
        time.sleep(2)
        ui.read()  # the popup has closed
    finally:
        ui.secret = False
    state["activated"] = shown == "Manage License"
    record(17, "Activate the real key (real Polar)", state["activated"], shown)
    if not state["activated"]:
        to_dashboard()
        return
    # Pro: more than 10 files, and no trial limit
    before = listing(DOWNLOADS)
    compress_files(media("pro"), "pro01.jpg")
    shown = wait_results()
    out = new_outputs(before)
    record(15, "Pro: 12 files at once, after the free trial is used up",
           number(shown["Images Compressed"]) == 12 and len(out) == 12, f"{shown}; {len(out)} outputs")
    to_dashboard()
    # Next day: the license is checked with Polar on start, and stays Pro
    ui.quit()
    ui.shift_clock(25)
    try:
        ui.start()
        time.sleep(15)  # the check runs 5 s after start
        ok = "Manage License" in screen()
        record(18, "Daily check after a restart a day later keeps Pro (real Polar)", ok, ui.screen_text()[:300])
        ui.quit()
        # Offline (Polar and Firestore unreachable) two days later: still Pro
        ui.block_hosts(["api.polar.sh", "sandbox-api.polar.sh", "firestore.googleapis.com"])
        ui.shift_clock(24)
        try:
            ui.start()
            time.sleep(15)
            t = screen()
            record(22, "Offline within 30 days: stays Pro", "Manage License" in t, ui.screen_text()[:300])
            record(27, "Firestore unreachable: app starts and works, no popups",
                   "Choose Files" in t and "No Longer Supported" not in t, ui.screen_text()[:300])
            ui.quit()
        finally:
            ui.unblock_hosts()
            ui.shift_clock(-24)
    finally:
        ui.shift_clock(-25)
    ui.start()


def deactivate():
    to_dashboard()
    ui.secret = True  # the popup shows the owner's name and email
    try:
        ui.click("Manage License")
        ui.click("Deactivate License")
        ui.click_confirm("Deactivate")
        ok = wait_until(lambda: "Upgrade to Pro" in screen(), 40, every=2)
    finally:
        ui.secret = False
    if ok:
        state["activated"] = False
    return ok


@step("deactivate")
def t_deactivate():
    if not state["activated"]:
        return
    ok = deactivate()
    ui.screenshot("deactivated")
    record(19, "Deactivate frees the device (back to Free)", ok, ui.screen_text()[:300])


STEPS = [t_launch, t_free_limit, t_images, t_videos, t_progress_long, t_progress_batch, t_phone, t_folder, t_folder_limit, t_scan_stop,
         t_stop, t_settings, t_trial, t_license, t_deactivate]
only = [s for s in A.only.split(",") if s]

try:
    for fn in STEPS:
        if only and fn.step not in only and fn.step != "launch":
            continue
        log(f"=== {fn.step}")
        try:
            fn()
        except Exception as e:
            record("-", f"step '{fn.step}' crashed", False, f"{e}\n{traceback.format_exc()[-800:]}")
            ui.screenshot(f"error-{fn.step}")
            try:
                to_dashboard()
            except Exception:
                ui.quit()
                ui.start()
finally:
    # Never leave the real key activated
    if state["activated"]:
        try:
            record(19, "Cleanup: deactivate the real key", deactivate())
        except Exception as e:
            record(19, "Cleanup: deactivate the real key", False, e)
    ui.quit()

with open(os.path.join(A.out, "results.json"), "w", encoding="utf-8") as f:
    json.dump(results, f, indent=2, ensure_ascii=False)
summary = os.environ.get("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a", encoding="utf-8") as f:
        ran = [r for r in results if not r.get("skipped")]
        f.write(f"### {'macOS' if IS_MAC else 'Windows'} end-to-end{' / ' + A.shard if A.shard else ''} ({sum(r['ok'] for r in ran)}/{len(ran)} passed)\n\n")
        f.write("| Case | Check | Result |\n|---|---|---|\n")
        for r in results:
            if r.get("skipped"):
                f.write(f"| {r['case']} | {r['name']} | ➖ {r['skipped']} |\n")
                continue
            detail = "" if r["ok"] else " — " + r["detail"].replace("|", "/").replace("\n", " ")[:300]
            f.write(f"| {r['case']} | {r['name']} | {'✅' if r['ok'] else '❌' + detail} |\n")
        f.write("\n")
failed = [r for r in results if not r["ok"]]
ran = [r for r in results if not r.get("skipped")]
log(f"{len(ran) - len(failed)}/{len(ran)} passed")
sys.exit(1 if failed or not ran else 0)
