import os, io, re, json, zipfile, subprocess, urllib.request

TOOLS_DIR = "/tmp/smali_tools"
BAKSMALI_JAR = os.path.join(TOOLS_DIR, "baksmali-2.5.2.jar")
SMALI_JAR = os.path.join(TOOLS_DIR, "smali-2.5.2.jar")

def ensure_smali_tools():
    os.makedirs(TOOLS_DIR, exist_ok=True)
    urls = {
        BAKSMALI_JAR: "https://bitbucket.org/JesusFreke/smali/downloads/baksmali-2.5.2.jar",
        SMALI_JAR: "https://bitbucket.org/JesusFreke/smali/downloads/smali-2.5.2.jar",
    }
    for path, url in urls.items():
        if not os.path.exists(path) or os.path.getsize(path) < 100000:
            urllib.request.urlretrieve(url, path)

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

    patched_methods = 0
    show_re = re.compile(
        r"^(\s*)invoke-virtual \{[^}]+\}, L[^;]+;->show\(\)(V|Landroid/app/AlertDialog;|Landroidx/appcompat/app/AlertDialog;)\s*$"
    )
    move_res_re = re.compile(r"^(\s*)move-result-object ([vp]\d+)\s*$")

    for root, _, files in os.walk(smali_dir):
        for fn in files:
            if not fn.endswith(".smali"):
                continue
            fp = os.path.join(root, fn)
            txt = open(fp, encoding="utf-8", errors="ignore").read()
            low = txt.lower()
            if not any(k in low for k in ("need help with a plugin", "join desi repo", "join telegram", "join discord", "t.me/", "discord.gg/")):
                continue

            lines = txt.splitlines()
            new_lines = []
            i = 0
            file_changed = False
            while i < len(lines):
                m = show_re.match(lines[i])
                if m:
                    indent, ret_type = m.group(1), m.group(2)
                    file_changed = True
                    patched_methods += 1
                    if ret_type != "V" and i + 1 < len(lines):
                        mr = move_res_re.match(lines[i + 1])
                        if mr:
                            new_lines.append(f"{mr.group(1)}const/16 {mr.group(2)}, 0x0")
                            i += 2
                            continue
                    i += 1
                    continue
                new_lines.append(lines[i])
                i += 1

            if file_changed:
                with open(fp, "w", encoding="utf-8") as wf:
                    wf.write("\n".join(new_lines) + "\n")

    if patched_methods == 0:
        print(f"[SMALI CLEAN] No active popup show() call in {target_internal_name}; kept clean!")
        return cs3_bytes
    subprocess.run(["java", "-jar", SMALI_JAR, "a", smali_dir, "-o", out_dex], check=True)

    mf = json.loads(entries["manifest.json"].decode("utf-8"))
    mf["name"] = target_internal_name
    entries["manifest.json"] = json.dumps(mf, separators=(",", ":")).encode("utf-8")
    entries["classes.dex"] = open(out_dex, "rb").read()

    out_buf = io.BytesIO()
    with zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)
    print(f"[SMALI PATCHED] Neutralized {patched_methods} popup dialog(s) in {target_internal_name}!")
    return out_buf.getvalue()
