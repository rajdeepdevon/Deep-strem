#!/usr/bin/env python3
"""Deep Stream Independent Post-Build Zero-Compromise Verifier (Phase 3 — Layer 8)."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import urllib.parse
import zipfile

from patch_desi_vega import verify_dex_integrity

INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u2060\ufeff]")
BAD_QUERY_RE = re.compile(r"(?:^|[?&])(?:utm_source|utm_medium|utm_campaign|fbclid|gclid)=", re.I)


def verify_builds_dir(builds_dir: str, registry_path: str) -> int:
    builds_dir = os.path.abspath(builds_dir)
    errors: list[str] = []

    reg = json.load(open(registry_path, "r", encoding="utf-8"))
    floor = int(reg.get("settings", {}).get("min_plugins_floor", 20))

    for req_file in ("repo.json", "plugins.json", "patch_state.json"):
        p = os.path.join(builds_dir, req_file)
        if not os.path.isfile(p):
            errors.append(f"Missing required manifest: {req_file}")

    if errors:
        for e in errors:
            print(f"[FAIL] {e}")
        return 1

    repo_json = json.load(open(os.path.join(builds_dir, "repo.json"), "r", encoding="utf-8"))
    plugins = json.load(open(os.path.join(builds_dir, "plugins.json"), "r", encoding="utf-8"))
    pstate = json.load(open(os.path.join(builds_dir, "patch_state.json"), "r", encoding="utf-8"))

    if not isinstance(repo_json.get("pluginLists"), list) or not repo_json["pluginLists"]:
        errors.append("repo.json missing valid pluginLists")
    if not isinstance(plugins, list) or len(plugins) < floor:
        errors.append(f"plugins.json count {len(plugins) if isinstance(plugins, list) else 'invalid'} < floor {floor}")
    if pstate.get("schema_version") != 2:
        errors.append(f"Unexpected patch_state.json schema_version: {pstate.get('schema_version')!r}")

    seen_internal: set[str] = set()
    seen_files_low: set[str] = set()
    listed_cs3: set[str] = set()
    total_dex = 0

    for item in plugins:
        name = item.get("name") or "?"
        iname = (item.get("internalName") or "").strip()
        if not iname:
            errors.append(f"{name}: missing internalName")
            continue
        if iname in seen_internal:
            errors.append(f"Duplicate internalName: {iname}")
        seen_internal.add(iname)

        if item.get("status") != 1 or item.get("apiVersion") != 1:
            errors.append(f"{name}: invalid status/apiVersion ({item.get('status')}/{item.get('apiVersion')})")
        if not isinstance(item.get("version"), int) or item["version"] < 1:
            errors.append(f"{name}: invalid integer version ({item.get('version')!r})")
        if not (item.get("language") or "").strip():
            errors.append(f"{name}: missing language field")

        for ufield in ("url", "iconUrl"):
            uval = item.get(ufield) or ""
            if uval and (INVISIBLE_CHARS_RE.search(uval) or BAD_QUERY_RE.search(uval)):
                errors.append(f"{name}: dirty {ufield} ({uval})")

        fname = os.path.basename(urllib.parse.unquote(item.get("url") or ""))
        if not fname.endswith(".cs3"):
            errors.append(f"{name}: URL does not point to .cs3 ({item.get('url')})")
            continue
        if fname.lower() in seen_files_low:
            errors.append(f"Case-insensitive filename collision: {fname}")
        seen_files_low.add(fname.lower())
        listed_cs3.add(fname)

        fpath = os.path.join(builds_dir, fname)
        if not os.path.isfile(fpath):
            errors.append(f"{name}: missing binary {fname}")
            continue

        raw = open(fpath, "rb").read()
        if len(raw) != item.get("fileSize"):
            errors.append(f"{name}: fileSize mismatch (json={item.get('fileSize')}, disk={len(raw)})")
        calc_hash = "sha256-" + hashlib.sha256(raw).hexdigest()
        if calc_hash != item.get("fileHash"):
            errors.append(f"{name}: fileHash mismatch")

        try:
            with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
                if zf.testzip() is not None:
                    errors.append(f"{name}: ZIP CRC failed")
                znames = zf.namelist()
                if len(znames) != len(set(znames)):
                    errors.append(f"{name}: duplicate ZIP entries")
                for zi in zf.infolist():
                    if zi.flag_bits & 0x08:
                        errors.append(f"{name}: ZIP data-descriptor flag 0x08 present in {zi.filename}")
                    if zi.filename == "resources.arsc" and zi.compress_type != zipfile.ZIP_STORED:
                        errors.append(f"{name}: resources.arsc is compressed (must be ZIP_STORED)")
                    if zi.filename.startswith(("/", "\\")) or "\\" in zi.filename or ".." in zi.filename.split("/"):
                        errors.append(f"{name}: unsafe ZIP path {zi.filename}")

                dex_files = [n for n in znames if re.fullmatch(r"classes\d*\.dex", n)]
                if "classes.dex" not in dex_files or "manifest.json" not in znames:
                    errors.append(f"{name}: missing classes.dex or manifest.json")
                else:
                    for df in dex_files:
                        verify_dex_integrity(zf.read(df))
                        total_dex += 1
                    mf = json.loads(zf.read("manifest.json").decode("utf-8"))
                    if mf.get("name") != iname:
                        errors.append(f"{name}: manifest.json name ({mf.get('name')}) != internalName ({iname})")
                    cls = (mf.get("pluginClassName") or "").strip()
                    if not cls or any(ch.isspace() for ch in cls):
                        errors.append(f"{name}: invalid pluginClassName ({cls!r})")
        except Exception as exc:
            errors.append(f"{name}: archive/DEX verification error ({exc})")

    disk_cs3 = {fn for fn in os.listdir(builds_dir) if fn.endswith(".cs3")}
    orphans = sorted(disk_cs3 - listed_cs3)
    if orphans:
        errors.append(f"Orphan .cs3 files not in plugins.json: {orphans}")

    if errors:
        print(f"=== POST-BUILD VERIFICATION FAILED ({len(errors)} issue(s)) ===")
        for e in errors:
            print(f"  [FAIL] {e}")
        return 1

    print(
        f"[PASS] Post-Build Verification 100% GREEN: {len(plugins)} plugins, "
        f"{total_dex} ART-verified DEX, 0 orphans, 0 dirty URLs, 0 hash/ZIP mismatches."
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Deep Stream Post-Build Verifier")
    ap.add_argument("--builds-dir", default=os.environ.get("BUILDS_DIR", "builds_out"))
    ap.add_argument("--registry", default="registry.json")
    args = ap.parse_args()
    return verify_builds_dir(args.builds_dir, args.registry)


if __name__ == "__main__":
    raise SystemExit(main())
