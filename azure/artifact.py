#!/usr/bin/env python3
"""Exact-SHA source artifact: signed, encrypted delivery to an external verification plane.

pack   (trusted side, where the repository is readable):
    artifact.py pack <repo> <40-hex sha> <recipient_pub_b64> <signing_key.pem> <outdir> [--ttl-min 240] [--base <40-hex>]
    -> outdir/artifact.ct  (AES-256-GCM ciphertext of an xz tar of a minimal git checkout of exactly <sha>, with history
       back to <base> (default: first parent) and refs trusted/main = origin/main = <base>, the context CI measures a head in)
       outdir/manifest.json, outdir/manifest.sig (Ed25519 over the canonical manifest bytes)
unpack (trusted receiver, before any candidate code runs; the recipient private key never leaves the receiver):
    artifact.py unpack <indir> <expected sha> <signer_pub_b64> <recipient_key.pem> <dest_dir>
    Refuses: bad signature, other signer, expired or future manifest, other sha, ciphertext hash mismatch, AEAD failure
    (manifest is the AAD, so any manifest change breaks decryption too), compressed/tar hash mismatch, tar commit id != sha,
    absolute or '..' paths, links pointing outside the tree, device files, HEAD/tree/base refs that differ from the signed
    manifest, a base that is not an ancestor of HEAD, a dirty worktree, broken git objects. Exit code 0 only when every check passed.
keygen-recipient <out.pem>  /  keygen-signer <out.pem>   print only the PUBLIC key (base64, raw 32 bytes).
Standard library + `cryptography`. No credential is embedded in the artifact; the receiver needs none to verify it."""
import base64, hashlib, io, json, lzma, os, subprocess, sys, tarfile, time
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

V = "wae-train-artifact/3"   # v3: minimal git checkout of exactly <sha> plus its signed base (trusted/main), as CI sees a PR head
b64 = lambda b: base64.b64encode(b).decode()
ub64 = lambda s: base64.b64decode(s, validate=True)
sha256 = lambda b: hashlib.sha256(b).hexdigest()
canon = lambda m: json.dumps(m, sort_keys=True, separators=(",", ":")).encode()
RAW = dict(encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)

class Refused(Exception): pass

def _pem_priv(k):
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
def _load_priv(path):
    return serialization.load_pem_private_key(open(path, "rb").read(), None)
def keygen(kind, out):
    k = X25519PrivateKey.generate() if kind == "recipient" else Ed25519PrivateKey.generate()
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f: f.write(_pem_priv(k))
    return b64(k.public_key().public_bytes(**RAW))

def _kdf(shared, eph_pub, rcp_pub):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=eph_pub + rcp_pub, info=V.encode()).derive(shared)

HEX = lambda x: isinstance(x, str) and len(x) == 40 and all(c in "0123456789abcdef" for c in x)

def pack(repo, sha, rcp_pub_b64, signing_key, outdir, ttl_min=240, now=None, base=None):
    if not HEX(sha): raise Refused("sha must be 40 lowercase hex")
    gr = lambda *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True)
    if gr("cat-file", "-t", sha).stdout.strip() != "commit": raise Refused(f"{sha} is not a commit in {repo}")
    tree = gr("rev-parse", f"{sha}^{{tree}}").stdout.strip()
    if base is None: base = gr("rev-parse", "--verify", "-q", f"{sha}^1").stdout.strip()
    if not HEX(base): raise Refused("base must be 40 lowercase hex (a root commit needs an explicit base)")
    if base == sha or gr("merge-base", "--is-ancestor", base, sha).returncode != 0: raise Refused("base is not a proper ancestor of sha")
    tar = _checkout_tar(repo, sha, base)
    xz = lzma.compress(tar, preset=9 | lzma.PRESET_EXTREME)
    rcp_pub = ub64(rcp_pub_b64); eph = X25519PrivateKey.generate(); eph_pub = eph.public_key().public_bytes(**RAW)
    key = _kdf(eph.exchange(X25519PublicKey.from_public_bytes(rcp_pub)), eph_pub, rcp_pub); nonce = os.urandom(12)
    signer = _load_priv(signing_key); now = int(now or time.time())
    m = dict(v=V, sha=sha, tree=tree, base=base, tar_sha256=sha256(tar), tar_bytes=len(tar), xz_sha256=sha256(xz), xz_bytes=len(xz),
             recipient=b64(rcp_pub), eph=b64(eph_pub), nonce=b64(nonce), signer=b64(signer.public_key().public_bytes(**RAW)),
             created=now, expires=now + 60 * int(ttl_min))
    ct = AESGCM(key).encrypt(nonce, xz, canon(m))           # manifest (without ct hash) is the AAD
    m2 = dict(m, ct_sha256=sha256(ct), ct_bytes=len(ct))
    os.makedirs(outdir, exist_ok=True)
    open(os.path.join(outdir, "artifact.ct"), "wb").write(ct)
    open(os.path.join(outdir, "manifest.json"), "wb").write(canon(m2))
    open(os.path.join(outdir, "manifest.sig"), "w").write(b64(signer.sign(canon(m2))))
    return m2

def _checkout_tar(repo, sha, base):
    """tar of a fresh repository holding <sha> and its history back to <base> (shallow below <base>), <sha> checked out,
    refs/remotes/trusted/main = refs/remotes/origin/main = <base> (what the Cloudflare plane fetches for a PR head) and
    refs/heads/main = <sha>. Deterministic metadata; no remote URL, no credential, no hooks."""
    import tempfile
    d = tempfile.mkdtemp(); w = os.path.join(d, "src")
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null", GIT_TERMINAL_PROMPT="0")
    run = lambda *a: subprocess.run(["git", "-C", w, *a], capture_output=True, check=True, env=env)
    n = int(subprocess.run(["git", "-C", repo, "rev-list", "--count", f"{base}..{sha}"], capture_output=True, text=True, check=True).stdout)
    os.makedirs(w); run("init", "-q"); run("fetch", "-q", "--depth", str(n + 1), os.path.abspath(repo), sha); run("checkout", "-q", "--detach", sha)
    run("update-ref", "refs/remotes/trusted/main", base); run("update-ref", "refs/remotes/origin/main", base); run("update-ref", "refs/heads/main", sha)
    for h in os.listdir(os.path.join(w, ".git", "hooks")): os.remove(os.path.join(w, ".git", "hooks", h))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        def norm(ti): ti.uid = ti.gid = 0; ti.uname = ti.gname = ""; ti.mtime = 0; return ti
        for root, dirs, files in os.walk(w):
            dirs.sort(); files.sort()
            for name in dirs + files:
                full = os.path.join(root, name); tf.add(full, arcname=os.path.relpath(full, w), recursive=False, filter=norm)
    return buf.getvalue()

def _safe_members(tf, dest):
    root = os.path.realpath(dest)
    for ti in tf.getmembers():
        p = os.path.realpath(os.path.join(root, ti.name))
        if ti.name.startswith("/") or ".." in ti.name.split("/") or not (p == root or p.startswith(root + os.sep)):
            raise Refused(f"unsafe path in archive: {ti.name!r}")
        if ti.isdev() or ti.isfifo(): raise Refused(f"device/fifo in archive: {ti.name!r}")
        if ti.issym() or ti.islnk():
            t = os.path.realpath(os.path.join(os.path.dirname(p), ti.linkname)) if ti.issym() else os.path.realpath(os.path.join(root, ti.linkname))
            if not (t == root or t.startswith(root + os.sep)): raise Refused(f"link escapes tree: {ti.name!r} -> {ti.linkname!r}")
    return tf.getmembers()

def unpack(indir, expected_sha, signer_pub_b64, recipient_key, dest, now=None):
    raw = open(os.path.join(indir, "manifest.json"), "rb").read(); m = json.loads(raw)
    if canon(m) != raw: raise Refused("manifest is not in canonical form")
    try: Ed25519PublicKey.from_public_bytes(ub64(signer_pub_b64)).verify(ub64(open(os.path.join(indir, "manifest.sig")).read().strip()), raw)
    except Exception: raise Refused("bad signature or wrong signer")
    if m.get("v") != V: raise Refused("unknown artifact version")
    if m.get("signer") != signer_pub_b64: raise Refused("manifest names another signer")
    now = int(now or time.time())
    if not (m["created"] - 300 <= now <= m["expires"]): raise Refused("manifest expired or not yet valid")
    if m["sha"] != expected_sha: raise Refused(f"artifact is for {m['sha']}, expected {expected_sha}")
    rk = _load_priv(recipient_key); rcp_pub = rk.public_key().public_bytes(**RAW)
    if m["recipient"] != b64(rcp_pub): raise Refused("artifact is encrypted to another recipient")
    ct = open(os.path.join(indir, "artifact.ct"), "rb").read()
    if sha256(ct) != m["ct_sha256"] or len(ct) != m["ct_bytes"]: raise Refused("ciphertext hash mismatch")
    aad = canon({k: v for k, v in m.items() if k not in ("ct_sha256", "ct_bytes")})
    key = _kdf(rk.exchange(X25519PublicKey.from_public_bytes(ub64(m["eph"]))), ub64(m["eph"]), rcp_pub)
    try: xz = AESGCM(key).decrypt(ub64(m["nonce"]), ct, aad)
    except Exception: raise Refused("decryption failed (tampered ciphertext or manifest)")
    if sha256(xz) != m["xz_sha256"]: raise Refused("compressed hash mismatch")
    tar = lzma.decompress(xz)
    if sha256(tar) != m["tar_sha256"] or len(tar) != m["tar_bytes"]: raise Refused("tar hash mismatch")
    os.makedirs(dest, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        members = _safe_members(tf, dest)
        tf.extractall(dest, members=members, filter="data" if hasattr(tarfile, "data_filter") else None)
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    g = lambda *a: subprocess.run(["git", "-c", f"safe.directory={os.path.abspath(dest)}", "-C", dest, *a], capture_output=True, text=True, env=env)
    head = g("rev-parse", "HEAD").stdout.strip(); tree = g("rev-parse", "HEAD^{tree}").stdout.strip()
    dirty = g("status", "--porcelain", "--untracked-files=all").stdout.strip()
    if head != expected_sha: raise Refused(f"checkout HEAD {head!r} != {expected_sha}")
    if tree != m["tree"]: raise Refused("checkout tree differs from the signed tree")
    if dirty: raise Refused("worktree differs from the commit")
    if g("fsck", "--connectivity-only", "--no-dangling").returncode != 0: raise Refused("git object check failed")
    base = m.get("base")
    if not HEX(base): raise Refused("manifest has no valid base")
    for ref in ("refs/remotes/trusted/main", "refs/remotes/origin/main"):
        if g("rev-parse", "--verify", "-q", ref).stdout.strip() != base: raise Refused(f"{ref} differs from the signed base")
    if g("merge-base", "--is-ancestor", base, "HEAD").returncode != 0: raise Refused("signed base is not an ancestor of HEAD")
    return m

def main(a):
    try:
        if a[0] in ("keygen-recipient", "keygen-signer"): print(keygen(a[0].split("-")[1], a[1])); return 0
        if a[0] == "pack":
            ttl = int(a[a.index("--ttl-min") + 1]) if "--ttl-min" in a else 240
            base = a[a.index("--base") + 1] if "--base" in a else None
            m = pack(a[1], a[2], a[3], a[4], a[5], ttl, base=base); print(json.dumps({k: m[k] for k in ("sha", "base", "tree", "xz_bytes", "ct_bytes", "ct_sha256", "expires")})); return 0
        if a[0] == "unpack":
            m = unpack(a[1], a[2], a[3], a[4], a[5]); print(json.dumps({"verified": True, "sha": m["sha"], "base": m["base"], "tree": m["tree"]})); return 0
    except Refused as e:
        print(json.dumps({"verified": False, "refused": str(e)})); return 3
    print(__doc__); return 2

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
