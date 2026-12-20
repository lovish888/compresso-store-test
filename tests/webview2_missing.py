"""Case W1: with no usable WebView2 runtime, the app explains it and offers
Microsoft's download (instead of not opening). The runtime is hidden with
WEBVIEW2_BROWSER_EXECUTABLE_FOLDER pointing at an empty folder.
Usage: python webview2_missing.py <app exe or alias>"""
import os, subprocess, sys, time
from pywinauto import Desktop

empty = os.path.join(os.environ.get("RUNNER_TEMP", "."), "no-webview2")
os.makedirs(empty, exist_ok=True)
env = dict(os.environ, WEBVIEW2_BROWSER_EXECUTABLE_FOLDER=empty)

# Evidence: what the WebView2 loader itself answers, with and without the override
loader = os.path.join(os.environ.get("APP_DIR", ""), "WebView2Loader.dll")
if os.path.exists(loader):
    import ctypes, shutil
    copy = os.path.join(os.environ.get("RUNNER_TEMP", "."), "WebView2Loader.dll")
    shutil.copy(loader, copy)
    try:
        dll = ctypes.WinDLL(copy)
    except OSError as e:  # e.g. an Arm64 Python can't load the x64 loader
        print("loader check skipped:", e)
        dll = None
    for label, value in ((("normal", None), ("override", empty)) if dll else ()):
        if value:
            os.environ["WEBVIEW2_BROWSER_EXECUTABLE_FOLDER"] = value
        out = ctypes.c_wchar_p()
        hr = dll.GetAvailableCoreWebView2BrowserVersionString(None, ctypes.byref(out))
        print(f"loader ({label}): hr=0x{hr & 0xffffffff:08x} version={out.value!r}")
    os.environ.pop("WEBVIEW2_BROWSER_EXECUTABLE_FOLDER", None)
subprocess.Popen([sys.argv[1]], env=env)

found, text = None, ""
end = time.time() + 45
while time.time() < end and not found:
    # The message box is a task dialog: its text is only visible to UI Automation
    for w in Desktop(backend="uia").windows(title="Compresso"):
        try:
            t = " ".join([w.window_text()] + [c.window_text() for c in w.descendants()])
        except Exception:
            continue
        if "WebView2" in t:
            found, text = w, t
            break
    time.sleep(1)

for w in Desktop(backend="uia").windows(title="Compresso"):
    try:
        print("window:", w.class_name(), [c.window_text() for c in w.descendants() if c.window_text()][:12])
    except Exception as e:
        print("window:", e)
try:
    from PIL import ImageGrab
    os.makedirs("out", exist_ok=True)
    ImageGrab.grab().save(os.path.join("out", "w1-webview2-missing.png"))
except Exception as e:
    print("screenshot:", e)
ok = found is not None and "Microsoft" in text
print(("PASS" if ok else "FAIL"), "W1 Missing WebView2: the app explains it and offers the download",
      "" if ok else f"(dialog not found; windows: {[w.window_text() for w in Desktop(backend='win32').windows()][:15]})")
if found:
    try:
        [c for c in found.descendants(control_type="Button") if c.window_text().replace("&", "") == "No"][0].click_input()
    except Exception:
        found.close()
time.sleep(2)
subprocess.run(["taskkill", "/IM", "app.exe", "/F"], capture_output=True)
summary = os.environ.get("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a", encoding="utf-8") as f:
        f.write(f"| W1 | Missing WebView2: explains it, offers Microsoft's download | {'✅' if ok else '❌'} |\n")
sys.exit(0 if ok else 1)
