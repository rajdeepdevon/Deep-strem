#!/usr/bin/env python3
import os, re, sys, json, time, hashlib, datetime, urllib.request, urllib.parse
from patch_desi_vega import neutralize_desi_cs3

PHISHER_REPO_URL = "https://raw.githubusercontent.com/phisher98/cloudstream-extensions-phisher/refs/heads/builds/repo.json"
DESI_PLUGINS_URL = "https://raw.githubusercontent.com/Faisal0786/Desi/builds/plugins.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
JOBS = [
    ("phisher", "moviebox", "MovieBox", "Phisher", "MovieBoxPhisher"),
    ("phisher", "uhdmovies", "UHDMovies", "Phisher", "UHDmoviesProvider"),
    ("phisher", "vegamovies", "VegaMovies", "Phisher", "VegaMoviesPhisher"),
    ("phisher", "streamplay", "StreamPlay", "Phisher", "StreamPlay"),
    ("phisher", "superstream", "SuperStream", "Phisher", "SuperStream"),
    ("phisher", "hianime", "HiAnime", "Phisher", "HiAnime"),
    ("desi", "watchdrama", "WatchDrama", "Desi", "WatchDrama"),
]

def norm(s): return re.sub(r"[^a-z0-9]", "", (s or "").lower())

def http_get(url, timeout=35, retries=3):
    last = None
    for i in range(1, retries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as r:
                return r.read()
        except Exception as e:
            last = e
            if i < retries: time.sleep(i)
    raise last

def match_plugin(pool, key_norm):
    for p in pool:
        if norm(p.get("internalName")) == key_norm or norm(p.get("name")) == key_norm: return p
    for p in pool:
        if norm(p.get("internalName")) == key_norm + "provider" or norm(p.get("name")) == key_norm + "provider": return p
    cands = [p for p in pool if norm(p.get("internalName")).startswith(key_norm) or norm(p.get("name")).startswith(key_norm)]
    return sorted(cands, key=lambda x: len(norm(x.get("internalName") or x.get("name"))))[0] if cands else None

def main():
    bdir = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("BUILDS_DIR", "builds_out"))
    pjson_path = os.path.join(bdir, "plugins.json")
    kept = json.load(open(pjson_path, encoding="utf-8"))
    base_url = next((p["url"].rsplit("/", 1)[0] for p in kept if p.get("url", "").startswith("http")),
                    "https://raw.githubusercontent.com/rajdeepdevon/Deep-strem/builds")

    cache = json.load(open("/tmp/elite_cache.json", encoding="utf-8")) if os.path.exists("/tmp/elite_cache.json") else {}
    prev_rev, cur_rev, cached_map = int(cache.get("prev_patcher_rev", 0)), int(cache.get("patcher_rev", 4)), cache.get("plugins", {})
    existing_ids = {p.get("internalName") for p in kept}

    pools = {"phisher": [], "desi": []}
    try:
        repo = json.loads(http_get(PHISHER_REPO_URL).decode("utf-8"))
        for u in repo.get("pluginLists") or []:
            pools["phisher"].extend(json.loads(http_get(u).decode("utf-8")))
    except Exception as e:
        print(f"[OUTAGE WARN] Phisher98 unreachable: {e}")
    try:
        pools["desi"] = json.loads(http_get(DESI_PLUGINS_URL).decode("utf-8"))
    except Exception as e:
        print(f"[OUTAGE WARN] Desi unreachable: {e}")

    for src_key, key_norm, disp_base, src_tag, fb_id in JOBS:
        cached_p = cached_map.get(fb_id)
        target_fn = f"{fb_id}.cs3"
        target_path = os.path.join(bdir, target_fn)
        try:
            entry = match_plugin(pools[src_key], key_norm)
            if not entry:
                raise RuntimeError(f"Upstream missing: {disp_base}")
            target_id = fb_id
            target_name = f"{disp_base} ({src_tag})" if (src_tag == "Phisher" and key_norm in ("moviebox", "vegamovies")) else (entry.get("name") or disp_base)
            up_ver = int(entry.get("version") or 1)
            old_ver = int(cached_p.get("version") or -1) if cached_p else -1

            if cached_p and prev_rev >= cur_rev and old_ver >= up_ver and os.path.exists(target_path):
                raw = open(target_path, "rb").read()
                new_entry = dict(cached_p)
                new_entry.update({"url": f"{base_url}/{urllib.parse.quote(target_fn)}", "fileSize": len(raw), "fileHash": "sha256-" + hashlib.sha256(raw).hexdigest()})
                kept.append(new_entry)
                existing_ids.add(target_id)
                print(f"[CACHED OK] {target_name:22} v{old_ver}")
                continue

            patched = neutralize_desi_cs3(http_get(entry["url"], 40), target_id)
            open(target_path, "wb").write(patched)
            new_entry = dict(entry)
            new_entry.update({
                "name": target_name, "internalName": target_id, "status": 1, "apiVersion": 1, "version": up_ver,
                "url": f"{base_url}/{urllib.parse.quote(target_fn)}",
                "fileSize": len(patched), "fileHash": "sha256-" + hashlib.sha256(patched).hexdigest(),
            })
            kept.append(new_entry)
            existing_ids.add(target_id)
            print(f"[PASS] {target_name:24} v{up_ver} | SHA256: {new_entry['fileHash'][:19]}... | ART_OK")
        except Exception as e:
            if cached_p and os.path.exists(target_path):
                raw = open(target_path, "rb").read()
                fb = dict(cached_p)
                fb.update({"url": f"{base_url}/{urllib.parse.quote(target_fn)}", "fileSize": len(raw), "fileHash": "sha256-" + hashlib.sha256(raw).hexdigest()})
                kept.append(fb)
                existing_ids.add(fb.get("internalName", fb_id))
                print(f"[OUTAGE SHIELD] Preserved cached {fb.get('name')} ({e})")
            else:
                raise

    active_cs3 = {os.path.basename(urllib.parse.unquote(x["url"])) for x in kept}
    for fn in os.listdir(bdir):
        if fn.endswith(".cs3") and fn not in active_cs3:
            os.remove(os.path.join(bdir, fn))

    assert len(kept) == len({x["internalName"] for x in kept}), "Duplicate internalName!"
    kept.sort(key=lambda x: (x.get("name") or "").lower())
    open(pjson_path, "w", encoding="utf-8").write(json.dumps(kept, indent=2, ensure_ascii=False) + "\n")

    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    rep = ["# Deep Stream Auto-Audit Report", f"- **Last Sync:** {now_utc}", f"- **Active Clean Mirrored Plugins:** {len(kept)}", f"- **Smali Shield Revision:** v{cur_rev}", "", "## Active Extensions"]
    rep += [f"- `{p.get('name')}` (v{p.get('version', '?')})" for p in kept]
    open("health_report.md", "w", encoding="utf-8").write("\n".join(rep) + "\n")
    print(f"DONE ELITE BUILD: {len(kept)} clean plugins.")

if __name__ == "__main__":
    main()
