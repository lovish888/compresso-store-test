"""Puts the package to test in <out>: from package/<kind>/ (encrypted parts,
password = LICENSE_KEY env) if there, otherwise downloaded from <live url>.
Prints 'repo' or 'live'. Usage: python get_package.py <kind> <out> [live url]"""
import glob, hashlib, os, re, sys, urllib.request

kind, out = sys.argv[1], sys.argv[2]
live = sys.argv[3] if len(sys.argv) > 3 else ""
os.makedirs(out, exist_ok=True)
parts = sorted(glob.glob(os.path.join("package", kind, "*.part*")))

if parts:
    key = os.environ.get("LICENSE_KEY", "").strip()
    if not key:
        sys.exit("LICENSE_KEY secret is missing")
    data = b"".join(open(p, "rb").read() for p in parts)
    if data[:8] != b"Salted__":
        sys.exit("Package is not in the expected encrypted format")
    name = re.sub(r"\.enc\.part\d+$", "", os.path.basename(parts[0]))
    path = os.path.join(out, name)
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from cryptography.hazmat.primitives import padding
    except ImportError:  # no wheel for this machine: use the openssl command
        import subprocess, tempfile
        enc = path + ".enc"
        open(enc, "wb").write(data)
        r = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000",
                            "-in", enc, "-out", path, "-pass", "env:PKG_PASS"],
                           env=dict(os.environ, PKG_PASS=key), capture_output=True)
        os.remove(enc)
        if r.returncode != 0:
            sys.exit("Could not decrypt the package (wrong LICENSE_KEY?)")
        plain = open(path, "rb").read()
    else:
        k = hashlib.pbkdf2_hmac("sha256", key.encode(), data[8:16], 200000, 48)
        dec = Cipher(algorithms.AES(k[:32]), modes.CBC(k[32:])).decryptor()
        unpad = padding.PKCS7(128).unpadder()
        try:
            plain = unpad.update(dec.update(data[16:]) + dec.finalize()) + unpad.finalize()
        except ValueError:
            sys.exit("Could not decrypt the package (wrong LICENSE_KEY?)")
        open(path, "wb").write(plain)
    sums = dict(reversed(l.split(None, 1)) for l in open("SHA256SUMS").read().splitlines() if l.strip()) \
        if os.path.exists("SHA256SUMS") else {}
    want = sums.get(name)
    got = hashlib.sha256(plain).hexdigest()
    if want and want != got:
        sys.exit(f"{name}: checksum {got}, expected {want}")
    print(f"{name}: from the repo, decrypted{', checksum OK' if want else ''}", file=sys.stderr)
    print("repo")
else:
    if not live:
        sys.exit(f"No package in package/{kind} and no download URL")
    name = live.rsplit("/", 1)[-1]
    req = urllib.request.Request(live, headers={"User-Agent": "compresso-store-test"})
    with urllib.request.urlopen(req) as r, open(os.path.join(out, name), "wb") as f:
        f.write(r.read())
    print(f"{name}: downloaded from {live}", file=sys.stderr)
    print("live")
