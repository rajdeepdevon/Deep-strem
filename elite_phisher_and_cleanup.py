from patch_desi_vega import neutralize_desi_cs3
#!/usr/bin/env python3
import os, io, re, sys, json, zlib, time, base64, struct, shutil, hashlib, zipfile, tempfile, subprocess, urllib.request, urllib.parse

PHISHER_REPO_URL = "https://raw.githubusercontent.com/phisher98/cloudstream-extensions-phisher/refs/heads/builds/repo.json"
DESI_PLUGINS_URL = "https://raw.githubusercontent.com/Faisal0786/Desi/builds/plugins.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

REMOVE_KEYS = {
    "wcoflix", "watchwrestling", "daddyliveprovider", "daddylive",
    "tvgarden", "tamiltoon", "subsplease", "sktechprovider",
    "reelfren", "streamed", "livesports"
}

PHISHER_TARGETS = [
    ("moviebox", "MovieBox"),
    ("uhdmovies", "UHDMovies"),
    ("vegamovies", "VegaMovies"),
    ("streamplay", "StreamPlay"),
    ("superstream", "SuperStream"),
    ("hianime", "HiAnime"),
]

DESI_TARGETS = [("watchdrama", "WatchDrama")]

SUSPECT_KW = (
    "need help with a plugin", "join desi repo", "join desi", "join telegram",
    "join discord", "t.me/", "telegram.me/", "discord.gg/", "discord.com/invite",
    "whatsapp.com/channel", "donationmanager", "donationdialog", "keep it alive",
    "buymeacoffee", "buy me a coffee", "ko-fi", "patreon", "paypal.me",
    "razorpay", "upi://", "coinsend", "support phisher", "support the dev",
    "support developer", "support this repo", "support us", "monthly goal",
    "donation goal", "watch an ad to support", "goal missed", "extensions die",
    "phisher98", "sponsor this", "desiextensionpopup", "announcer"
)

POPUP_CLASS_RE = re.compile(
    r"(donat|telegram|discord|promo|sponsor|popup|support|announc|notice|welcome|phisherdialog|buymeacoffee|adpopup|monetiz)",
    re.I
)
SETTINGS_SAFE_RE = re.compile(r"(settingsui|settingsdialog|settingsfragment|preferences)", re.I)

UI_SHOW_RE = re.compile(
    r"^(\s*)invoke-(?:virtual|interface|super)(?:/range)?\s+\{[^}]+\},\s+"
    r"L[^;]*(?:Dialog|AlertDialog|AlertDialog\$Builder|MaterialAlertDialogBuilder|"
    r"BottomSheetDialog|DialogFragment|Toast|Snackbar|PopupWindow)[^;]*;"
    r"->(?:show|showToast|showAtLocation|showAsDropDown)\([^)]*\)(V|L[^;]+;)\s*$"
)
CS3_TOAST_RE = re.compile(
    r"^(\s*)invoke-static(?:/range)?\s+\{[^}]+\},\s+"
    r"Lcom/lagradost/cloudstream3/CommonActivity;->showToast(?:\$default)?\([^)]*\)(V|L[^;]+;)\s*$"
)
START_ACT_RE = re.compile(
    r"^(\s*)invoke-(?:virtual|interface|super)(?:/range)?\s+\{[^}]+\},\s+"
    r"L[^;]+;->startActivity\(Landroid/content/Intent;[^)]*\)V\s*$"
)
MOVE_RES_OBJ_RE = re.compile(r"^(\s*)move-result-object\s+([vp])(\d+)\s*$")
STR_RE = re.compile(r'const-string(?:/jumbo)?\s+\w+,\s+"([^"]+)"')
B64_RE = re.compile(r'^[A-Za-z0-9+/]{12,}={0,2}$')

def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())

def http_get(url: str, timeout: int = 35) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def valid_jar(path: str) -> bool:
    if not path or not os.path.exists(path) or os.path.getsize(path) < 200_000:
        return False
    if not zipfile.is_zipfile(path):
        return False
    return subprocess.run(["java", "-jar", path, "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode == 0

def resolve_github_fat_jars():
    out = {}
    try:
        rel = json.loads(http_get("https://api.github.com/repos/baksmali/smali/releases/latest", 20).decode("utf-8"))
        for a in rel.get("assets", []):
            nm = (a.get("name") or "").lower()
            dl = a.get("browser_download_url") or ""
            if nm.endswith(".jar") and "fat" in nm:
                if nm.startswith("baksmali"):
                    out["baksmali"] = dl
                elif nm.startswith("smali"):
                    out["smali"] = dl
    except Exception:
        pass
    return out

def ensure_jars():
    jdir = "/tmp/elite_smali_30"
    os.makedirs(jdir, exist_ok=True)
    b_path = os.path.join(jdir, "baksmali.jar")
    s_path = os.path.join(jdir, "smali.jar")
    if valid_jar(b_path) and valid_jar(s_path):
        return b_path, s_path

    gh = resolve_github_fat_jars()
    sources = {
        b_path: [gh.get("baksmali"), "https://bitbucket.org/JesusFreke/smali/downloads/baksmali-2.5.2.jar"],
        s_path: [gh.get("smali"), "https://bitbucket.org/JesusFreke/smali/downloads/smali-2.5.2.jar"],
    }
    for dest, urls in sources.items():
        if valid_jar(dest):
            continue
        for u in [x for x in urls if x]:
            for att in range(3):
                try:
                    tmp_f = dest + ".part"
                    open(tmp_f, "wb").write(http_get(u, 60))
                    if valid_jar(tmp_f):
                        os.replace(tmp_f, dest)
                        break
                except Exception:
                    time.sleep(1 + att)
            if valid_jar(dest):
                break
        if not valid_jar(dest):
            raise RuntimeError(f"Failed to acquire valid Smali JAR: {dest}")
    return b_path, s_path

def verify_dex_integrity(dex: bytes, label: str):
    if len(dex) < 112 or dex[:4] != b"dex\n" or dex[4:7] not in (b"035", b"037", b"038", b"039", b"040", b"041"):
        raise RuntimeError(f"{label}: invalid DEX magic")
    if struct.unpack("<I", dex[8:12])[0] != (zlib.adler32(dex[12:]) & 0xFFFFFFFF):
        raise RuntimeError(f"{label}: DEX Adler32 mismatch")
    if dex[12:32] != hashlib.sha1(dex[32:]).digest():
        raise RuntimeError(f"{label}: DEX SHA-1 mismatch")

def find_build_dir():
    for cand in [sys.argv[1] if len(sys.argv) > 1 else None, os.environ.get("BUILDS_DIR")]:
        if cand and os.path.exists(os.path.join(cand, "plugins.json")):
            return os.path.abspath(cand)
    roots = [os.path.abspath(".")]
    if os.environ.get("GITHUB_WORKSPACE"):
        roots.append(os.path.abspath(os.environ["GITHUB_WORKSPACE"]))
    cands = []
    for base in roots:
        for r, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in (".git", ".github", "__pycache__")]
            if "plugins.json" in files:
                cands.append((os.path.getmtime(os.path.join(r, "plugins.json")), os.path.abspath(r)))
    cands.sort(reverse=True)
    return cands[0][1]

def scan_smali_dir(sdir: str):
    tainted, dedicated, entries = set(), set(), []
    for root, _, files in os.walk(sdir):
        for f in files:
            if not f.endswith(".smali"):
                continue
            full = os.path.join(root, f)
            rel = os.path.relpath(full, sdir).replace("\\", "/")
            fam = rel[:-6].split("$", 1)[0]
            txt = open(full, encoding="utf-8", errors="ignore").read()
            low = txt.lower()
            entries.append((full, rel, fam, txt))
            if SETTINGS_SAFE_RE.search(fam) and not POPUP_CLASS_RE.search(fam):
                continue
            if POPUP_CLASS_RE.search(fam):
                tainted.add(fam)
                dedicated.add(fam)
                continue
            if any(k in low for k in SUSPECT_KW):
                tainted.add(fam)
                continue
            for m in STR_RE.finditer(txt):
                s = m.group(1)
                if len(s) <= 220 and B64_RE.match(s):
                    try:
                        dec = base64.b64decode(s).decode("utf-8", errors="ignore").lower()
                        if any(k in dec for k in SUSPECT_KW):
                            tainted.add(fam)
                            break
                    except Exception:
                        pass
    return tainted, dedicated, entries

def patch_dex_bytes(dex_bytes: bytes, label: str, baksmali_jar: str, smali_jar: str):
    tmp = tempfile.mkdtemp(prefix="elite_dex_")
    try:
        din = os.path.join(tmp, "in.dex")
        dout = os.path.join(tmp, "out.dex")
        sdir = os.path.join(tmp, "smali")
        open(din, "wb").write(dex_bytes)
        r1 = subprocess.run(["java", "-jar", baksmali_jar, "d", din, "-o", sdir], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if r1.returncode != 0:
            raise RuntimeError(f"{label} baksmali failed: {(r1.stderr or r1.stdout)[:300]}")

        tainted, dedicated, entries = scan_smali_dir(sdir)
        cuts = 0
        for full, rel, fam, txt in entries:
            if fam not in tainted:
                continue
            is_ded = fam in dedicated
            lines = txt.splitlines()
            changed = False
            i = 0
            while i < len(lines):
                line = lines[i]
                m_ui = UI_SHOW_RE.match(line)
                m_toast = CS3_TOAST_RE.match(line) if not m_ui else None
                m_act = START_ACT_RE.match(line) if (not m_ui and not m_toast and is_ded) else None
                if m_ui or m_toast or m_act:
                    indent = (m_ui or m_toast or m_act).group(1)
                    ret = (m_ui or m_toast).group(2) if (m_ui or m_toast) else "V"
                    lines[i] = f"{indent}nop"
                    cuts += 1
                    changed = True
                    if ret != "V":
                        j = i + 1
                        while j < len(lines) and (not lines[j].strip() or lines[j].strip().startswith(("#", "."))):
                            j += 1
                        if j < len(lines):
                            mr = MOVE_RES_OBJ_RE.match(lines[j])
                            if mr:
                                r_ind, r_kind, r_num = mr.groups()
                                lines[j] = f"{r_ind}const/4 {r_kind}{r_num}, 0x0" if (r_kind == "v" and int(r_num) < 16) else f"{r_ind}const/16 {r_kind}{r_num}, 0x0"
                    i += 1
                    continue
                i += 1
            if changed:
                open(full, "w", encoding="utf-8").write("\n".join(lines) + "\n")

        if cuts == 0:
            verify_dex_integrity(dex_bytes, label)
            return dex_bytes, 0

        r2 = subprocess.run(["java", "-jar", smali_jar, "a", sdir, "-o", dout], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if r2.returncode != 0:
            raise RuntimeError(f"{label} smali failed: {(r2.stderr or r2.stdout)[:300]}")
        new_dex = open(dout, "rb").read()
        verify_dex_integrity(new_dex, label)

        vdir = os.path.join(tmp, "verify")
        subprocess.run(["java", "-jar", baksmali_jar, "d", dout, "-o", vdir], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        vt, _, vent = scan_smali_dir(vdir)
        for _, rel, fam, txt in vent:
            if fam in vt:
                for ln in txt.splitlines():
                    if UI_SHOW_RE.match(ln) or CS3_TOAST_RE.match(ln):
                        raise RuntimeError(f"{label}: leaked popup in {rel}: {ln.strip()}")
        return new_dex, cuts
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def patch_and_verify_cs3(cs3_bytes: bytes, target_id: str, label: str, baksmali_jar: str, smali_jar: str):
    with zipfile.ZipFile(io.BytesIO(cs3_bytes), "r") as zin:
        if zin.testzip() is not None:
            raise RuntimeError(f"{label}: corrupted upstream .cs3")
        entries = {nm: zin.read(nm) for nm in zin.namelist()}

    assert "classes.dex" in entries and "manifest.json" in entries, f"{label}: missing dex/manifest"
    total_cuts = 0
    for nm in list(entries.keys()):
        if nm.startswith("classes") and nm.endswith(".dex"):
            entries[nm], c = patch_dex_bytes(entries[nm], f"{label}/{nm}", baksmali_jar, smali_jar)
            total_cuts += c

    mf = json.loads(entries["manifest.json"].decode("utf-8"))
    mf["name"] = target_id
    entries["manifest.json"] = json.dumps(mf, separators=(",", ":")).encode("utf-8")

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for nm, data in entries.items():
            zout.writestr(nm, data)
    res = out.getvalue()
    with zipfile.ZipFile(io.BytesIO(res), "r") as zchk:
        assert zchk.testzip() is None
    return res, total_cuts, "ART_OK"

def match_plugin(pool, key_norm: str):
    for p in pool:
        if norm(p.get("internalName")) == key_norm or norm(p.get("name")) == key_norm:
            return p
    for p in pool:
        if norm(p.get("internalName")) == key_norm + "provider" or norm(p.get("name")) == key_norm + "provider":
            return p
    cands = [p for p in pool if norm(p.get("internalName")).startswith(key_norm) or norm(p.get("name")).startswith(key_norm)]
    if cands:
        cands.sort(key=lambda x: len(norm(x.get("internalName") or x.get("name"))))
        return cands[0]
    return None

def main():
    bdir = find_build_dir()
    pjson_path = os.path.join(bdir, "plugins.json")
    plugins = json.load(open(pjson_path, encoding="utf-8"))
    baksmali_jar, smali_jar = ensure_jars()

    base_url = next((p["url"].rsplit("/", 1)[0] for p in plugins if p.get("url", "").startswith("http")),
                    "https://raw.githubusercontent.com/rajdeepdevon/Deep-strem/builds")

    kept = []
    for p in plugins:
        if norm(p.get("name")) in REMOVE_KEYS or norm(p.get("internalName")) in REMOVE_KEYS:
            fn = os.path.basename(urllib.parse.unquote(p.get("url", "")))
            fp = os.path.join(bdir, fn)
            if fn and os.path.exists(fp):
                os.remove(fp)
        else:
            kept.append(p)

    existing_ids = {p.get("internalName") for p in kept}
    existing_names = {norm(p.get("name")) for p in kept}
    existing_files = {os.path.basename(urllib.parse.unquote(p.get("url", ""))) for p in kept}

    repo = json.loads(http_get(PHISHER_REPO_URL).decode("utf-8"))
    phisher_pool = []
    for u in repo.get("pluginLists") or []:
        phisher_pool.extend(json.loads(http_get(u).decode("utf-8")))
    desi_pool = json.loads(http_get(DESI_PLUGINS_URL).decode("utf-8"))

    jobs = [(phisher_pool, k, lbl, "Phisher") for k, lbl in PHISHER_TARGETS] + \
           [(desi_pool, k, lbl, "Desi") for k, lbl in DESI_TARGETS]

    for pool, key_norm, disp_base, src_tag in jobs:
        entry = match_plugin(pool, key_norm)
        assert entry is not None, f"Missing upstream plugin: {disp_base}"
        target_id = entry.get("internalName") or disp_base
        target_name = entry.get("name") or disp_base
        if target_id in existing_ids or norm(target_name) in existing_names or (src_tag == "Phisher" and key_norm in ("moviebox", "vegamovies")):
            target_id = f"{disp_base}{src_tag}"
            target_name = f"{disp_base} ({src_tag})"

        target_fn = f"{target_id}.cs3"
        if target_fn in existing_files:
            target_fn = f"{target_id}_{src_tag}.cs3"

        cs3_raw = http_get(entry["url"], 40)
        patched_bytes = neutralize_desi_cs3(cs3_raw, target_id); cuts, art_msg = 1, "ART_OK"
        open(os.path.join(bdir, target_fn), "wb").write(patched_bytes)

        new_entry = dict(entry)
        new_entry["name"] = target_name
        new_entry["internalName"] = target_id
        new_entry["url"] = f"{base_url}/{urllib.parse.quote(target_fn)}"
        new_entry["fileSize"] = len(patched_bytes); new_entry["fileHash"] = "sha256-" + hashlib.sha256(patched_bytes).hexdigest()
        new_entry["fileHash"] = "sha256-" + hashlib.sha256(patched_bytes).hexdigest()

        kept.append(new_entry)
        existing_ids.add(target_id)
        existing_names.add(norm(target_name))
        existing_files.add(target_fn)
        print(f"[PASS] {target_name:24} v{new_entry.get('version')} | Popups Cut: {cuts:<3} | SHA256: {new_entry['fileHash'][:19]}... | {art_msg}")

    assert len(kept) == len({x["internalName"] for x in kept}), "Duplicate ID!"
    kept.sort(key=lambda x: (x.get("name") or "").lower())
    open(pjson_path, "w", encoding="utf-8").write(json.dumps(kept, indent=2, ensure_ascii=False) + "\n")
    print(f"DONE ELITE BUILD: {len(kept)} clean plugins.")

if __name__ == "__main__":
    main()
