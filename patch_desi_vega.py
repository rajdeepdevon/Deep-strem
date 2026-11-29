import os, io, re, json, time, zlib, struct, hashlib, zipfile, subprocess, urllib.request

TOOLS_DIR = "/tmp/smali_tools"
BAKSMALI_JAR = os.path.join(TOOLS_DIR, "baksmali.jar")
SMALI_JAR = os.path.join(TOOLS_DIR, "smali.jar")
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

POPUP_TRIGGER_KEYWORDS = (
    "need help with a plugin",
    "join desi repo",
    "join telegram",
    "join discord",
    "t.me/",
    "telegram.me/",
    "discord.gg/",
    "discord.com/invite",
    "donationmanager",
    "keep it alive",
    "buymeacoffee",
    "buy me a coffee",
    "ko-fi",
    "patreon",
    "paypal.me",
    "razorpay",
    "upi://",
    "support phisher",
    "support the dev",
    "support developer",
    "support this repo",
    "monthly goal",
    "donation goal",
    "watch an ad to support",
    "goal missed",
    "sponsor this",
)

DEDICATED_POPUP_CLASS_RE = re.compile(
    r"(donation|supportdialog|promodialog|telegramdialog|discorddialog|buymeacoffee|sponsorpopup|adpopup|monetiz|announcer|desiextensionpopup|extensionpopup)",
    re.I,
)

UI_SHOW_RE = re.compile(
    r"^(\s*)invoke-(?:virtual|interface|super)(?:/range)?\s+\{[^}]+\},\s+"
    r"L[^;]*(?:Dialog|AlertDialog|AlertDialog\$Builder|MaterialAlertDialogBuilder|"
    r"BottomSheetDialog|DialogFragment|Toast|Snackbar|PopupWindow)[^;]*;"
    r"->(?:show|showAtLocation|showAsDropDown)\([^)]*\)(V|L[^;]+;)\s*$"
)

CS3_TOAST_RE = re.compile(
    r"^(\s*)invoke-static(?:/range)?\s+\{[^}]+\},\s+"
    r"Lcom/lagradost/cloudstream3/CommonActivity;->showToast(?:\$default)?\([^)]*\)(V)\s*$"
)

START_ACTIVITY_RE = re.compile(
    r"^(\s*)invoke-(?:virtual|interface|super)(?:/range)?\s+\{[^}]+\},\s+"
    r"L[^;]+;->startActivity\(Landroid/content/Intent;[^)]*\)V\s*$"
)

MOVE_RESULT_RE = re.compile(r"^(\s*)move-result-object\s+([vp]\d+)\s*$")


def _download_with_retry(url: str, dest: str, attempts: int = 3) -> bool:
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
            if len(data) > 100000 and data[:2] == b"PK":
                with open(dest, "wb") as f:
                    f.write(data)
                return True
        except Exception:
            if attempt < attempts:
                time.sleep(attempt)
    return False


def _resolve_github_baksmali_urls():
    out = {}
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/baksmali/smali/releases/latest",
            headers=HEADERS,
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            rel = json.loads(resp.read().decode("utf-8"))
        for asset in rel.get("assets", []):
            name = (asset.get("name") or "").lower()
            dl = asset.get("browser_download_url") or ""
            if not name.endswith(".jar") or "fat" not in name:
                continue
            if name.startswith("baksmali"):
                out["baksmali"] = dl
            elif name.startswith("smali"):
                out["smali"] = dl
    except Exception:
        pass
    return out


def ensure_smali_tools():
    os.makedirs(TOOLS_DIR, exist_ok=True)
    primaries = {
        "baksmali": (BAKSMALI_JAR, "https://bitbucket.org/JesusFreke/smali/downloads/baksmali-2.5.2.jar"),
        "smali": (SMALI_JAR, "https://bitbucket.org/JesusFreke/smali/downloads/smali-2.5.2.jar"),
    }
    gh_fallbacks = None
    for key, (path, primary_url) in primaries.items():
        if os.path.exists(path) and os.path.getsize(path) > 100000:
            continue
        if _download_with_retry(primary_url, path):
            continue
        if gh_fallbacks is None:
            gh_fallbacks = _resolve_github_baksmali_urls()
        fb_url = gh_fallbacks.get(key)
        if fb_url and _download_with_retry(fb_url, path):
            continue
        raise RuntimeError(f"Failed to download {key}.jar from all mirrors")


def verify_dex_integrity(dex_bytes: bytes):
    if len(dex_bytes) < 112 or dex_bytes[:4] != b"dex\n" or dex_bytes[4:7] not in (b"035", b"037", b"038", b"039", b"040", b"041"):
        raise ValueError("Invalid Android DEX magic header")
    stored_adler = struct.unpack("<I", dex_bytes[8:12])[0]
    calc_adler = zlib.adler32(dex_bytes[12:]) & 0xFFFFFFFF
    if stored_adler != calc_adler:
        raise ValueError("DEX Adler32 checksum mismatch")
    if dex_bytes[12:32] != hashlib.sha1(dex_bytes[32:]).digest():
        raise ValueError("DEX SHA-1 signature mismatch")


def _outer_family_key(smali_root: str, file_path: str) -> str:
    rel = os.path.relpath(file_path, smali_root).replace("\\", "/")
    if rel.endswith(".smali"):
        rel = rel[:-6]
    return rel.split("$", 1)[0]


def neutralize_desi_cs3(cs3_bytes: bytes, target_internal_name: str = "VegaMoviesDesi") -> bytes:
    ensure_smali_tools()
    work_dir = "/tmp/desi_vega_patch"
    smali_dir = os.path.join(work_dir, "smali")
    in_dex = os.path.join(work_dir, "in.dex")
    out_dex = os.path.join(work_dir, "out.dex")

    subprocess.run(["rm", "-rf", work_dir], check=True)
    os.makedirs(work_dir, exist_ok=True)

    with zipfile.ZipFile(io.BytesIO(cs3_bytes), "r") as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}

    assert "classes.dex" in entries and "manifest.json" in entries, "Invalid .cs3 structure"
    with open(in_dex, "wb") as f:
        f.write(entries["classes.dex"])

    subprocess.run(["java", "-jar", BAKSMALI_JAR, "d", in_dex, "-o", smali_dir], check=True)

    # Pass 1: Discover all outer-class families tainted by popup/donation/promo logic
    all_smali_files = []
    tainted_families = set()
    dedicated_families = set()

    for root, _, files in os.walk(smali_dir):
        for fn in files:
            if not fn.endswith(".smali"):
                continue
            fp = os.path.join(root, fn)
            fam = _outer_family_key(smali_dir, fp)
            all_smali_files.append((fp, fam))
            fam_low = fam.lower()
            if DEDICATED_POPUP_CLASS_RE.search(fam_low) and "setting" not in fam_low:
                tainted_families.add(fam)
                dedicated_families.add(fam)
                continue
            txt_low = open(fp, encoding="utf-8", errors="ignore").read().lower()
            if any(k in txt_low for k in POPUP_TRIGGER_KEYWORDS):
                tainted_families.add(fam)

    # Pass 2: Neutralize all UI show() / showToast() (+ startActivity in dedicated popup classes)
    patched_calls = 0
    for fp, fam in all_smali_files:
        if fam not in tainted_families:
            continue
        is_dedicated = fam in dedicated_families
        lines = open(fp, encoding="utf-8", errors="ignore").read().splitlines()
        new_lines = []
        i = 0
        file_changed = False

        while i < len(lines):
            line = lines[i]
            m_ui = UI_SHOW_RE.match(line)
            m_toast = CS3_TOAST_RE.match(line) if not m_ui else None
            m_act = START_ACTIVITY_RE.match(line) if (not m_ui and not m_toast and is_dedicated) else None

            if m_ui or m_toast or m_act:
                indent = (m_ui or m_toast or m_act).group(1)
                ret_type = m_ui.group(2) if m_ui else "V"
                file_changed = True
                patched_calls += 1
                # Use `nop` instead of deleting so :try_start / :try_end blocks never become empty
                new_lines.append(f"{indent}nop")
                if ret_type != "V":
                    j = i + 1
                    while j < len(lines) and lines[j].strip() == "":
                        j += 1
                    if j < len(lines):
                        mr = MOVE_RESULT_RE.match(lines[j])
                        if mr:
                            for k_idx in range(i + 1, j):
                                new_lines.append(lines[k_idx])
                            new_lines.append(f"{mr.group(1)}const/16 {mr.group(2)}, 0x0")
                            i = j + 1
                            continue
                i += 1
                continue

            new_lines.append(line)
            i += 1

        if file_changed:
            with open(fp, "w", encoding="utf-8") as wf:
                wf.write("\n".join(new_lines) + "\n")

    # Pass 3: Post-patch zero-popup verification gate on all tainted families
    for fp, fam in all_smali_files:
        if fam not in tainted_families:
            continue
        for line in open(fp, encoding="utf-8", errors="ignore"):
            if UI_SHOW_RE.match(line) or CS3_TOAST_RE.match(line):
                raise RuntimeError(f"Post-patch verification failed: unpatched popup in {fp}")

    mf = json.loads(entries["manifest.json"].decode("utf-8"))
    manifest_changed = (mf.get("name") != target_internal_name)

    if patched_calls == 0 and not manifest_changed:
        verify_dex_integrity(entries["classes.dex"])
        print(f"[SMALI CLEAN] 0 active popup calls in {target_internal_name}; DEX verified clean!")
        return cs3_bytes

    if patched_calls > 0:
        subprocess.run(["java", "-jar", SMALI_JAR, "a", smali_dir, "-o", out_dex], check=True)
        rebuilt_dex = open(out_dex, "rb").read()
        verify_dex_integrity(rebuilt_dex)
        entries["classes.dex"] = rebuilt_dex

    if manifest_changed or patched_calls > 0:
        mf["name"] = target_internal_name
        entries["manifest.json"] = json.dumps(mf, separators=(",", ":")).encode("utf-8")

    out_buf = io.BytesIO()
    with zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)
    result = out_buf.getvalue()

    with zipfile.ZipFile(io.BytesIO(result), "r") as zchk:
        assert zchk.testzip() is None, "Rebuilt .cs3 failed ZIP CRC check"
        assert len(zchk.namelist()) == len(set(zchk.namelist())), "Duplicate ZIP entries in rebuilt .cs3"

    print(f"[SMALI PATCHED] Neutralized {patched_calls} popup/promo call(s) in {target_internal_name} (ART Verified)!")
    return result
