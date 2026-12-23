#!/usr/bin/env python3
"""从旧电脑导出的 zip 里取出工作流，由“团队进度”面板调用。只取出来放好，不安装。最后一行输出 JSON。
python3 import.py --now 版本 --panel 面板版本                      找“下载”里最新、能用的一份
python3 import.py --now 版本 --panel 面板版本 --file 名字 --to 文件夹   把那份里的工作流放到文件夹
--now：这台电脑现在的工作流版本，没有就留空。"""
import argparse, glob, hashlib, json, os, re, shutil, subprocess, sys, tempfile, unicodedata, zipfile

a = argparse.ArgumentParser(); [a.add_argument(f"--{k}", default="") for k in ("now", "panel", "file", "to")]; a = a.parse_args()
DOWN = os.path.expanduser("~/Downloads"); INSIDE = re.compile(r"^(?:[^/]+/)?team-board/(kit/.+|orca-plugin\.json)$")
NEED = ("version", ".source", "bots.json", "team/bin/card.py", "team/bin/modelrouter.py", "team/models.json"); MAX = 300e6
def out(**x): print(json.dumps(x, ensure_ascii=False)); sys.exit(0 if x.get("ok") else 1)
num = lambda v: [int(x) for x in re.findall(r"\d+", v)]

def machine():
    hw = subprocess.run(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, text=True).stdout
    m = re.search(r'IOPlatformUUID" = "([^"]+)', hw); return m and hashlib.sha256(m[1].encode()).hexdigest()

def look(f):
    """看一份 zip。不是这个面板导出的就返回 None。"""
    try:
        with zipfile.ZipFile(f) as z:
            have = {m[1]: i for i in z.infolist() if not i.is_dir() for m in [INSIDE.match(i.filename)] if m}
            if any(f"kit/{n}" not in have for n in NEED) or any(".." in n.split("/") for n in have) or sum(i.file_size for i in have.values()) > MAX: return None
            text = lambda n: z.read(have[n]).decode("utf-8").strip()
            v = text("kit/version")
            if not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", v): return None
            mine = text("kit/.source") == machine() and os.environ.get("WORKFLOW_TEST") != "1"
            panel = json.loads(text("orca-plugin.json")).get("version", "") if "orca-plugin.json" in have else ""
            return {"file": os.path.basename(f), "version": v, "why": "mine" if mine else "old" if a.now and v < a.now else "same" if v == a.now else None, "panel": num(panel) > num(a.panel)}, have
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, AttributeError): return None

def main():
    if a.file:
        if os.path.basename(a.file) != a.file: out(ok=False, error="文件名不对")
        f = os.path.join(DOWN, a.file); r = look(f)
        if not r: out(ok=False, error="这个文件打不开，或者不是从“团队进度”导出的")
        info, have = r
        if info["why"] in ("mine", "old"): out(ok=False, error="这份就是这台电脑导出的，不用导入" if info["why"] == "mine" else "这份比现在用的旧，没有导入")
        up = os.path.dirname(os.path.abspath(a.to)); os.makedirs(up, exist_ok=True); tmp = tempfile.mkdtemp(prefix=".kit-", dir=up)
        try:  # 先在旁边放齐，再一次换上；中途失败时原来的还在
            with zipfile.ZipFile(f) as z:
                for n, i in have.items():
                    if not n.startswith("kit/"): continue
                    d = os.path.join(tmp, n); os.makedirs(os.path.dirname(d), exist_ok=True)
                    with z.open(i) as s, open(d, "wb") as t: shutil.copyfileobj(s, t)
            if os.path.isdir(a.to): os.rename(a.to, os.path.join(tmp, "old"))
            os.rename(os.path.join(tmp, "kit"), a.to)
        finally: shutil.rmtree(tmp, ignore_errors=True)
        out(ok=True, **info)
    os.listdir(DOWN)  # 没有权限时在这里就报出来
    fs = [f for f in glob.glob(f"{DOWN}/*.zip") if unicodedata.normalize("NFC", os.path.basename(f)).startswith("Orca工作流")]
    found = sorted((r[0] for r in map(look, fs) if r), key=lambda x: x["version"], reverse=True)
    out(ok=True, best=next((x for x in found if not x["why"]), found[0] if found else None), broken=len(fs) - len(found))

try: main()
except PermissionError: out(ok=False, error="读不到“下载”文件夹。在系统设置的“隐私与安全性”里，允许 Orca 访问“下载”文件夹。")
except (OSError, zipfile.BadZipFile) as e: out(ok=False, error=f"没能取出工作流：{e}")
