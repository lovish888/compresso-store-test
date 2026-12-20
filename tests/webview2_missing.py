"""Case W1: with no usable WebView2 runtime, the app explains it and offers
Microsoft's download (instead of not opening). The runtime is hidden with
WEBVIEW2_BROWSER_EXECUTABLE_FOLDER pointing at an empty folder.
Usage: python webview2_missing.py <app exe or alias>"""
import os, subprocess, sys, time
from pywinauto import Desktop

empty = os.path.join(os.environ.get("RUNNER_TEMP", "."), "no-webview2")
os.makedirs(empty, exist_ok=True)
env = dict(os.environ, WEBVIEW2_BROWSER_EXECUTABLE_FOLDER=empty)
subprocess.Popen([sys.argv[1]], env=env)

found, text = None, ""
end = time.time() + 45
while time.time() < end and not found:
    for w in Desktop(backend="win32").windows(title="Compresso"):
        t = " ".join(c.window_text() for c in w.descendants())
        if "WebView2" in t:
            found, text = w, t
            break
    time.sleep(1)

ok = found is not None and "Microsoft" in text
print(("PASS" if ok else "FAIL"), "W1 Missing WebView2: the app explains it and offers the download",
      "" if ok else f"(dialog not found; windows: {[w.window_text() for w in Desktop(backend='win32').windows()][:15]})")
if found:
    try:
        found.child_window(title="&No", class_name="Button").click()
    except Exception:
        found.close()
time.sleep(2)
subprocess.run(["taskkill", "/IM", "app.exe", "/F"], capture_output=True)
summary = os.environ.get("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a", encoding="utf-8") as f:
        f.write(f"| W1 | Missing WebView2: explains it, offers Microsoft's download | {'✅' if ok else '❌'} |\n")
sys.exit(0 if ok else 1)
