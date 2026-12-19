"""Activates and then deactivates a Pro license in the installed app.
The key comes from the LICENSE_KEY env var and is never printed or screenshotted.
Usage: python license_test.py <app alias exe>"""
import os, subprocess, sys, time
from pywinauto import Desktop

app = sys.argv[1]
KEY = os.environ["LICENSE_KEY"]
ok_all = True


def redact(s):
    return str(s).replace(KEY, "***")[:400]


def check(name, ok, detail=""):
    global ok_all
    ok_all &= bool(ok)
    print(("PASS" if ok else "FAIL"), name, "" if ok else redact(detail), flush=True)


def wait_until(fn, timeout, every=1.0):
    end = time.time() + timeout
    while True:
        v = fn()
        if v or time.time() > end:
            return v
        time.sleep(every)


def texts(win):
    out = []
    try:
        for e in win.descendants():
            try:
                if e.window_text():
                    out.append((e.window_text(), e))
            except Exception:
                pass
    except Exception:
        pass
    return out


def find(win, label, kind=None):
    hits = [e for t, e in texts(win) if t.strip().lower() == label.lower()
            and (kind is None or e.element_info.control_type == kind)]
    return hits[0] if hits else None


def click(win, label):
    e = wait_until(lambda: find(win, label, "Button"), 30)
    if e:
        e.click_input()
    return e


def has(win, label):
    return find(win, label) is not None


subprocess.Popen([app])
win = wait_until(lambda: (Desktop(backend="uia").windows(title="Compresso") or [None])[0], 60)
if not win:
    check("App window opens", False)
    sys.exit(1)
win.maximize()
wait_until(lambda: has(win, "Upgrade to Pro"), 60, every=2)
time.sleep(5)

activated = False
try:
    check("Opens 'Upgrade to Pro'", click(win, "Upgrade to Pro"))
    box = wait_until(lambda: [e for _, e in texts(win) if e.element_info.control_type == "Edit"], 30)
    check("License key field shows", box)
    if box:
        box[0].set_edit_text(KEY)
        click(win, "Activate")
        activated = bool(wait_until(lambda: has(win, "Manage License"), 60, every=2))
        check("License activates (Pro)", activated, "no 'Manage License' button")
finally:
    if activated:
        click(win, "Manage License")
        click(win, "Deactivate License")
        time.sleep(1)
        btns = [e for t, e in texts(win) if t.strip() == "Deactivate" and e.element_info.control_type == "Button"]
        if btns:
            btns[-1].click_input()
        check("License deactivates", wait_until(lambda: has(win, "Upgrade to Pro"), 60, every=2))
    subprocess.run(["taskkill", "/IM", "app.exe"], capture_output=True)

sys.exit(0 if ok_all else 1)
