"""Makes the test media for the end-to-end run, with the app's own bundled
ffmpeg. Each folder is what one test run selects.
Videos are real footage: they are copied from the clip set that clips.py
makes (kept in the GitHub Actions cache). Images and the scan/limit folders
are generated.
Usage: python media.py <ffmpeg> <root> <mac|windows> <clips dir> [group,group,...]
With groups, only those folders are made (each end-to-end shard makes
just what it uses); without, all of them."""
import os
import random
import shutil
import subprocess
import sys

ff, root, platform, clips = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
GROUPS = [g for g in (sys.argv[5] if len(sys.argv) > 5 else "").split(",") if g]
random.seed(7)


def want(group):
    return not GROUPS or group in GROUPS


def run(*args):
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", *args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"ffmpeg failed: {' '.join(args)}\n{r.stderr[-800:]}")


def folder(*parts):
    p = os.path.join(root, *parts)
    os.makedirs(p, exist_ok=True)
    return p


def image(path, w, h, noise=True, q=1):
    src = f"nullsrc=s={w}x{h},geq=random(1)*255:128:128" if noise else f"testsrc2=s={w}x{h}"
    if path.endswith(".png") or path.endswith(".webp"):
        extra = ["-lossless", "1"] if path.endswith(".webp") else []
        run("-f", "lavfi", "-i", src, "-frames:v", "1", *extra, path)
    else:
        run("-f", "lavfi", "-i", src, "-frames:v", "1", "-q:v", str(q), path)


def junk(path, size):
    with open(path, "wb") as f:
        f.write(random.randbytes(size))


VIDEO = "testsrc2=duration={d}:size={w}x{h}:rate=30,noise=alls=6:allf=t"
AUDIO = "sine=frequency=440:duration={d}"


def video(path, vcodec, acodec=None, d=4, w=1920, h=1080):
    args = ["-f", "lavfi", "-i", VIDEO.format(d=d, w=w, h=h)]
    if acodec:
        args += ["-f", "lavfi", "-i", AUDIO.format(d=d)]
    args += vcodec
    args += acodec if acodec else ["-an"]
    args += ["-shortest", path]
    run(*args)


shutil.rmtree(root, ignore_errors=True)
os.makedirs(root)

# --- 11 images: more than the free plan allows at once
if want("free-limit"):
    lim = folder("free-limit")
    image(os.path.join(lim, "base.jpg"), 1200, 900)
    for i in range(1, 11):
        shutil.copy(os.path.join(lim, "base.jpg"), os.path.join(lim, f"img{i:02}.jpg"))

# --- Run 1: every image format, small/empty/broken files, odd names
if want("images"):
    imgs = folder("images")
    image(os.path.join(imgs, "photo.jpg"), 3000, 2000)
    image(os.path.join(imgs, "pic.jpeg"), 2000, 1500)
    image(os.path.join(imgs, "noise.png"), 3000, 2000)
    image(os.path.join(imgs, "art.webp"), 2400, 1600)
    image(os.path.join(imgs, "My Photo é (copy).jpg"), 1600, 1200)
    image(os.path.join(imgs, "a-very-long-file-name-" + "x" * 90 + ".jpg"), 1000, 800)
    image(os.path.join(imgs, "tiny.jpg"), 320, 240, noise=False, q=5)  # < 200 KB: copied
    open(os.path.join(imgs, "empty.png"), "wb").close()  # 0 bytes: copied
    junk(os.path.join(imgs, "broken.jpg"), 300 * 1024)  # not an image: fails
    with open(os.path.join(imgs, "notes.txt"), "w") as f:  # unsupported: ignored
        f.write("not media\n")
    if platform == "mac":
        r = subprocess.run(["sips", "-s", "format", "heic", os.path.join(imgs, "photo.jpg"),
                            "--out", os.path.join(imgs, "phone.heic")], capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit("sips could not make a HEIC file: " + r.stderr)

# --- Run 2: every video format, no audio, odd size, broken file
if want("videos"):
    vids = folder("videos")
    # Real footage in every container the app accepts (see clips.py)
    for f in os.listdir(os.path.join(clips, "videos")):
        shutil.copy(os.path.join(clips, "videos", f), os.path.join(vids, f))
    junk(os.path.join(vids, "broken.mp4"), 1024 * 1024)

# --- Run 2b: what phones record: HEVC .mov, portrait (rotated), 4K, variable frame rate, AV1
if want("phone"):
    ph = folder("phone")
    for f in os.listdir(os.path.join(clips, "phone")):
        shutil.copy(os.path.join(clips, "phone", f), os.path.join(ph, f))

# --- Run 3: a folder with subfolders, a name clash and a long path
if want("album"):
    album = folder("album")
    image(os.path.join(album, "cover.png"), 1600, 1200)
    with open(os.path.join(album, "notes.txt"), "w") as f:
        f.write("not media\n")
    sub = folder("album", "trip")
    image(os.path.join(sub, "beach.jpg"), 2000, 1500)
    image(os.path.join(sub, "beach.png"), 1400, 1000)  # also becomes beach.jpg
    deep = folder("album", "trip", "day two")
    shutil.copy(os.path.join(clips, "pieces", "waves.mp4"), os.path.join(deep, "waves.mp4"))
    longdir = folder("album", "a-long-folder-name-" + "y" * 40, "another-long-folder-name-" + "z" * 40)
    image(os.path.join(longdir, "deep-photo-" + "w" * 40 + ".jpg"), 1400, 1000)

# --- Folder over the free 1 GB limit (sparse file, nothing is compressed)
if want("huge"):
    huge = folder("huge")
    with open(os.path.join(huge, "big.mp4"), "wb") as f:
        f.truncate(1100 * 1024 * 1024)

# --- Folder to stop mid-scan: many small videos (enough that the scan takes a while)
if want("many"):
    scan = folder("many")
    small = os.path.join(scan, "v0000.mp4")
    video(small, ["-c:v", "libx264", "-crf", "35", "-preset", "ultrafast"], d=1, w=320, h=240)
    for i in range(1, 4000):
        d = folder("many", f"part{i // 200}")
        shutil.copy(small, os.path.join(d, f"v{i:04}.mp4"))

# --- Run 4: long videos to stop mid-way
if want("stop"):
    stop = folder("stop")
    # 5 minutes long, so the app is still busy when Stop is clicked: a 10 s
    # real clip repeated 30 times without re-encoding
    run("-stream_loop", "29", "-i", os.path.join(clips, "pieces", "stop.mp4"), "-c", "copy",
        os.path.join(stop, "long1.mp4"))
    for i in (2, 3):
        shutil.copy(os.path.join(stop, "long1.mp4"), os.path.join(stop, f"long{i}.mp4"))

# --- Progress screen: a 2-minute real clip (the 10 s piece 12 times, no
# re-encoding) alone, then with 9 small photos (the free plan's 10 files)
if want("progress"):
    pg = folder("progress")
    run("-stream_loop", "11", "-i", os.path.join(clips, "pieces", "stop.mp4"), "-c", "copy",
        os.path.join(pg, "long.mp4"))
    batch = folder("progress-batch")
    shutil.copy(os.path.join(pg, "long.mp4"), os.path.join(batch, "a-long.mp4"))
    for i in range(1, 10):
        image(os.path.join(batch, f"photo{i}.jpg"), 1600, 1200)

# --- Run 5: other quality / size / speed choices
if want("settings"):
    st = folder("settings")
    image(os.path.join(st, "big-photo.jpg"), 3000, 2000)
    shutil.copy(os.path.join(clips, "videos", "clip.mp4"), os.path.join(st, "big-clip.mp4"))

# --- Extra free runs (to reach the trial limit) and the blocked 6th run
if want("one"):
    one = folder("one")
    image(os.path.join(one, "single.jpg"), 1600, 1200)

# --- Pro: more files than the free plan allows
if want("pro"):
    pro = folder("pro")
    image(os.path.join(pro, "p.jpg"), 1200, 900)
    for i in range(1, 13):
        shutil.copy(os.path.join(pro, "p.jpg"), os.path.join(pro, f"pro{i:02}.jpg"))
    os.remove(os.path.join(pro, "p.jpg"))

for dirpath, _, files in os.walk(root):
    if "many" in dirpath:
        continue
    for f in sorted(files):
        print(f"{os.path.getsize(os.path.join(dirpath, f)):>12}  {os.path.relpath(os.path.join(dirpath, f), root)}")
if want("many"):
    print("many/: 4000 small videos")
