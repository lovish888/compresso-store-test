"""Drives the installed Compresso Store package like a user: launch, choose one
video, compress it, check the output. Windows only (pywinauto).
Usage: python ui_test.py <app alias exe> <clip> <mediainfo.exe> <ffmpeg.exe> <screenshot dir>"""
import json, os, re, subprocess, sys, time
from pywinauto import Desktop, keyboard
from PIL import ImageGrab

app, clip, mediainfo, ffmpeg, shots = sys.argv[1:6]
os.makedirs(shots, exist_ok=True)
OUTDIR = os.path.join(os.path.expanduser("~"), "Downloads", "Compresso")
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), str(detail)[:600]))
    print(("PASS" if ok else "FAIL"), name, "" if ok else detail, flush=True)


def wait_until(fn, timeout, every=1.0):
    end = time.time() + timeout
    while True:
        v = fn()
        if v or time.time() > end:
            return v
        time.sleep(every)


def shot(name):
    ImageGrab.grab().save(os.path.join(shots, name + ".png"))


def elements(root):
    try:
        return root.descendants()
    except Exception:
        return []


def texts(win):
    out = []
    for e in elements(win):
        try:
            if e.window_text():
                out.append((e.window_text(), e))
        except Exception:
            pass
    return out


def find(win, label):
    hits = [e for t, e in texts(win) if t.strip().lower() == label.lower()]
    buttons = [e for e in hits if e.element_info.control_type == "Button"]
    return (buttons or hits or [None])[0]


def screen(win):
    return " | ".join(t for t, _ in texts(win))


# 1. Launch through the package's execution alias (gives it package identity)
subprocess.Popen([app])
win = wait_until(lambda: (Desktop(backend="uia").windows(title="Compresso") or [None])[0], 60)
check("App window opens", win is not None)
if not win:
    shot("no-window")
    sys.exit(1)
time.sleep(4)
try:
    win.maximize()
    win.set_focus()
except Exception as e:
    print("focus:", e)
ready = wait_until(lambda: "Choose Files" in screen(win), 60, every=2)
shot("1-launched")
check("App UI loads (WebView2 content shows 'Choose Files')", ready, screen(win)[:600])
time.sleep(5)  # version popups appear a few seconds after start
check("No update prompt (Store build)", "Update Available" not in screen(win), screen(win)[:400])
if not ready:
    sys.exit(1)

# 2. Choose the clip in the native file dialog
before = set(os.listdir(OUTDIR)) if os.path.isdir(OUTDIR) else set()
find(win, "Choose Files").click_input()
dlg = wait_until(lambda: next(iter(win.children(control_type="Window")), None), 20, every=0.5)
check("File dialog opens", dlg is not None)
time.sleep(1.5)
boxes = [e for e in elements(dlg) if e.element_info.control_type == "Edit"
         and e.element_info.automation_id in ("1148", "1152")] or \
        [e for e in elements(dlg) if e.element_info.control_type == "Edit"]
boxes[-1].iface_value.SetValue(clip)
boxes[-1].set_focus()
time.sleep(0.5)
ok_btn = [e for e in elements(dlg) if e.element_info.automation_id == "1" and e.element_info.control_type == "Button"]
ok_btn[0].click_input()
time.sleep(3)
shot("2-file-chosen")

# 3. Compress it
btn = wait_until(lambda: find(win, "Compress All"), 20)
check("Clip listed, 'Compress All' shown", btn is not None, screen(win)[:600])
btn.click_input()
done = wait_until(lambda: any(k in screen(win) for k in ("Space Saved", "trial limit")), 300, every=3)
shot("3-results")
check("Compression finishes (results screen)", done and "trial limit" not in screen(win), screen(win)[:600])

# 4. Check the output file
new = [f for f in (os.listdir(OUTDIR) if os.path.isdir(OUTDIR) else []) if f not in before]
check("Compressed file written to Downloads\\Compresso", new, new)
if new:
    out = os.path.join(OUTDIR, new[0])
    info = {t["@type"]: t for t in json.loads(subprocess.run([mediainfo, "--Output=JSON", out],
            capture_output=True, text=True).stdout)["media"]["track"]}
    v = info.get("Video", {})
    size_in, size_out = os.path.getsize(clip), os.path.getsize(out)
    check(f"Output is H.264, 1280x720 and smaller ({size_in} -> {size_out} bytes)",
          v.get("Format") == "AVC" and v.get("Width") == "1280" and v.get("Height") == "720" and size_out < size_in,
          {k: v.get(k) for k in ("Format", "Width", "Height")})
    r = subprocess.run([ffmpeg, "-v", "error", "-i", out, "-f", "null", "-"], capture_output=True, text=True)
    check("Output decodes cleanly", r.returncode == 0 and not r.stderr.strip(), r.stderr[:300])

subprocess.run(["taskkill", "/IM", "app.exe"], capture_output=True)
with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a", encoding="utf-8") as f:
    f.write("| Check | Result |\n|---|---|\n")
    for name, ok, _ in results:
        f.write(f"| {name} | {'✅' if ok else '❌'} |\n")
sys.exit(0 if all(ok for _, ok, _ in results) else 1)
