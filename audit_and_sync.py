#!/usr/bin/env python3
"""Deep Stream Unified Atomic Sync Engine (Phase 1 + Phase 2 Fortress — Layers 1-7)."""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import gzip
import hashlib
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from typing import Any

from patch_desi_vega import (
    QuarantineError,
    deep_scan_cs3,
    neutralize_cs3_advanced,
    verify_dex_integrity,
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DeepStreamSync/3.0",
    "Accept-Encoding": "gzip, identity",
}
PATCHER_REV = 5
RULES_REV = 4
REPO_OWNER = os.environ.get("GITHUB_REPOSITORY", "rajdeepdevon/Deep-strem")

INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u2060\ufeff]")
TRACKING_PARAMS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "ref",
})


def norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def parse_version(raw: Any) -> tuple[tuple[int, ...], int]:
    """Safely parse int, float, or semver string into (comparable_tuple, cloudstream_int)."""
    if isinstance(raw, bool) or raw is None:
        return ((1,), 1)
    if isinstance(raw, int):
        v = max(0, raw)
        return ((v,), max(1, v))
    nums = [int(x) for x in re.findall(r"\d+", str(raw))]
    if not nums:
        return ((1,), 1)
    return (tuple(nums), max(1, nums[0]))


def clean_url(raw_url: str | None, base_url: str = "") -> str:
    if not raw_url:
        return ""
    cleaned = INVISIBLE_CHARS_RE.sub("", str(raw_url)).strip()
    if not cleaned:
        return ""
    joined = urllib.parse.urljoin(base_url, cleaned) if base_url else cleaned
    parts = urllib.parse.urlsplit(joined)
    if parts.query:
        q = [
            (k, v)
            for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
            if k.lower() not in TRACKING_PARAMS
        ]
        parts = parts._replace(query=urllib.parse.urlencode(q))
    rebuilt = urllib.parse.urlunsplit(parts)
    return urllib.parse.quote(rebuilt, safe=":/?&=%#@+~;,!$'()*")


def _build_headers(url: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    hdrs = dict(HEADERS)
    if extra:
        hdrs.update(extra)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and urllib.parse.urlsplit(url).netloc.lower() == "api.github.com":
        hdrs["Authorization"] = f"Bearer {token}"
    return hdrs


def _maybe_gunzip(data: bytes, content_encoding: str = "") -> bytes:
    if "gzip" in (content_encoding or "").lower() or data[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(data)
        except Exception:
            return data
    return data


def fetch_bytes(
    url: str,
    timeout: int = 30,
    retries: int = 3,
    etag: str | None = None,
) -> tuple[bytes | None, str | None, bool]:
    last_err: Exception | None = None
    extra = {"If-None-Match": etag} if etag else None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=_build_headers(url, extra))
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = _maybe_gunzip(resp.read(), resp.headers.get("Content-Encoding", ""))
                new_etag = resp.headers.get("ETag")
                return raw, new_etag, False
        except urllib.error.HTTPError as e:
            if e.code == 304 and etag:
                return None, etag, True
            last_err = e
            if e.code in (400, 404, 410):
                break
        except Exception as e:
            last_err = e
        if attempt < retries:
            time.sleep(min(2 ** (attempt - 1), 4))
    assert last_err is not None
    raise last_err


def fetch_json(url: str, timeout: int = 25, retries: int = 3) -> Any:
    raw, _, _ = fetch_bytes(url, timeout=timeout, retries=retries)
    assert raw is not None
    return json.loads(raw.decode("utf-8", errors="replace"))


def expand_repo_candidates(url: str) -> list[str]:
    urls = [url]
    if "raw.githubusercontent.com" in url:
        m = re.match(
            r"^(https://raw\.githubusercontent\.com/[^/]+/[^/]+/)(?:refs/heads/)?(builds|main|master)/(repo|plugins)\.json$",
            url,
        )
        if m:
            prefix = m.group(1)
            for b in ("builds", "main", "master"):
                for fname in ("plugins.json", "repo.json"):
                    for candidate in (f"{prefix}{b}/{fname}", f"{prefix}refs/heads/{b}/{fname}"):
                        if candidate not in urls:
                            urls.append(candidate)
    return urls


def fetch_repo_pool(repo_key: str, base_url: str, timeout: int, retries: int) -> tuple[str, list[tuple[dict[str, Any], str]], str | None]:
    last_err = "No valid plugin list returned"
    for try_url in expand_repo_candidates(base_url):
        try:
            data = fetch_json(try_url, timeout=timeout, retries=retries)
            if isinstance(data, dict):
                raw_lists = data.get("pluginLists") or []
                plist_urls = [clean_url(u, try_url) for u in raw_lists if u]
            elif isinstance(data, list):
                plist_urls = [try_url]
            else:
                continue
            if not plist_urls:
                continue
            pool: list[tuple[dict[str, Any], str]] = []
            for plist_url in plist_urls:
                items = data if (isinstance(data, list) and plist_url == try_url) else fetch_json(plist_url, timeout=timeout, retries=retries)
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            pool.append((item, plist_url))
            if pool:
                return repo_key, pool, None
        except Exception as e:
            last_err = str(e)
            continue
    return repo_key, [], f"Unreachable [{repo_key}] ({base_url}): {last_err}"


def match_upstream_entry(pool: list[tuple[dict[str, Any], str]], match_keys: list[str]) -> tuple[dict[str, Any], str] | None:
    norm_keys = [norm(k) for k in match_keys if norm(k)]
    for key in norm_keys:
        matches = [
            (p, src)
            for p, src in pool
            if norm(p.get("internalName")) == key or norm(p.get("name")) == key
        ]
        if matches:
            matches.sort(key=lambda x: parse_version(x[0].get("version"))[0], reverse=True)
            return matches[0]
    return None


def repack_cs3_safe(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zout:
        for name, data in entries.items():
            zi = zipfile.ZipInfo(name)
            zi.compress_type = zipfile.ZIP_STORED if name == "resources.arsc" else zipfile.ZIP_DEFLATED
            zout.writestr(zi, data)
    return buf.getvalue()


def verify_and_normalize_cs3(cs3_bytes: bytes, target_internal_name: str) -> tuple[bytes, dict[str, Any]]:
    if len(cs3_bytes) < 2048:
        raise ValueError(f"Binary too small/corrupt ({len(cs3_bytes)} B)")

    with zipfile.ZipFile(io.BytesIO(cs3_bytes), "r") as zf:
        if zf.testzip() is not None:
            raise ValueError("ZIP CRC integrity check failed")
        names = zf.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate ZIP entries detected")

        for n in names:
            if n.startswith(("/", "\\")) or "\\" in n or ".." in n.split("/"):
                raise ValueError(f"Unsafe ZIP path (Zip-Slip): {n}")

        dex_files = [n for n in names if re.fullmatch(r"classes\d*\.dex", n)]
        if "classes.dex" not in dex_files or "manifest.json" not in names:
            raise ValueError("Missing classes.dex or manifest.json")

        for df in dex_files:
            verify_dex_integrity(zf.read(df))

        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        cls = (manifest.get("pluginClassName") or "").strip()
        if not cls or any(ch.isspace() for ch in cls):
            raise ValueError(f"Invalid pluginClassName: {cls!r}")

        if manifest.get("requiresResources") is True:
            if not any(n == "resources.arsc" or n.startswith("res/") for n in names):
                raise ValueError("requiresResources=true but resources missing")

        needs_repack = (
            manifest.get("name") != target_internal_name
            or any(zi.flag_bits & 0x08 for zi in zf.infolist())
            or any(
                zi.filename == "resources.arsc" and zi.compress_type != zipfile.ZIP_STORED
                for zi in zf.infolist()
            )
        )
        if not needs_repack:
            return cs3_bytes, manifest

        entries = {n: zf.read(n) for n in names}
        manifest["name"] = target_internal_name
        entries["manifest.json"] = json.dumps(manifest, separators=(",", ":")).encode("utf-8")

    repacked = repack_cs3_safe(entries)
    with zipfile.ZipFile(io.BytesIO(repacked), "r") as zchk:
        if zchk.testzip() is not None:
            raise ValueError("Repacked ZIP failed CRC check")
    return repacked, manifest


def load_registry(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        reg = json.load(f)
    repos = reg.get("repos") or {}
    exts = reg.get("extensions") or []
    if not isinstance(repos, dict) or not isinstance(exts, list) or not exts:
        raise ValueError("Invalid registry.json structure")

    seen_ids: set[str] = set()
    seen_files: set[str] = set()
    seen_internal: set[str] = set()
    for ext in exts:
        eid = ext["id"]
        fn_low = ext["filename"].lower()
        iname = ext["internal_name"]
        if ext["repo"] not in repos:
            raise ValueError(f"Extension {eid} references unknown repo {ext['repo']!r}")
        if not ext["filename"].endswith(".cs3"):
            raise ValueError(f"Extension {eid} filename must end with .cs3")
        if eid in seen_ids:
            raise ValueError(f"Duplicate extension id: {eid}")
        if fn_low in seen_files:
            raise ValueError(f"Duplicate filename (case-insensitive): {ext['filename']}")
        if iname in seen_internal:
            raise ValueError(f"Duplicate internal_name: {iname}")
        seen_ids.add(eid)
        seen_files.add(fn_low)
        seen_internal.add(iname)
    return reg


def load_existing_builds(builds_dir: str) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    old_by_file: dict[str, dict[str, Any]] = {}
    pjson = os.path.join(builds_dir, "plugins.json")
    if os.path.isfile(pjson):
        try:
            for item in json.load(open(pjson, "r", encoding="utf-8")):
                if not isinstance(item, dict):
                    continue
                fname = os.path.basename(urllib.parse.unquote(item.get("url") or ""))
                if fname:
                    old_by_file[fname.lower()] = item
        except Exception as e:
            print(f"[WARN] Could not parse existing plugins.json: {e}")

    state_path = os.path.join(builds_dir, "patch_state.json")
    state: dict[str, Any] = {"schema_version": 2, "patcher_rev": 0, "rules_rev": 0, "plugins": {}}
    if os.path.isfile(state_path):
        try:
            loaded = json.load(open(state_path, "r", encoding="utf-8"))
            if isinstance(loaded, dict):
                state.update(loaded)
                if not isinstance(state.get("plugins"), dict):
                    state["plugins"] = {}
        except Exception as e:
            print(f"[WARN] Could not parse existing patch_state.json: {e}")
    return old_by_file, state


def finalize_metadata(
    base_entry: dict[str, Any],
    spec: dict[str, Any],
    manifest: dict[str, Any],
    cs3_bytes: bytes,
    mirrored_url: str,
    plist_url: str = "",
) -> dict[str, Any]:
    out = dict(base_entry)
    _, ver_int = parse_version(out.get("version") or manifest.get("version") or 1)
    out["name"] = spec["name"]
    out["internalName"] = spec["internal_name"]
    out["status"] = 1
    out["apiVersion"] = 1
    out["version"] = ver_int
    out["url"] = mirrored_url
    if not (out.get("language") or "").strip():
        out["language"] = spec.get("default_language", "en")
    if not isinstance(out.get("authors"), list) or not out["authors"]:
        out["authors"] = ["DeepStream"]
    if not isinstance(out.get("tvTypes"), list) or not out["tvTypes"]:
        out["tvTypes"] = ["Movie", "TvSeries"]
    if out.get("iconUrl"):
        out["iconUrl"] = clean_url(out["iconUrl"], plist_url)
    out.pop("sha256", None)
    out.pop("md5", None)
    out["fileHash"] = "sha256-" + hashlib.sha256(cs3_bytes).hexdigest()
    out["fileSize"] = len(cs3_bytes)
    return out


def run_self_test(registry_path: str) -> None:
    print("=== RUNNING INTEGRATED PHASE 1 + PHASE 2 SELF-TEST ===")
    reg = load_registry(registry_path)
    ext_count = len(reg["extensions"])
    assert ext_count >= 32, f"Expected >= 32 locked extensions, got {ext_count}"

    assert parse_version(33) == ((33,), 33)
    assert parse_version("v1.2.3") == ((1, 2, 3), 1)
    assert parse_version(25)[0] > parse_version(22)[0], "Anti-downgrade compare failed"

    dirty = "https://watchdrama.app/icon.png?utm_source=chatgpt.com\u2060&a=1"
    assert clean_url(dirty) == "https://watchdrama.app/icon.png?a=1", clean_url(dirty)

    sample_zip = repack_cs3_safe({
        "resources.arsc": b"RESDATA" * 400,
        "manifest.json": b'{"name":"Test","pluginClassName":"com.test.Main"}',
    })
    with zipfile.ZipFile(io.BytesIO(sample_zip), "r") as zf:
        for zi in zf.infolist():
            assert (zi.flag_bits & 0x08) == 0
            if zi.filename == "resources.arsc":
                assert zi.compress_type == zipfile.ZIP_STORED

    slip_buf = io.BytesIO()
    with zipfile.ZipFile(slip_buf, "w") as zf:
        zf.writestr("../evil.dex", b"x" * 3000)
    try:
        verify_and_normalize_cs3(slip_buf.getvalue(), "Evil")
        raise AssertionError("Zip-Slip was not rejected!")
    except ValueError as e:
        assert "Zip-Slip" in str(e)

    print(f"[PASS] Integrated self-test 100% green ({ext_count} extensions locked, Patcher v{PATCHER_REV}, Rules v{RULES_REV}).")


def main() -> int:
    parser = argparse.ArgumentParser(description="Deep Stream Unified Atomic Sync Engine")
    parser.add_argument("--registry", default="registry.json")
    parser.add_argument("--builds-dir", default=os.environ.get("BUILDS_DIR", "builds_out"))
    parser.add_argument("--report-path", default="health_report.md")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        run_self_test(args.registry)
        return 0

    reg = load_registry(args.registry)
    cfg = reg.get("settings", {})
    timeout = int(cfg.get("http_timeout_sec", 30))
    retries = int(cfg.get("http_retries", 3))
    builds_dir = os.path.abspath(args.builds_dir)
    os.makedirs(builds_dir, exist_ok=True)

    old_by_file, prev_state = load_existing_builds(builds_dir)
    prev_pstate: dict[str, dict[str, Any]] = prev_state.get("plugins", {})
    global_prev_rev = int(prev_state.get("patcher_rev", 0) or 0)

    # Step 1: Parallel fetch of all upstream repositories
    repo_pools: dict[str, list[tuple[dict[str, Any], str]]] = {}
    repo_errors: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(reg["repos"]))) as ex:
        futs = [
            ex.submit(fetch_repo_pool, rk, rurl, timeout, retries)
            for rk, rurl in reg["repos"].items()
        ]
        for fut in concurrent.futures.as_completed(futs):
            rk, pool, err = fut.result()
            repo_pools[rk] = pool
            if err:
                repo_errors.append(err)
                print(f"[WARN] {err}")
            else:
                print(f"[REPO OK] {rk:<10} -> {len(pool)} upstream plugins")

    # Step 2: Per-plugin fault-isolated sync + Anti-Downgrade + Quarantine Gate
    final_plugins: list[dict[str, Any]] = []
    new_pstate: dict[str, dict[str, Any]] = {}
    active_files: set[str] = set()
    stats = {"updated": 0, "hotfix": 0, "patched": 0, "sinks": 0, "cached": 0, "fallback": 0, "quarantined": 0, "anti_downgrade": 0}
    event_logs: list[str] = []
    quarantine_logs: list[str] = []
    plugin_errors: list[str] = []

    for spec in reg["extensions"]:
        eid = spec["id"]
        fname = spec["filename"]
        local_path = os.path.join(builds_dir, fname)
        mirrored_url = f"https://raw.githubusercontent.com/{REPO_OWNER}/builds/{urllib.parse.quote(fname)}"
        old_entry = old_by_file.get(fname.lower())
        pstate = prev_pstate.get(eid, {})

        def use_cached_fallback(reason: str, is_quarantine: bool = False, is_downgrade: bool = False) -> bool:
            if old_entry and os.path.isfile(local_path):
                try:
                    raw = open(local_path, "rb").read()
                    prev_rev = int(pstate.get("patcher_rev", global_prev_rev) or 0)
                    if prev_rev < PATCHER_REV:
                        is_clean_c, _ = deep_scan_cs3(raw)
                        if spec.get("force_smali") or not is_clean_c:
                            raw, rep_c = neutralize_cs3_advanced(raw, spec["internal_name"])
                            stats["sinks"] += rep_c.patched_calls
                            if rep_c.patched_calls > 0:
                                stats["patched"] += 1
                                trig_c = ", ".join(rep_c.triggers_found[:4]) if rep_c.triggers_found else "smali_fortress"
                                event_logs.append(f"`{spec['name']}` (v{old_entry.get('version', '?')}): neutralized {rep_c.patched_calls} sink(s) on cached build [{trig_c}]")
                    verified, mf = verify_and_normalize_cs3(raw, spec["internal_name"])
                    if verified != raw or prev_rev < PATCHER_REV:
                        open(local_path, "wb").write(verified)
                    meta = finalize_metadata(old_entry, spec, mf, verified, mirrored_url)
                    final_plugins.append(meta)
                    active_files.add(fname)
                    new_pstate[eid] = dict(
                        pstate,
                        version=meta["version"],
                        patcher_rev=PATCHER_REV,
                        rules_rev=RULES_REV,
                        patched_sha256=hashlib.sha256(verified).hexdigest(),
                    )
                    if is_quarantine:
                        stats["quarantined"] += 1
                        quarantine_logs.append(f"`{spec['name']}`: quarantined upstream update ({reason}); preserved clean v{meta['version']}")
                        print(f"[QUARANTINE] {spec['name']:<22} -> {reason}")
                    elif is_downgrade:
                        stats["anti_downgrade"] += 1
                        event_logs.append(f"`{spec['name']}`: blocked upstream downgrade ({reason}); kept v{meta['version']}")
                        print(f"[NO-DOWNGRD] {spec['name']:<22} -> {reason}")
                    else:
                        stats["fallback"] += 1
                        plugin_errors.append(f"`{spec['name']}`: preserved cache ({reason})")
                        print(f"[FALLBACK] {spec['name']:<22} -> {reason}")
                    return True
                except Exception as fe:
                    plugin_errors.append(f"`{spec['name']}`: fallback corrupt ({fe})")
            else:
                plugin_errors.append(f"`{spec['name']}`: failed with no cache ({reason})")
            print(f"[ERR] {spec['name']:<22} -> {reason}")
            return False

        try:
            pool = repo_pools.get(spec["repo"], [])
            matched = match_upstream_entry(pool, spec["match"])
            if not matched:
                use_cached_fallback(f"missing in upstream repo '{spec['repo']}'")
                continue

            up_entry, plist_url = matched
            up_url = clean_url(up_entry.get("url"), plist_url)
            if not up_url:
                use_cached_fallback("empty upstream URL")
                continue

            up_ver_tuple, up_ver_int = parse_version(up_entry.get("version"))
            prev_ver_tuple, prev_ver_int = parse_version(pstate.get("version") or (old_entry or {}).get("version"))

            # Anti-Downgrade Guard: never replace a newer working build with an older upstream mirror response
            if old_entry and os.path.isfile(local_path) and up_ver_tuple < prev_ver_tuple:
                use_cached_fallback(f"upstream v{up_ver_int} < cached v{prev_ver_int}", is_downgrade=True)
                continue

            prev_rev = int(pstate.get("patcher_rev", global_prev_rev) or 0)
            prev_rules = int(pstate.get("rules_rev", 0) or 0)
            force_reprocess = (prev_rev < PATCHER_REV) or (prev_rules < RULES_REV) or (not os.path.isfile(local_path))

            cond_etag = None if force_reprocess else pstate.get("etag")
            raw_bytes, new_etag, not_modified = fetch_bytes(up_url, timeout=max(timeout, 35), retries=retries, etag=cond_etag)

            if not_modified and old_entry and os.path.isfile(local_path) and not force_reprocess:
                cached_raw = open(local_path, "rb").read()
                verified, mf = verify_and_normalize_cs3(cached_raw, spec["internal_name"])
                if verified != cached_raw:
                    open(local_path, "wb").write(verified)
                meta = finalize_metadata(up_entry, spec, mf, verified, mirrored_url, plist_url)
                final_plugins.append(meta)
                active_files.add(fname)
                new_pstate[eid] = dict(pstate, version=up_ver_int, etag=new_etag or cond_etag)
                stats["cached"] += 1
                print(f"[CACHED 304] {spec['name']:<22} v{up_ver_int}")
                continue

            assert raw_bytes is not None
            up_sha = hashlib.sha256(raw_bytes).hexdigest()
            same_upstream_hash = bool(pstate.get("upstream_sha256") and pstate.get("upstream_sha256") == up_sha)

            if same_upstream_hash and old_entry and os.path.isfile(local_path) and not force_reprocess:
                cached_raw = open(local_path, "rb").read()
                verified, mf = verify_and_normalize_cs3(cached_raw, spec["internal_name"])
                if verified != cached_raw:
                    open(local_path, "wb").write(verified)
                meta = finalize_metadata(up_entry, spec, mf, verified, mirrored_url, plist_url)
                final_plugins.append(meta)
                active_files.add(fname)
                new_pstate[eid] = {
                    "version": up_ver_int,
                    "upstream_sha256": up_sha,
                    "upstream_size": len(raw_bytes),
                    "etag": new_etag,
                    "patcher_rev": PATCHER_REV,
                    "rules_rev": RULES_REV,
                    "patched_sha256": hashlib.sha256(verified).hexdigest(),
                }
                stats["cached"] += 1
                print(f"[CACHED SHA] {spec['name']:<22} v{up_ver_int}")
                continue

            is_hotfix = (
                bool(pstate.get("upstream_sha256"))
                and pstate.get("upstream_sha256") != up_sha
                and up_ver_tuple == prev_ver_tuple
            )

            # Deep Multi-Asset + Obfuscation Scan & Patch-First Fortress
            is_clean, hits = deep_scan_cs3(raw_bytes)
            processed = raw_bytes
            was_patched = False
            sinks_removed = 0

            if spec.get("force_smali") or not is_clean:
                processed, prep = neutralize_cs3_advanced(raw_bytes, spec["internal_name"])
                sinks_removed = prep.patched_calls
                stats["sinks"] += sinks_removed
                if sinks_removed > 0:
                    was_patched = True
                    stats["patched"] += 1
                    trig_txt = ", ".join(prep.triggers_found[:4]) if prep.triggers_found else ", ".join(hits[:4])
                    event_logs.append(f"`{spec['name']}` (v{up_ver_int}): neutralized {sinks_removed} sink(s) [{trig_txt}]")

            verified_bytes, manifest = verify_and_normalize_cs3(processed, spec["internal_name"])
            with open(local_path, "wb") as out_f:
                out_f.write(verified_bytes)

            meta = finalize_metadata(up_entry, spec, manifest, verified_bytes, mirrored_url, plist_url)
            final_plugins.append(meta)
            active_files.add(fname)
            new_pstate[eid] = {
                "version": up_ver_int,
                "upstream_sha256": up_sha,
                "upstream_size": len(raw_bytes),
                "etag": new_etag,
                "patcher_rev": PATCHER_REV,
                "rules_rev": RULES_REV,
                "patched_sha256": hashlib.sha256(verified_bytes).hexdigest(),
            }
            if is_hotfix:
                stats["hotfix"] += 1
                event_logs.append(f"`{spec['name']}` (v{up_ver_int}): silent same-version hotfix synced")
            else:
                stats["updated"] += 1
            tag = f"PATCH:{sinks_removed}" if was_patched else "CLEAN"
            print(f"[{tag:<8}] {spec['name']:<22} v{up_ver_int} | {len(verified_bytes)//1024} KB")
        except QuarantineError as qe:
            use_cached_fallback(str(qe), is_quarantine=True)
        except Exception as e:
            use_cached_fallback(str(e))

    # Step 3: Dynamic Circuit Breaker
    prev_count = len(old_by_file)
    floor = int(cfg.get("min_plugins_floor", 20))
    max_drop = float(cfg.get("max_drop_ratio", 0.20))
    min_required = max(floor, int(prev_count * (1.0 - max_drop))) if prev_count >= floor else floor
    if len(final_plugins) < min_required:
        print(f"[CIRCUIT BREAKER] Only {len(final_plugins)}/{len(reg['extensions'])} plugins passed (min required: {min_required}). Failing CI!")
        return 1

    assert len(final_plugins) == len({p["internalName"] for p in final_plugins}), "Duplicate internalName detected!"
    assert len(active_files) == len({f.lower() for f in active_files}), "Case-insensitive filename collision!"

    for fn in os.listdir(builds_dir):
        if fn.endswith(".cs3") and fn not in active_files:
            os.remove(os.path.join(builds_dir, fn))

    final_plugins.sort(key=lambda x: (x.get("name") or "").lower())
    with open(os.path.join(builds_dir, "plugins.json"), "w", encoding="utf-8") as f:
        json.dump(final_plugins, f, indent=2, ensure_ascii=False)
        f.write("\n")

    with open(os.path.join(builds_dir, "patch_state.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "schema_version": 2,
                "patcher_rev": PATCHER_REV,
                "rules_rev": RULES_REV,
                "plugins": new_pstate,
            },
            f,
            indent=2,
            sort_keys=True,
        )
        f.write("\n")

    rmeta = reg["repo_meta"]
    repo_manifest = {
        "name": rmeta["name"],
        "description": rmeta["description"],
        "manifestVersion": rmeta.get("manifestVersion", 1),
        "iconUrl": f"https://raw.githubusercontent.com/{REPO_OWNER}/{rmeta['icon_path']}",
        "pluginLists": [
            f"https://raw.githubusercontent.com/{REPO_OWNER}/builds/plugins.json"
        ],
    }
    with open(os.path.join(builds_dir, "repo.json"), "w", encoding="utf-8") as f:
        json.dump(repo_manifest, f, indent=2)
        f.write("\n")

    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    report = [
        "# Deep Stream Auto-Audit Report",
        f"- **Last Sync:** {now_utc}",
        f"- **Active Clean Mirrored Plugins:** {len(final_plugins)} / {len(reg['extensions'])}",
        f"- **Smali Fortress Revision:** v{PATCHER_REV} (Smali 3.0.10 | Rules v{RULES_REV})",
        (
            f"- **Sync Breakdown:** Updated `{stats['updated']}` | Hotfixes `{stats['hotfix']}` | "
            f"Neutralized `{stats['sinks']}` sinks across `{stats['patched']}` plugins | "
            f"Anti-Downgrade `{stats['anti_downgrade']}` | Quarantined `{stats['quarantined']}` | "
            f"Cached `{stats['cached']}` | Fallbacks `{stats['fallback']}`"
        ),
        "",
        "## Active Extensions",
    ]
    for p in final_plugins:
        report.append(f"- `{p['name']}` (v{p['version']}, `{p['language']}`, {p['fileSize'] // 1024} KB)")
    if quarantine_logs:
        report += ["", "## Quarantined Adversarial Updates"] + [f"- {q}" for q in quarantine_logs]
    if event_logs:
        report += ["", "## Neutralization, Hotfix & Anti-Downgrade Events"] + [f"- {e}" for e in event_logs]
    if plugin_errors:
        report += ["", "## Plugin Fallbacks & Warnings"] + [f"- {e}" for e in plugin_errors]
    if repo_errors:
        report += ["", "## Upstream Repo Warnings"] + [f"- {e}" for e in repo_errors]

    report_text = "\n".join(report) + "\n"
    if not args.dry_run:
        with open(args.report_path, "w", encoding="utf-8") as f:
            f.write(report_text)
    else:
        with open(os.path.join(builds_dir, "health_report_dryrun.md"), "w", encoding="utf-8") as f:
            f.write(report_text)

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as sf:
            sf.write(report_text)

    print(f"\nDONE! {len(final_plugins)}/{len(reg['extensions'])} clean plugins verified (Neutralized {stats['sinks']} sinks).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
