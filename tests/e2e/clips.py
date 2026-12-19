"""Real test clips for the end-to-end run.

Downloads a few free clips of real footage once, checks them against the
pinned checksums, and makes the variants the tests need (other containers,
phone-style files). The result is kept in the GitHub Actions cache (keyed on
this file), so later runs restore it in seconds and the source site is hit
about once a week at most. Nothing is stored in the repository.

Usage: python clips.py <ffmpeg> <out dir>

Sources (all from https://test-videos.co.uk, which re-hosts them for testing):
  Jellyfish: real underwater camera footage by jell.yfish.us, free to use
  Big Buck Bunny: (c) Blender Foundation, CC BY 3.0, peach.blender.org
The clips have no sound, so a tone is added where a test needs an audio track.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request

ff, out = sys.argv[1], sys.argv[2]
BASE = "https://test-videos.co.uk/vids/"
SOURCES = {
    # name: (path on the site, sha256, size)
    "jelly-h264.mp4": ("jellyfish/mp4/h264/1080/Jellyfish_1080_10s_30MB.mp4",
                       "b23aa16c11d56afd31eeb89d0dafad4be6b51bfae8c8411c0e4e5a3c813d8415", 31458599),
    "jelly-hevc.mp4": ("jellyfish/mp4/h265/1080/Jellyfish_1080_10s_30MB.mp4",
                       "649b3e0b3c78bcadb250296ff8763abf4c5d07aaf739a2641bbf7008599b2095", 31476687),
    "bunny-h264.mp4": ("bigbuckbunny/mp4/h264/1080/Big_Buck_Bunny_1080_10s_30MB.mp4",
                       "5b603ec1db36cc15d5e48ab9ea6e72ffd6a65e325f2bb218e9ed298974b453bc", 30704510),
    "bunny-vp9.webm": ("bigbuckbunny/webm/vp9/1080/Big_Buck_Bunny_1080_10s_30MB.webm",
                       "06e723cfd5e837de1d882250f7ae4d91b6c4f1b9295643bb3fef245abec7f23c", 31507950),
    "bunny-av1.mp4": ("bigbuckbunny/mp4/av1/1080/Big_Buck_Bunny_1080_10s_30MB.mp4",
                      "8896a9a801fce6f30cc28fb9e558cfd9d0ea31934d73ec8b68b9bb1d7d692e13", 31519089),
}


def run(*args):
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", *args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"ffmpeg failed: {' '.join(args)}\n{r.stderr[-800:]}")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


src = os.path.join(out, "src")
os.makedirs(src, exist_ok=True)
for name, (path, digest, size) in SOURCES.items():
    dest = os.path.join(src, name)
    if os.path.exists(dest) and os.path.getsize(dest) == size and sha256(dest) == digest:
        continue
    for attempt in range(3):
        req = urllib.request.Request(BASE + path, headers={"User-Agent": "compresso-e2e"})
        with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)
        if os.path.getsize(dest) == size and sha256(dest) == digest:
            break
        print(f"{name}: checksum mismatch, retrying")
    else:
        raise SystemExit(f"{name}: downloaded file does not match the pinned checksum")
    print(f"{name}: ok ({size / 1e6:.1f} MB)")

S = lambda n: os.path.join(src, n)  # noqa: E731
TONE = ["-f", "lavfi", "-i", "sine=frequency=440:duration=10"]


def make(rel, *args):
    dest = os.path.join(out, rel)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    run(*args, dest)
    print(f"{rel}: {os.path.getsize(dest) / 1e6:.1f} MB")


# --- videos/: one of every container the app accepts, real footage
RATE = ["-b:v", "8M", "-maxrate", "8M", "-bufsize", "16M"]
make("videos/clip.mp4", "-i", S("jelly-h264.mp4"), *TONE, "-map", "0:v", "-map", "1:a",
     "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-shortest")
make("videos/clip.mov", "-i", S("jelly-h264.mp4"), *TONE, "-map", "0:v", "-map", "1:a",
     "-c:v", "copy", "-c:a", "pcm_s16le", "-shortest")  # camera-style: H.264 + PCM
make("videos/clip.avi", "-i", S("jelly-h264.mp4"), *TONE, "-c:v", "mpeg4", "-q:v", "3",
     "-c:a", "pcm_s16le", "-shortest")
make("videos/clip.mkv", "-i", S("bunny-h264.mp4"), *TONE, "-map", "0:v", "-map", "1:a",
     "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-shortest")
make("videos/clip.webm", "-i", S("bunny-vp9.webm"), *TONE, "-map", "0:v", "-map", "1:a",
     "-c:v", "copy", "-c:a", "libopus", "-shortest")
make("videos/clip.mpg", "-i", S("jelly-h264.mp4"), *TONE, "-c:v", "mpeg2video", *RATE,
     "-c:a", "mp2", "-shortest")
make("videos/clip.mpeg", "-i", S("bunny-h264.mp4"), *TONE, "-c:v", "mpeg1video", *RATE,
     "-c:a", "mp2", "-shortest")
shutil.copy(S("bunny-h264.mp4"), os.path.join(out, "videos", "noaudio.mp4"))  # as downloaded
make("videos/odd.mov", "-i", S("jelly-h264.mp4"), *TONE, "-vf", "crop=1279:719",
     "-c:v", "mjpeg", "-q:v", "3", "-c:a", "pcm_s16le", "-shortest")

# --- phone/: what phones and newer cameras record
make("phone/iphone-hevc.mov", "-i", S("jelly-hevc.mp4"), *TONE, "-map", "0:v", "-map", "1:a",
     "-c:v", "copy", "-tag:v", "hvc1", "-c:a", "aac", "-b:a", "256k", "-shortest")
make("phone/portrait.mp4", "-display_rotation", "90", "-i", S("jelly-h264.mp4"), *TONE,
     "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest")  # held upright
make("phone/4k.mp4", "-i", S("jelly-h264.mp4"), *TONE, "-vf", "scale=3840:2160:flags=lanczos",
     "-c:v", "libx264", "-preset", "veryfast", "-b:v", "45M", "-maxrate", "45M", "-bufsize", "90M",
     "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-shortest")
# Variable frame rate, as phones record: frame times drift between 24 and 30 fps
make("phone/vfr.mp4", "-i", S("bunny-h264.mp4"), *TONE,
     "-vf", "setpts='N/(27+3*sin(N/9))/TB'", "-fps_mode", "vfr", "-c:v", "libx264",
     "-preset", "veryfast", "-b:v", "12M", "-c:a", "aac", "-shortest")
shutil.copy(S("bunny-av1.mp4"), os.path.join(out, "phone", "av1.mp4"))  # as downloaded

# --- pieces other folders are made from
make("pieces/waves.mp4", "-i", S("jelly-h264.mp4"), *TONE, "-t", "3", "-vf", "scale=1280:720",
     "-c:v", "libx264", "-preset", "veryfast", "-b:v", "8M", "-c:a", "aac", "-b:a", "320k", "-shortest")
make("pieces/stop.mp4", "-i", S("jelly-h264.mp4"), *TONE, "-c:v", "libx264", "-preset", "veryfast",
     "-b:v", "3M", "-maxrate", "3M", "-bufsize", "6M", "-c:a", "aac", "-shortest")

shutil.rmtree(src)
total = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(out) for f in fs)
print(f"total: {total / 1e6:.0f} MB")
