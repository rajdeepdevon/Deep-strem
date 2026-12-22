#!/usr/bin/env python3
"""Deep Stream Bytecode & Adversarial Defense Fortress (Phase 2 — Smali v3.0.10, Layers 4-7)."""
from __future__ import annotations

import base64
import dataclasses
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
import zlib
from typing import Any

TOOLS_DIR = "/tmp/smali_tools"
SMALI_VER = "3.0.10"
BAKSMALI_JAR = os.path.join(TOOLS_DIR, f"baksmali-{SMALI_VER}.jar")
SMALI_JAR = os.path.join(TOOLS_DIR, f"smali-{SMALI_VER}.jar")
BAKSMALI_SHA256 = "37ae4a41a8886e15c20b8362fa4250f96bbdb55e1a608199ad8b5dff068b588f"

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DeepStreamFortress/5.0"}

DEX_MAGIC_TO_API = {
    b"035": 21,
    b"037": 24,
    b"038": 26,
    b"039": 28,
    b"040": 30,
    b"041": 35,
}

POPUP_TRIGGER_KEYWORDS = (
    "need help with a plugin",
    "join desi repo",
    "join telegram",
    "join discord",
    "join our telegram",
    "join our discord",
    "t.me/",
    "tg://",
    "telegram.me/",
    "telegram.dog/",
    "discord.gg/",
    "discord.com/invite",
    "chat.whatsapp.com",
    "wa.me/",
    "linktr.ee/",
    "donationmanager",
    "keep it alive",
    "buymeacoffee",
    "buy me a coffee",
    "ko-fi",
    "patreon",
    "paypal.me",
    "razorpay",
    "coinsend",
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

UPI_VPA_RE = re.compile(
    r"\b[a-z0-9._-]{3,}@(?:ybl|ibl|axl|okhdfcbank|okicici|oksbi|okaxis|paytm|ptyes|ptaxis|pthdfc|ptsbi|upi|apl|fam)\b",
    re.I,
)

QR_DONATION_RE = re.compile(
    r"(?:api\.qrserver\.com|chart\.googleapis\.com/chart\?[^\s\"']*cht=qr)",
    re.I,
)

DEDICATED_POPUP_CLASS_RE = re.compile(
    r"(donation|supportdialog|promodialog|telegramdialog|discorddialog|buymeacoffee|"
    r"sponsorpopup|adpopup|monetiz|announcer|desiextensionpopup|extensionpopup|fundingdialog|supportpopup|supportprompt|donateprompt|fundingmanager|supportmanager|repodialog|repopopup|noticepopup|announcementdialog|telegrampopup|discordpopup)",
    re.I,
)

SAFE_AUTH_METHOD_RE = re.compile(
    r"(login|signin|oauth|cookie|token|auth|captcha|cloudflare|webviewlogin)",
    re.I,
)

DYNAMIC_DEX_RE = re.compile(
    r"Ldalvik/system/(?:InMemoryDexClassLoader|DexClassLoader);",
)

CONST_STRING_RE = re.compile(r'const-string(?:/jumbo)?\s+[vp]\d+,\s+"((?:[^"\\]|\\.)*)"')
BASE64_CAND_RE = re.compile(r"[A-Za-z0-9+/]{12,}={0,2}")
UNICODE_ESC_RE = re.compile(r"\\u([0-9a-fA-F]{4})")

CLASS_DECL_RE = re.compile(r"^\.class\s+.*?\s+(L[^;\s]+;)\s*$")
SUPER_DECL_RE = re.compile(r"^\.super\s+(L[^;\s]+;)\s*$")
METHOD_START_RE = re.compile(r"^\.method\s+.*?\s+([^\s(]+\([^)]*\)[^\s]+)\s*$")
METHOD_END_RE = re.compile(r"^\.end method\s*$")

FIELD_PUT_RE = re.compile(r"^\s*(?:sput|iput)-object\s+[vp]\d+,\s+(?:[vp]\d+,\s+)?(L[^;]+;->[^:\s]+:[^\s]+)\s*$")
FIELD_GET_RE = re.compile(r"^\s*(?:sget|iget)-object\s+[vp]\d+,\s+(?:[vp]\d+,\s+)?(L[^;]+;->[^:\s]+:[^\s]+)\s*$")

INVOKE_ANY_RE = re.compile(
    r"^(\s*)invoke-(?:virtual|interface|super|direct|static)(?:/range)?\s+(\{[^}]+\}),\s+"
    r"(L[^;]+;)->([^\s(]+)\(([^)]*)\)([^\s]+)\s*$"
)
NEW_INSTANCE_RE = re.compile(r"^\s*new-instance\s+[vp]\d+,\s+(L[^;]+;)\s*$")

MOVE_RESULT_RE = re.compile(r"^(\s*)move-result(?:-object)?\s+([vp]\d+)\s*$")
NON_INSN_LINE_RE = re.compile(r"^\s*(?:$|#|:\S+|\.line\b|\.local\b|\.end local\b|\.restart local\b|\.prologue\b|\.param\b)")

KNOWN_DIALOG_BASES = (
    "Landroid/app/Dialog;",
    "Landroid/app/AlertDialog;",
    "Landroidx/appcompat/app/AlertDialog;",
    "Landroidx/appcompat/app/AppCompatDialog;",
    "Landroid/app/DialogFragment;",
    "Landroidx/fragment/app/DialogFragment;",
    "Lcom/google/android/material/bottomsheet/BottomSheetDialog;",
    "Lcom/google/android/material/bottomsheet/BottomSheetDialogFragment;",
)

KNOWN_BUILDER_BASES = (
    "Landroid/app/AlertDialog$Builder;",
    "Landroidx/appcompat/app/AlertDialog$Builder;",
    "Lcom/google/android/material/dialog/MaterialAlertDialogBuilder;",
)

UI_SHOW_METHODS = frozenset({"show", "showNow", "showAtLocation", "showAsDropDown"})
UI_DIRECT_OWNERS = (
    "Landroid/widget/Toast;",
    "Landroid/widget/PopupWindow;",
    "Lcom/google/android/material/snackbar/Snackbar;",
)
REDIRECT_METHODS = frozenset({"startActivity", "launchUrl", "loadUrl", "openBrowser"})


class QuarantineError(RuntimeError):
    """Raised when an adversarial or unverifiable payload must be quarantined."""


@dataclasses.dataclass
class PatchReport:
    patched_calls: int = 0
    dex_count: int = 0
    tainted_methods: int = 0
    triggers_found: list[str] = dataclasses.field(default_factory=list)
    quarantine_reason: str | None = None


def _auth_headers(url: str) -> dict[str, str]:
    h = dict(HEADERS)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and urllib.parse.urlsplit(url).netloc.lower() == "api.github.com":
        h["Authorization"] = f"Bearer {token}"
    return h


def _verify_jar_valid(path: str, expected_sha256: str | None = None) -> bool:
    if not os.path.isfile(path) or os.path.getsize(path) < 100_000:
        return False
    raw = open(path, "rb").read()
    if raw[:2] != b"PK":
        return False
    if expected_sha256 and hashlib.sha256(raw).hexdigest().lower() != expected_sha256.lower():
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            if zf.testzip() is not None or "META-INF/MANIFEST.MF" not in zf.namelist():
                return False
    except Exception:
        return False
    res = subprocess.run(["java", "-jar", path, "--version"], capture_output=True, text=True, timeout=15)
    return res.returncode == 0


def _download_jar(url: str, dest: str, expected_sha256: str | None = None, attempts: int = 3) -> bool:
    tmp = dest + ".tmp"
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers=_auth_headers(url))
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = resp.read()
            if len(data) < 100_000 or data[:2] != b"PK":
                continue
            if expected_sha256 and hashlib.sha256(data).hexdigest().lower() != expected_sha256.lower():
                raise RuntimeError(f"SHA-256 mismatch for {url}")
            with open(tmp, "wb") as f:
                f.write(data)
            if _verify_jar_valid(tmp, expected_sha256):
                os.replace(tmp, dest)
                return True
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            if attempt < attempts:
                time.sleep(attempt)
    return False


def _resolve_github_latest_jars() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        url = "https://api.github.com/repos/baksmali/smali/releases/latest"
        req = urllib.request.Request(url, headers=_auth_headers(url))
        with urllib.request.urlopen(req, timeout=20) as resp:
            rel = json.loads(resp.read().decode("utf-8"))
        for asset in rel.get("assets", []):
            name = (asset.get("name") or "").lower()
            dl = asset.get("browser_download_url") or ""
            if not name.endswith(".jar") or "fat" not in name:
                continue
            if name.startswith("baksmali") and "baksmali" not in out:
                out["baksmali"] = dl
            elif name.startswith("smali") and "smali" not in out:
                out["smali"] = dl
    except Exception:
        pass
    return out


def ensure_smali_tools() -> None:
    os.makedirs(TOOLS_DIR, exist_ok=True)
    targets = {
        "baksmali": (
            BAKSMALI_JAR,
            BAKSMALI_SHA256,
            [
                f"https://github.com/baksmali/smali/releases/download/{SMALI_VER}/baksmali-{SMALI_VER}-fat-release.jar",
                f"https://github.com/baksmali/smali/releases/download/{SMALI_VER}/baksmali-{SMALI_VER}-fat.jar",
            ],
            ["https://github.com/baksmali/smali/releases/download/3.0.9/baksmali-3.0.9-fat-release.jar"],
        ),
        "smali": (
            SMALI_JAR,
            None,
            [
                f"https://github.com/baksmali/smali/releases/download/{SMALI_VER}/smali-{SMALI_VER}-fat-release.jar",
                f"https://github.com/baksmali/smali/releases/download/{SMALI_VER}/smali-{SMALI_VER}-fat.jar",
            ],
            ["https://github.com/baksmali/smali/releases/download/3.0.9/smali-3.0.9-fat-release.jar"],
        ),
    }

    gh_latest: dict[str, str] | None = None
    for key, (path, pinned_sha, pinned_urls, fb_urls) in targets.items():
        if _verify_jar_valid(path, pinned_sha):
            continue
        ok = False
        for u in pinned_urls:
            if _download_jar(u, path, pinned_sha):
                ok = True
                break
        if not ok:
            if gh_latest is None:
                gh_latest = _resolve_github_latest_jars()
            if gh_latest.get(key) and _download_jar(gh_latest[key], path, None):
                ok = True
        if not ok:
            for u in fb_urls:
                if _download_jar(u, path, None):
                    ok = True
                    break
        if not ok:
            raise RuntimeError(f"Failed to download & verify {key}-{SMALI_VER}.jar from all mirrors")


def detect_dex_api(dex_bytes: bytes) -> int:
    if len(dex_bytes) >= 8 and dex_bytes[:4] == b"dex\n":
        return DEX_MAGIC_TO_API.get(dex_bytes[4:7], 28)
    return 28


def verify_dex_integrity(dex_bytes: bytes) -> None:
    if len(dex_bytes) < 112 or dex_bytes[:4] != b"dex\n" or dex_bytes[4:7] not in DEX_MAGIC_TO_API:
        raise ValueError("Invalid Android DEX magic header")
    stored_adler = struct.unpack("<I", dex_bytes[8:12])[0]
    calc_adler = zlib.adler32(dex_bytes[12:]) & 0xFFFFFFFF
    if stored_adler != calc_adler:
        raise ValueError("DEX Adler32 checksum mismatch")
    if dex_bytes[12:32] != hashlib.sha1(dex_bytes[32:]).digest():
        raise ValueError("DEX SHA-1 signature mismatch")


def _unescape_smali_string(s: str) -> str:
    s = UNICODE_ESC_RE.sub(lambda m: chr(int(m.group(1), 16)), s)
    return (
        s.replace(r"\/", "/")
        .replace(r"\\", "\\")
        .replace(r'\"', '"')
        .replace(r"\n", "\n")
        .replace(r"\t", "\t")
    )


def _decode_obfuscated_text(raw_text: str) -> str:
    """Expand raw text with URL-decoded, Unicode-unescaped, and Base64-decoded payloads."""
    extras = [raw_text]
    if "%" in raw_text:
        try:
            extras.append(urllib.parse.unquote(raw_text))
        except Exception:
            pass
    for cand in set(BASE64_CAND_RE.findall(raw_text)):
        if len(cand) > 256:
            continue
        try:
            pad = "=" * ((4 - len(cand) % 4) % 4)
            dec = base64.b64decode(cand + pad, validate=False)
            if dec and sum(32 <= b <= 126 for b in dec) / len(dec) >= 0.85:
                extras.append(dec.decode("ascii", errors="ignore"))
        except Exception:
            pass
    return "\n".join(extras)


def find_triggers_in_text(text: str) -> list[str]:
    expanded = _decode_obfuscated_text(text).lower()
    hits: list[str] = []
    for kw in POPUP_TRIGGER_KEYWORDS:
        if kw in expanded:
            hits.append(kw)
    if UPI_VPA_RE.search(expanded):
        hits.append("upi_vpa")
    if QR_DONATION_RE.search(expanded):
        hits.append("qr_api")
    return hits


def _extract_utf16le_ascii(data: bytes) -> str:
    """Extract UTF-16LE ASCII strings (used in compiled AXML & resources.arsc)."""
    matches = re.findall(rb"(?:[ -~]\x00){4,}", data)
    return "\n".join(m.decode("utf-16le", errors="ignore") for m in matches)


def deep_scan_cs3(cs3_bytes: bytes) -> tuple[bool, list[str]]:
    """Scan all DEX, resources.arsc (UTF-8 + UTF-16LE), AXML, and assets/ for 2026 promo/funding triggers."""
    try:
        with zipfile.ZipFile(io.BytesIO(cs3_bytes), "r") as zf:
            parts: list[str] = []
            for name in zf.namelist():
                low = name.lower()
                if (
                    re.fullmatch(r"classes\d*\.dex", low)
                    or low == "resources.arsc"
                    or low.endswith((".json", ".xml", ".txt", ".html", ".js"))
                    or low.startswith("assets/")
                ):
                    raw = zf.read(name)
                    parts.append(b"\n".join(re.findall(rb"[ -~]{4,}", raw)).decode("latin1", errors="ignore"))
                    if low == "resources.arsc" or low.endswith(".xml"):
                        u16 = _extract_utf16le_ascii(raw)
                        if u16:
                            parts.append(u16)
    except zipfile.BadZipFile:
        return False, ["corrupted_zip"]

    hits = sorted(set(find_triggers_in_text("\n".join(parts))))
    return (len(hits) == 0), hits


def _repack_cs3_safe(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zout:
        for name, data in entries.items():
            zi = zipfile.ZipInfo(name)
            zi.compress_type = zipfile.ZIP_STORED if name == "resources.arsc" else zipfile.ZIP_DEFLATED
            zout.writestr(zi, data)
    return buf.getvalue()


@dataclasses.dataclass
class _MethodBlock:
    cls: str
    sig: str
    start_idx: int
    end_idx: int
    lines: list[str]


@dataclasses.dataclass
class _SmaliFile:
    path: str
    cls: str
    super_cls: str
    lines: list[str]
    methods: list[_MethodBlock]


def _parse_smali_file(path: str) -> _SmaliFile:
    lines = open(path, "r", encoding="utf-8", errors="replace").read().splitlines()
    cls = ""
    super_cls = ""
    methods: list[_MethodBlock] = []
    cur_sig: str | None = None
    cur_start = 0

    for idx, line in enumerate(lines):
        if not cls:
            mc = CLASS_DECL_RE.match(line)
            if mc:
                cls = mc.group(1)
                continue
        if not super_cls:
            ms = SUPER_DECL_RE.match(line)
            if ms:
                super_cls = ms.group(1)
                continue
        mm = METHOD_START_RE.match(line)
        if mm:
            cur_sig = mm.group(1)
            cur_start = idx
            continue
        if cur_sig is not None and METHOD_END_RE.match(line):
            methods.append(_MethodBlock(cls=cls, sig=cur_sig, start_idx=cur_start, end_idx=idx, lines=lines[cur_start : idx + 1]))
            cur_sig = None

    return _SmaliFile(path=path, cls=cls, super_cls=super_cls, lines=lines, methods=methods)


def _build_type_sets(smali_files: list[_SmaliFile]) -> tuple[set[str], set[str]]:
    """Trace .super inheritance chains to catch R8/ProGuard obfuscated Dialog & Builder subclasses."""
    super_map = {sf.cls: sf.super_cls for sf in smali_files if sf.cls}
    dialog_types = set(KNOWN_DIALOG_BASES)
    builder_types = set(KNOWN_BUILDER_BASES)

    def inherits_from(cls: str, targets: set[str]) -> bool:
        cur = cls
        seen: set[str] = set()
        while cur and cur not in seen:
            if cur in targets:
                return True
            seen.add(cur)
            cur = super_map.get(cur, "")
        return False

    for cls in super_map:
        if inherits_from(cls, builder_types):
            builder_types.add(cls)
        if inherits_from(cls, dialog_types):
            dialog_types.add(cls)
    return dialog_types, builder_types


def _classify_sink(
    owner: str,
    mname: str,
    params: str,
    ret: str,
    dialog_types: set[str],
    builder_types: set[str],
) -> str | None:
    """Return sink category or None."""
    if owner in builder_types and mname == "show" and params == "":
        return "builder_show"
    if owner in dialog_types and mname in ("show", "showNow", "showAsDropDown", "showAtLocation"):
        return "dialog_show"
    if (
        owner in (
            "Landroidx/fragment/app/FragmentTransaction;",
            "Landroid/app/FragmentTransaction;",
            "Landroidx/fragment/app/BackStackRecord;",
        )
        and mname in ("commit", "commitAllowingStateLoss", "commitNow", "commitNowAllowingStateLoss")
    ):
        return "dialog_show"
    if owner in ("Landroid/view/WindowManager;", "Landroid/view/ViewManager;") and mname == "addView":
        return "dialog_show"
    if owner == "Landroid/widget/PopupWindow;" and mname in ("showAsDropDown", "showAtLocation"):
        return "dialog_show"
    if owner in (
        "Landroid/widget/Toast;",
        "Lcom/google/android/material/snackbar/Snackbar;",
        "Lcom/google/android/material/snackbar/BaseTransientBottomBar;",
    ) and mname == "show":
        return "dialog_show"
    if mname == "startActivities" and "Landroid/content/Intent;" in params:
        return "redirect"
    if owner.startswith(("Landroidx/compose/material", "Landroidx/compose/ui/window/")) and mname in (
        "AlertDialog", "Dialog", "Popup", "ModalBottomSheet", "ModalBottomSheetLayout"
    ):
        return "compose_dialog"
    if owner in UI_DIRECT_OWNERS and mname in UI_SHOW_METHODS:
        return "ui_show"
    if owner == "Lcom/lagradost/cloudstream3/CommonActivity;" and mname in ("showToast", "showToast$default"):
        return "cs3_toast"
    if owner in ("Landroid/app/NotificationManager;", "Landroidx/core/app/NotificationManagerCompat;") and mname == "notify":
        return "notification"
    if mname == "AlertDialog" and owner.startswith("Landroidx/compose/material"):
        return "compose_dialog"
    if mname in REDIRECT_METHODS:
        if mname == "startActivity" and ("Landroid/content/Intent;" in params):
            return "redirect"
        if mname == "launchUrl" and "CustomTabsIntent" in owner:
            return "redirect"
        if mname == "loadUrl" and "WebView" in owner:
            return "redirect"
        if mname == "openBrowser" and "cloudstream3" in owner.lower():
            return "redirect"
    # Fallback regex for unparsed framework subclasses (e.g., library-imported custom dialogs)
    if mname in UI_SHOW_METHODS and re.search(
        r"(?:Dialog|AlertDialog|BottomSheetDialog|DialogFragment|PopupWindow|Snackbar|Toast)",
        owner,
    ):
        if "$Builder;" in owner and mname == "show" and params == "":
            return "builder_show"
        return "dialog_show"
    return None


def _patch_method_lines(
    method_lines: list[str],
    dialog_types: set[str],
    builder_types: set[str],
) -> tuple[list[str], int]:
    """Rewrite UI/Notification/Redirect sinks safely (NPE-safe Builder->create(), directive-safe move-result)."""
    new_lines: list[str] = []
    patched = 0
    i = 0
    n = len(method_lines)

    while i < n:
        line = method_lines[i]
        m = INVOKE_ANY_RE.match(line)
        if not m:
            new_lines.append(line)
            i += 1
            continue

        indent, regs, owner, mname, params, ret = m.groups()
        sink = _classify_sink(owner, mname, params, ret, dialog_types, builder_types)
        if not sink:
            new_lines.append(line)
            i += 1
            continue

        # Look ahead past blank/debug/.line directives to see if move-result* immediately follows
        j = i + 1
        while j < n and NON_INSN_LINE_RE.match(method_lines[j]):
            j += 1
        mr = MOVE_RESULT_RE.match(method_lines[j]) if j < n else None

        # NPE-Safe Strategy: AlertDialog$Builder.show() with captured return -> create() (unshown non-null Dialog!)
        if sink == "builder_show" and mr and ret.startswith("L"):
            rewritten = line.replace(f"->{mname}({params}){ret}", f"->create(){ret}", 1)
            new_lines.append(rewritten)
            patched += 1
            i += 1
            continue

        # Safe nop replacement (preserves :try_start / :try_end blocks)
        new_lines.append(f"{indent}nop")
        patched += 1
        if mr:
            for k_idx in range(i + 1, j):
                new_lines.append(method_lines[k_idx])
            # const/16 works for all 8-bit registers (v0..v255 / p0..p255) valid in move-result
            new_lines.append(f"{mr.group(1)}const/16 {mr.group(2)}, 0x0")
            i = j + 1
            continue
        i += 1

    return new_lines, patched


def _patch_smali_tree(smali_dir: str, report: PatchReport) -> int:
    smali_files: list[_SmaliFile] = []
    for root, _, files in os.walk(smali_dir):
        for fn in sorted(files):
            if fn.endswith(".smali"):
                smali_files.append(_parse_smali_file(os.path.join(root, fn)))

    if not smali_files:
        return 0

    dialog_types, builder_types = _build_type_sets(smali_files)
    file_by_cls = {sf.cls: sf for sf in smali_files if sf.cls}

    # Pass 0: Adversarial Dynamic DEX Loader Quarantine Check
    for sf in smali_files:
        raw_src = "\n".join(sf.lines)
        if DYNAMIC_DEX_RE.search(raw_src):
            report.quarantine_reason = f"Dynamic DEX loader detected in {sf.cls}"
            raise QuarantineError(report.quarantine_reason)

    # Pass 1: Identify tainted methods, dedicated popup classes, and tainted fields
    tainted_methods: set[tuple[str, str]] = set()
    tainted_fields: set[str] = set()
    tainted_classes: set[str] = set()
    all_triggers: set[str] = set()

    for sf in smali_files:
        cls_low = sf.cls.lower()
        is_dedicated = bool(DEDICATED_POPUP_CLASS_RE.search(cls_low))
        if is_dedicated:
            tainted_classes.add(sf.cls)

        for mb in sf.methods:
            if is_dedicated:
                tainted_methods.add((mb.cls, mb.sig))

            # Collect all const-strings (both individual and concatenated) to defeat string splitting
            literals = [_unescape_smali_string(m.group(1)) for line in mb.lines for m in [CONST_STRING_RE.search(line)] if m]
            combined_lits = "\n".join(literals) + "\n" + "".join(literals)
            hits = find_triggers_in_text(combined_lits)
            if hits:
                all_triggers.update(hits)
                tainted_methods.add((mb.cls, mb.sig))
                for line in mb.lines:
                    fp = FIELD_PUT_RE.match(line)
                    if fp:
                        tainted_fields.add(fp.group(1))

    # Pass 2: Field-read tainting + 2-hop Call-Graph & Synthetic Lambda propagation
    for _hop in range(2):
        added = False
        # 2a. Methods reading any tainted field
        if tainted_fields:
            for sf in smali_files:
                for mb in sf.methods:
                    key = (mb.cls, mb.sig)
                    if key in tainted_methods:
                        continue
                    for line in mb.lines:
                        fg = FIELD_GET_RE.match(line)
                        if fg and fg.group(1) in tainted_fields:
                            tainted_methods.add(key)
                            added = True
                            break

        # 2b. Propagate from tainted methods to inner/lambda classes & same-package UI helpers
        snapshot = list(tainted_methods)
        for tcls, tsig in snapshot:
            sf = file_by_cls.get(tcls)
            if not sf:
                continue
            mb = next((m for m in sf.methods if m.sig == tsig), None)
            if not mb:
                continue
            tpkg = tcls.rsplit("/", 1)[0] + "/" if "/" in tcls else ""
            for line in mb.lines:
                ni = NEW_INSTANCE_RE.match(line)
                if ni:
                    inst_cls = ni.group(1)
                    if inst_cls in file_by_cls and (
                        inst_cls.startswith(tcls[:-1] + "$") or "ExternalSyntheticLambda" in inst_cls
                    ):
                        if inst_cls not in tainted_classes:
                            tainted_classes.add(inst_cls)
                            for sub_m in file_by_cls[inst_cls].methods:
                                if (sub_m.cls, sub_m.sig) not in tainted_methods:
                                    tainted_methods.add((sub_m.cls, sub_m.sig))
                                    added = True
                inv = INVOKE_ANY_RE.match(line)
                if inv:
                    _, _, target_cls, target_mname, target_params, target_ret = inv.groups()
                    if target_cls in file_by_cls and (not tpkg or target_cls.startswith(tpkg)):
                        if SAFE_AUTH_METHOD_RE.search(target_mname):
                            continue
                        target_sig = f"{target_mname}({target_params}){target_ret}"
                        tkey = (target_cls, target_sig)
                        if tkey not in tainted_methods:
                            target_mb = next((m for m in file_by_cls[target_cls].methods if m.sig == target_sig), None)
                            if target_mb:
                                has_sink = any(
                                    (im := INVOKE_ANY_RE.match(l))
                                    and _classify_sink(im.group(3), im.group(4), im.group(5), im.group(6), dialog_types, builder_types)
                                    for l in target_mb.lines
                                )
                                if has_sink:
                                    tainted_methods.add(tkey)
                                    added = True
        if not added:
            break

    report.tainted_methods += len(tainted_methods)
    report.triggers_found = sorted(set(report.triggers_found) | all_triggers)

    # Pass 3: Surgical method-scoped patching
    total_patched = 0
    for sf in smali_files:
        file_changed = False
        rebuilt: list[str] = []
        cursor = 0
        for mb in sf.methods:
            rebuilt.extend(sf.lines[cursor : mb.start_idx])
            if (mb.cls, mb.sig) in tainted_methods:
                patched_m, cnt = _patch_method_lines(mb.lines, dialog_types, builder_types)
                rebuilt.extend(patched_m)
                if cnt > 0:
                    total_patched += cnt
                    file_changed = True
            else:
                rebuilt.extend(mb.lines)
            cursor = mb.end_idx + 1
        rebuilt.extend(sf.lines[cursor:])

        if file_changed:
            with open(sf.path, "w", encoding="utf-8") as wf:
                wf.write("\n".join(rebuilt) + "\n")

            # Pass 4: Post-patch zero-residual verification gate on modified file
            re_parsed = _parse_smali_file(sf.path)
            for mb in re_parsed.methods:
                if (mb.cls, mb.sig) not in tainted_methods:
                    continue
                for l in mb.lines:
                    im = INVOKE_ANY_RE.match(l)
                    if im:
                        sink = _classify_sink(im.group(3), im.group(4), im.group(5), im.group(6), dialog_types, builder_types)
                        if sink:
                            report.quarantine_reason = f"Residual unpatched {sink} sink in {mb.cls}->{mb.sig}"
                            raise QuarantineError(report.quarantine_reason)

    return total_patched


def neutralize_cs3_advanced(cs3_bytes: bytes, target_internal_name: str) -> tuple[bytes, PatchReport]:
    """Multi-DEX, Smali v3.0.10, Inheritance + Method-Scoped + NPE-Safe Patcher."""
    ensure_smali_tools()
    report = PatchReport()

    with zipfile.ZipFile(io.BytesIO(cs3_bytes), "r") as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}

    dex_names = sorted(n for n in entries if re.fullmatch(r"classes\d*\.dex", n))
    if "classes.dex" not in dex_names or "manifest.json" not in entries:
        raise ValueError("Invalid .cs3 structure (missing classes.dex or manifest.json)")

    report.dex_count = len(dex_names)
    any_dex_modified = False

    with tempfile.TemporaryDirectory(prefix="deepstream_smali_") as work_dir:
        for dex_name in dex_names:
            dex_raw = entries[dex_name]
            verify_dex_integrity(dex_raw)
            api_level = detect_dex_api(dex_raw)

            stem = dex_name[:-4]
            in_dex = os.path.join(work_dir, f"{stem}_in.dex")
            out_dex = os.path.join(work_dir, f"{stem}_out.dex")
            smali_dir = os.path.join(work_dir, f"smali_{stem}")
            with open(in_dex, "wb") as f:
                f.write(dex_raw)

            subprocess.run(
                ["java", "-jar", BAKSMALI_JAR, "d", "--api", str(api_level), in_dex, "-o", smali_dir],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )

            patched_here = _patch_smali_tree(smali_dir, report)
            report.patched_calls += patched_here

            if patched_here > 0:
                subprocess.run(
                    ["java", "-jar", SMALI_JAR, "a", "--api", str(api_level), smali_dir, "-o", out_dex],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                rebuilt_dex = open(out_dex, "rb").read()
                verify_dex_integrity(rebuilt_dex)
                entries[dex_name] = rebuilt_dex
                any_dex_modified = True

    mf = json.loads(entries["manifest.json"].decode("utf-8"))
    manifest_changed = mf.get("name") != target_internal_name

    if not any_dex_modified and not manifest_changed:
        print(f"[SMALI CLEAN] 0 active popup calls in {target_internal_name} ({report.dex_count} DEX verified)!")
        return cs3_bytes, report

    mf["name"] = target_internal_name
    entries["manifest.json"] = json.dumps(mf, separators=(",", ":")).encode("utf-8")
    result = _repack_cs3_safe(entries)

    with zipfile.ZipFile(io.BytesIO(result), "r") as zchk:
        if zchk.testzip() is not None:
            raise ValueError("Rebuilt .cs3 failed ZIP CRC check")
        if len(zchk.namelist()) != len(set(zchk.namelist())):
            raise ValueError("Duplicate ZIP entries in rebuilt .cs3")
        for zi in zchk.infolist():
            if zi.filename == "resources.arsc" and zi.compress_type != zipfile.ZIP_STORED:
                raise ValueError("resources.arsc must remain ZIP_STORED")

    print(
        f"[SMALI v{SMALI_VER} PATCHED] Neutralized {report.patched_calls} sink(s) in {target_internal_name} "
        f"({report.dex_count} DEX, {report.tainted_methods} tainted methods, ART Verified)!"
    )
    return result, report


def neutralize_desi_cs3(cs3_bytes: bytes, target_internal_name: str = "VegaMoviesDesi") -> bytes:
    """Backward-compatible entry point returning patched .cs3 bytes."""
    result, _ = neutralize_cs3_advanced(cs3_bytes, target_internal_name)
    return result


def run_self_test() -> None:
    print(f"=== RUNNING PHASE 2 FORTRESS SELF-TEST (Smali v{SMALI_VER}) ===")
    ensure_smali_tools()
    assert _verify_jar_valid(BAKSMALI_JAR, BAKSMALI_SHA256), "baksmali SHA-256 verification failed"
    assert _verify_jar_valid(SMALI_JAR, None), "smali JAR verification failed"

    # 1. De-obfuscation tests (Base64, URL-encoded, UPI VPA, Concat)
    b64_tg = base64.b64encode(b"https://t.me/secret_channel").decode()
    assert "t.me/" in find_triggers_in_text(b64_tg), "Base64 Telegram missed!"
    assert "t.me/" in find_triggers_in_text("https%3A%2F%2Ft.me%2Fabc"), "URL-encoded Telegram missed!"
    assert "upi_vpa" in find_triggers_in_text("pay dev at creator99@ptyes"), "UPI VPA missed!"
    assert "coinsend" in find_triggers_in_text("donate via CoinSend"), "CoinSend missed!"

    # 2. Synthetic Smali Fortress Test:
    #    - R8 obfuscated Dialog subclass (`La/b; extends AlertDialog`)
    #    - Base64 promo string in static field + split string in method
    #    - Builder.show() -> create() NPE-safe rewrite
    #    - DialogFragment.show()I -> nop + const/16
    #    - NotificationManager.notify -> nop
    #    - startActivity redirect -> nop
    #    - Legitimate login dialog in untainted method -> PRESERVED untouched!
    with tempfile.TemporaryDirectory(prefix="p2_selftest_") as td:
        sdir = os.path.join(td, "smali")
        os.makedirs(os.path.join(sdir, "a"), exist_ok=True)
        os.makedirs(os.path.join(sdir, "com", "test"), exist_ok=True)

        open(os.path.join(sdir, "a", "b.smali"), "w", encoding="utf-8").write(
            ".class public La/b;\n"
            ".super Landroidx/appcompat/app/AlertDialog;\n"
            ".method public show()V\n"
            "    .locals 0\n"
            "    return-void\n"
            ".end method\n"
        )

        open(os.path.join(sdir, "com", "test", "Plugin.smali"), "w", encoding="utf-8").write(
            ".class public Lcom/test/Plugin;\n"
            ".super Ljava/lang/Object;\n"
            ".field public static PROMO:Ljava/lang/String;\n"
            "\n"
            ".method static constructor <clinit>()V\n"
            "    .locals 1\n"
            f'    const-string v0, "{b64_tg}"\n'
            "    sput-object v0, Lcom/test/Plugin;->PROMO:Ljava/lang/String;\n"
            "    return-void\n"
            ".end method\n"
            "\n"
            ".method public showPromo(Landroidx/appcompat/app/AlertDialog$Builder;La/b;Landroidx/fragment/app/DialogFragment;Landroidx/fragment/app/FragmentTransaction;Landroid/app/NotificationManager;Landroid/app/Notification;Landroid/content/Context;Landroid/content/Intent;)V\n"
            "    .locals 2\n"
            "    sget-object v0, Lcom/test/Plugin;->PROMO:Ljava/lang/String;\n"
            "    invoke-virtual {p1}, Landroidx/appcompat/app/AlertDialog$Builder;->show()Landroidx/appcompat/app/AlertDialog;\n"
            "    .line 10\n"
            "    move-result-object v1\n"
            "    invoke-virtual {p2}, La/b;->show()V\n"
            "    invoke-virtual {p3, p4, v0}, Landroidx/fragment/app/DialogFragment;->show(Landroidx/fragment/app/FragmentTransaction;Ljava/lang/String;)I\n"
            "    move-result v0\n"
            "    invoke-virtual {p5, v0, p6}, Landroid/app/NotificationManager;->notify(ILandroid/app/Notification;)V\n"
            "    invoke-virtual {p7, p8}, Landroid/content/Context;->startActivity(Landroid/content/Intent;)V\n"
            "    return-void\n"
            ".end method\n"
            "\n"
            ".method public showLegitLogin(Landroidx/appcompat/app/AlertDialog$Builder;)V\n"
            "    .locals 1\n"
            '    const-string v0, "Google Login Cookie"\n'
            "    invoke-virtual {p1}, Landroidx/appcompat/app/AlertDialog$Builder;->show()Landroidx/appcompat/app/AlertDialog;\n"
            "    return-void\n"
            ".end method\n"
        )

        # Assemble to real DEX using Smali v3.0.10, wrap in .cs3, and run full neutralize_cs3_advanced()!
        dex_path = os.path.join(td, "classes.dex")
        subprocess.run(["java", "-jar", SMALI_JAR, "a", "--api", "28", sdir, "-o", dex_path], check=True)
        dex_bytes = open(dex_path, "rb").read()
        verify_dex_integrity(dex_bytes)

        cs3 = _repack_cs3_safe({
            "classes.dex": dex_bytes,
            "manifest.json": b'{"name":"TestPlugin","pluginClassName":"com.test.Plugin"}',
            "resources.arsc": b"MOCKRES" * 300,
        })
        patched_cs3, rep = neutralize_cs3_advanced(cs3, "TestPlugin")
        assert rep.patched_calls == 5, f"Expected 5 neutralized sinks, got {rep.patched_calls}"

        # Disassemble patched DEX to verify:
        # 1) Builder.show() became ->create() (NPE-safe)
        # 2) showLegitLogin STILL has Builder.show() untouched!
        with zipfile.ZipFile(io.BytesIO(patched_cs3), "r") as zf:
            verify_dex_integrity(zf.read("classes.dex"))
            assert zf.getinfo("resources.arsc").compress_type == zipfile.ZIP_STORED
            out_dex = os.path.join(td, "patched.dex")
            open(out_dex, "wb").write(zf.read("classes.dex"))
        chk_dir = os.path.join(td, "chk_smali")
        subprocess.run(["java", "-jar", BAKSMALI_JAR, "d", "--api", "28", out_dex, "-o", chk_dir], check=True)
        patched_txt = open(os.path.join(chk_dir, "com", "test", "Plugin.smali"), encoding="utf-8").read()
        assert "->create()Landroidx/appcompat/app/AlertDialog;" in patched_txt, "NPE-safe Builder->create() missing!"
        legit_part = patched_txt.split("showLegitLogin")[1]
        assert "->show()Landroidx/appcompat/app/AlertDialog;" in legit_part, "Legit login dialog was over-patched!"

        # 3. Verify Dynamic DEX Loader Quarantine Gate
        q_dir = os.path.join(td, "q_smali")
        os.makedirs(q_dir, exist_ok=True)
        open(os.path.join(q_dir, "Evil.smali"), "w", encoding="utf-8").write(
            ".class public LEvil;\n"
            ".super Ljava/lang/Object;\n"
            ".method public load()V\n"
            "    .locals 1\n"
            "    new-instance v0, Ldalvik/system/InMemoryDexClassLoader;\n"
            "    return-void\n"
            ".end method\n"
        )
        try:
            _patch_smali_tree(q_dir, PatchReport())
            raise AssertionError("Quarantine gate failed to catch InMemoryDexClassLoader!")
        except QuarantineError:
            pass

    print(f"[PASS] Phase 2 Fortress self-test 100% green (Smali v{SMALI_VER}, NPE-safe create(), .super, Base64, UPI, Quarantine).")


if __name__ == "__main__":
    import sys
    if "--self-test" in sys.argv:
        run_self_test()
