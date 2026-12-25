#!/usr/bin/env python3
"""自检：这台电脑能不能跑整套工作流。只检查，不改设置，不调用模型，不花额度。Windows 和 Mac 都能用。
python3 doctor.py        Windows 用 py doctor.py。把输出整段发回来就能排查。"""
import json, os, re, shutil, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path
sys.dont_write_bytecode = True
import plat
H, TEAM = plat.H, f"{plat.H}/.orca/team"; bad = []
ME = os.path.basename(H)
hide = lambda t: str(t).replace(H, "~").replace(H.replace("\\", "/"), "~").replace(ME, "我") if len(ME) > 2 else str(t)

def check(name, fn):
    t = time.time()
    try: ok, say = True, fn()
    except Exception as e: ok, say = False, f"{type(e).__name__}: {e}"
    if not ok: bad.append(name)
    print(f"{'好  ' if ok else '不行'} {name}（{time.time() - t:.1f} 秒）{hide(say or '')[:300]}", flush=True)
def sh(*a, t=40, **k):
    p = subprocess.run(a, capture_output=True, text=True, timeout=t, **k)
    if p.returncode: raise RuntimeError(f"退出码 {p.returncode}：{(p.stderr or p.stdout).strip()[-200:]}")
    return p.stdout.strip()
def need(x, why):
    if not x: raise RuntimeError(why)
    return x

print(f"系统 {sys.platform}，Python {sys.version.split()[0]}，中文测试：汪参谋")
check("Python 够新", lambda: need(sys.version_info >= (3, 9), "要 3.9 以上") and "")
check("Orca 的设置文件夹", lambda: need(os.path.isdir(plat.DATA), f"没有 {plat.DATA}") and plat.DATA)
def bots():
    db = Path(plat.DATA, "profiles/local-default/profile-state.db")
    for flag in ("mode=ro", "mode=ro&immutable=1"):
        try: rows = sqlite3.connect(f"{db.as_uri()}?{flag}", uri=True, timeout=2).execute("select payload from profile_state_documents where domain in ('bots','botsNewerAgents')").fetchall(); break
        except sqlite3.OperationalError:
            if flag != "mode=ro": raise
    return f"{sum(len(json.loads(p)) for (p,) in rows)} 个 bot"
check("读 bot 的模型设置", bots)
check("OpenCode 账号", lambda: f"{len(need(list(Path(plat.DATA, 'managed-data-accounts/opencode').glob('*/data')), '还没登录'))} 个")
check("orca 命令", lambda: f"{len(json.loads(sh('orca', 'bot', 'list', '--json'))['result']['bots'])} 个 bot，{shutil.which('orca')}")
for c in ("git", "node", "claude", "agy"): check(f"{c} 命令", lambda: need(shutil.which(c), "找不到") and sh(c, "--version").split("\n")[0] + "，" + shutil.which(c))

sys.path.insert(0, f"{TEAM}/bin")
try: import modelrouter as mr
except Exception as e: mr = None; bad.append("流程脚本"); print(f"不行 流程脚本读不进来，工作流可能还没装：{hide(e)}")
if mr:
    check("OpenCode 命令", lambda: sh(mr.OPENCODE_BIN, "--version") + "，" + mr.OPENCODE_BIN)
    check("OpenCode 数据文件夹", lambda: need(os.path.isdir(mr.OPENCODE_ENV["XDG_DATA_HOME"]), "没有 " + mr.OPENCODE_ENV["XDG_DATA_HOME"]) and "")
    check("bash 能跑验收命令", lambda: need(sh(need(mr.bash(), "找不到 Git 自带的 bash"), "-c", "echo 汪参谋 | grep -q 参谋 && echo 好") == "好", "中文或管道不对") and mr.bash())
    def locks():
        f = os.path.join(tempfile.mkdtemp(prefix="wf-doctor-"), "锁"); a, b = open(f, "a"), open(f, "a")
        need(mr.lock(a, False), "第一次就锁不上"); need(not mr.lock(b, False), "同一把锁被拿了两次"); a.close(); need(mr.lock(b, False), "放开后还是锁着"); b.close(); shutil.rmtree(os.path.dirname(f))
    check("文件锁", locks)
    def tree():
        code = "import subprocess,sys,time; p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); print(p.pid,flush=True); time.sleep(60)"
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, start_new_session=True); kid = int(p.stdout.readline())
        if mr.WIN: mr.kill_tree(p.pid)
        else: os.killpg(p.pid, 9)
        p.wait(10); time.sleep(0.5)
        out = subprocess.run(["tasklist", "/FI", f"PID eq {kid}"] if mr.WIN else ["ps", "-o", "stat=", "-p", str(kid)], capture_output=True, text=True, errors="replace").stdout
        need(not re.search(rf"\b{kid}\b", out) if mr.WIN else out.strip()[:1] in ("", "Z"), "子进程没停掉")
    check("能停掉整组进程", tree)
    check("进度表", lambda: sh(sys.executable, f"{TEAM}/bin/card.py", "board").split("\n")[0])
    check("模型状态", lambda: f"{len(sh(sys.executable, f'{TEAM}/bin/modelrouter.py', 'status').splitlines())} 个额度池")
print("\n全部正常。" if not bad else f"\n有 {len(bad)} 项不行：{'、'.join(bad)}"); sys.exit(bool(bad))
