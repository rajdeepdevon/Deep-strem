import json, urllib.request, os, re, io, zipfile, datetime

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
BUILDS_DIR = os.environ.get("BUILDS_DIR", "builds_out")
REPO_OWNER = os.environ.get("GITHUB_REPOSITORY", "rajdeepdevon/Deep-strem")

# Tier 1: Instant Block (Hardcoded donation/ad platforms & known popup banners)
HARD_BLOCK_KEYWORDS = [
    b"buymeacoffee.com", b"buymeacoffee", b"ko-fi.com", b"patreon.com",
    b"paypal.me", b"razorpay.com", b"support phisher", b"keep it alive",
    b"donationmanager", b"watch an ad to support", b"goal missed"
]

# Tier 2: Behavioral Popup Detection (Catches renamed files/dialogs)
UI_DIALOG_SIGNATURES = [b"AlertDialog$Builder", b"BottomSheetDialog", b"MaterialAlertDialogBuilder"]
MONETIZATION_SIGNATURES = [b"upi://", b"donate", b"donation", b"supporters", b"monthly goal", b"buy me a coffee"]

def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())

def fetch_bytes(url, timeout=30):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()

def fetch_json(url):
    return json.loads(fetch_bytes(url, timeout=25).decode("utf-8", errors="ignore"))

def deep_audit_cs3(cs3_bytes):
    """Unzips .cs3 in memory and audits classes.dex + manifest for any popup/donation code."""
    try:
        with zipfile.ZipFile(io.BytesIO(cs3_bytes)) as zf:
            combined_payload = b""
            for name in zf.namelist():
                if name.endswith((".dex", ".json", ".xml", ".txt")):
                    combined_payload += zf.read(name) + b"\n"
    except zipfile.BadZipFile:
        return False, "Corrupted .cs3 archive"

    lower_payload = combined_payload.lower()

    for kw in HARD_BLOCK_KEYWORDS:
        if kw in lower_payload:
            return False, f"Blocked keyword: {kw.decode()}"

    has_dialog = any(sig.lower() in lower_payload for sig in UI_DIALOG_SIGNATURES)
    if has_dialog:
        for msig in MONETIZATION_SIGNATURES:
            if msig in lower_payload:
                return False, f"Blocked Dialog+Monetization combo: {msig.decode()}"

    return True, "Clean DEX verified"

os.makedirs(BUILDS_DIR, exist_ok=True)

with open("sources.json", "r", encoding="utf-8") as f:
    cfg = json.load(f)

fav_keys = {norm(name) for name in cfg["favorites"]}

# Load previously mirrored clean plugins as safe fallback
old_plugins = {}
old_plugins_path = os.path.join(BUILDS_DIR, "plugins.json")
if os.path.exists(old_plugins_path):
    try:
        with open(old_plugins_path, "r", encoding="utf-8") as f:
            for p in json.load(f):
                k = norm(p.get("internalName") or p.get("name"))
                if k:
                    old_plugins[k] = p
    except Exception:
        pass

candidates = {}
blocked_logs = []
repo_errors = []

for repo_url in cfg["repos"]:
    try:
        repo_data = fetch_json(repo_url)
        for plist_url in repo_data.get("pluginLists", []):
            try:
                plugins = fetch_json(plist_url)
                for p in plugins:
                    n1 = norm(p.get("name", ""))
                    n2 = norm(p.get("internalName", ""))
                    if (n1 in fav_keys) or (n2 in fav_keys):
                        uid = n2 or n1
                        ver = int(p.get("version", 0) or 0)
                        if uid not in candidates or ver > candidates[uid][0]:
                            candidates[uid] = (ver, p)
            except Exception as pe:
                repo_errors.append(f"{plist_url} -> {pe}")
    except Exception as re_err:
        repo_errors.append(f"{repo_url} -> {re_err}")

final_plugins = []
active_files = set()

for uid, (ver, p) in sorted(candidates.items()):
    pname = p.get("name") or p.get("internalName") or uid
    cs3_url = p.get("url", "")
    safe_fname = f"{uid}.cs3"
    local_cs3_path = os.path.join(BUILDS_DIR, safe_fname)
    mirrored_url = f"https://raw.githubusercontent.com/{REPO_OWNER}/builds/{safe_fname}"

    old_p = old_plugins.get(uid)
    old_ver = int(old_p.get("version", -1) or -1) if old_p else -1

    # Skip re-downloading if already mirrored at same/newer version and file exists
    if old_p and old_ver >= ver and os.path.exists(local_cs3_path):
        old_p["url"] = mirrored_url
        final_plugins.append(old_p)
        active_files.add(safe_fname)
        continue

    try:
        cs3_bytes = fetch_bytes(cs3_url, timeout=35)
        is_clean, reason = deep_audit_cs3(cs3_bytes)
        if is_clean:
            with open(local_cs3_path, "wb") as out:
                out.write(cs3_bytes)
            p_copy = dict(p)
            p_copy["url"] = mirrored_url
            final_plugins.append(p_copy)
            active_files.add(safe_fname)
            print(f"[MIRRORED CLEAN] {pname} v{ver}")
        else:
            blocked_logs.append(f"**{pname} (v{ver})**: {reason}")
            print(f"[BLOCKED] {pname} v{ver} -> {reason}")
            if old_p and os.path.exists(local_cs3_path):
                old_p["url"] = mirrored_url
                final_plugins.append(old_p)
                active_files.add(safe_fname)
    except Exception as e:
        repo_errors.append(f"Download failed for {pname}: {e}")
        if old_p and os.path.exists(local_cs3_path):
            old_p["url"] = mirrored_url
            final_plugins.append(old_p)
            active_files.add(safe_fname)

# Keep old mirrored favorites if their upstream repo was temporarily offline
seen_uids = {norm(p.get("internalName") or p.get("name")) for p in final_plugins}
for uid, old_p in old_plugins.items():
    if uid in fav_keys and uid not in seen_uids:
        safe_fname = f"{uid}.cs3"
        if os.path.exists(os.path.join(BUILDS_DIR, safe_fname)):
            final_plugins.append(old_p)
            active_files.add(safe_fname)

# Cleanup unused .cs3 files from builds folder
for fname in os.listdir(BUILDS_DIR):
    if fname.endswith(".cs3") and fname not in active_files:
        os.remove(os.path.join(BUILDS_DIR, fname))

# Write plugins.json & repo.json into builds branch folder
with open(os.path.join(BUILDS_DIR, "plugins.json"), "w", encoding="utf-8") as f:
    json.dump(final_plugins, f, indent=2, ensure_ascii=False)

repo_manifest = {
    "name": "Deep Stream (Ad-Free Mirror)",
    "description": "100% DEX-Audited, Zero-Popup & Auto-Synced Personal Repo",
    "manifestVersion": 1,
    "iconUrl": f"https://raw.githubusercontent.com/{REPO_OWNER}/main/icon.png",
    "pluginLists": [
        f"https://raw.githubusercontent.com/{REPO_OWNER}/builds/plugins.json"
    ]
}
with open(os.path.join(BUILDS_DIR, "repo.json"), "w", encoding="utf-8") as f:
    json.dump(repo_manifest, f, indent=2)

# Write Health Report for main branch visibility
now_utc = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
report = [
    f"# Deep Stream Auto-Audit Report",
    f"- **Last Sync:** {now_utc}",
    f"- **Active Clean Mirrored Plugins:** {len(final_plugins)}",
    "",
    "## Active Extensions",
]
for p in final_plugins:
    report.append(f"- `{p.get('name')}` (v{p.get('version', '?')})")

if blocked_logs:
    report += ["", "## Blocked Popups / Unsafe Updates"] + [f"- {b}" for b in blocked_logs]
if repo_errors:
    report += ["", "## Temporary Upstream Warnings"] + [f"- {e}" for e in repo_errors]

with open("health_report.md", "w", encoding="utf-8") as f:
    f.write("\n".join(report) + "\n")

print(f"Sync Complete! Active Clean Plugins: {len(final_plugins)}, Blocked: {len(blocked_logs)}")
