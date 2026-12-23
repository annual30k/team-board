#!/usr/bin/env python3
"""在新电脑上安装或更新工作流，由“团队进度”面板调用，也能在终端直接跑。可以重复运行。
python3 install.py [--check] [--kit 工作流文件夹] [--vault 知识库路径]    最后一行输出 JSON
会先备份要覆盖的文件；不碰任务、记忆、项目和已有的专案规则。"""
import glob, hashlib, json, os, re, shutil, subprocess, sys, time

P = sys.argv[sys.argv.index("--kit") + 1] if "--kit" in sys.argv else os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "kit"); H = os.path.expanduser("~")
ORCA, TEAM, MARK = f"{H}/.orca", f"{H}/.orca/team", f"{H}/.orca/team/state/workflow-version"
CHECK = "--check" in sys.argv
BACK = f"{TEAM}/backups/{time.strftime('%Y%m%d-%H%M%S')}-安装前"
todo = []
read = lambda f: open(f, encoding="utf-8").read()

def sh(*a, t=60):
    try:
        p = subprocess.run(a, capture_output=True, text=True, timeout=t); return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e: return 1, "", str(e)
def orca(*a, t=60):
    _, out, err = sh("orca", *a, "--json", t=t)
    try: return json.loads(out)
    except ValueError: return {"ok": False, "error": {"message": (err or out).strip()[:300]}}
def put(f, text, x=False):
    if os.path.exists(f):
        if read(f) == text: return
        b = os.path.join(BACK, os.path.relpath(f, H)); os.makedirs(os.path.dirname(b), exist_ok=True); shutil.copy2(f, b)
    os.makedirs(os.path.dirname(f), exist_ok=True); open(f, "w", encoding="utf-8").write(text)
    if x: os.chmod(f, 0o755)
def tree(src, dst, fill=lambda t: t):
    """逐个文件放过去；目标里多出来的文件不动。"""
    for f in glob.glob(f"{src}/**/*", recursive=True):
        if os.path.isfile(f):
            d = os.path.join(dst, os.path.relpath(f, src))
            try: put(d, fill(read(f)))
            except UnicodeDecodeError: os.makedirs(os.path.dirname(d), exist_ok=True); shutil.copy(f, d)

def same_machine():
    hw = sh("ioreg", "-rd1", "-c", "IOPlatformExpertDevice")[1]; m = re.search(r'IOPlatformUUID" = "([^"]+)', hw)
    return m and hashlib.sha256(m[1].encode()).hexdigest() == read(f"{P}/.source").strip()

def out(**x): print(json.dumps(x, ensure_ascii=False)); sys.exit(0 if x.get("ok", True) else 1)

def oc_bin(): return next((x for x in (shutil.which("opencode"), f"{H}/orca-opencode2/node_modules/.bin/opencode") if x and os.path.exists(x)), None)
def oc_data(): return sorted(glob.glob(f"{H}/Library/Application Support/orca/managed-data-accounts/opencode/*/data"), key=os.path.getmtime)

def status():
    """还差什么。tools 里每一项：名字、有没有、怎么装。"""
    want = json.load(open(f"{P}/bots.json", encoding="utf-8")); r = orca("bot", "list")
    have = {b["name"]: b["id"] for b in (r.get("result") or {}).get("bots", [])} if r.get("ok") else {}
    dirs = {json.load(open(f))["id"]: os.path.dirname(f) for f in glob.glob(f"{ORCA}/bots/*/bot.json")}
    ready = {n: dirs[i] for n, i in have.items() if i in dirs}
    tools = [("Git", shutil.which("git"), "xcode-select --install"), ("Node.js", shutil.which("node"), "brew install node"),
             ("Claude Code", shutil.which("claude"), "npm install -g @anthropic-ai/claude-code"), ("Antigravity 命令行 agy", shutil.which("agy"), ""),
             ("OpenCode", oc_bin(), "mkdir -p ~/orca-opencode2 && cd ~/orca-opencode2 && npm install @opencode/cli")]
    return {"tools": [{"name": n, "ok": bool(x), "cmd": c} for n, x, c in tools], "login": bool(oc_data()),
            "orca": None if r.get("ok") else str((r.get("error") or {}).get("message"))[:200],
            "bots": [{"name": b["name"], "agent": b["agent"], "ok": b["name"] in ready} for b in want],
            "vault": next((v for v in (f"{H}/Obsidian/Workspace",) if os.path.isdir(v)), None)}, want, have, dirs

def main():
    if same_machine() and os.environ.get("WORKFLOW_TEST") != "1": out(ok=False, same=True, error="这就是导出的那台电脑，不用装，什么都没改。")
    s, want, have, dirs = status()
    if CHECK: out(ok=True, **s)
    if s["orca"]: out(ok=False, error="连不上 Orca：" + s["orca"])
    miss = [b["name"] for b in s["bots"] if not b["ok"]]
    if miss: out(ok=False, error="还缺 bot：" + "、".join(miss))
    lack = [x["name"] for x in s["tools"] if not x["ok"]]
    if lack: out(ok=False, error="还没装：" + "、".join(lack))
    if not s["login"]: out(ok=False, error="还没在 Orca 里登录 OpenCode 账号")
    ds = oc_data(); oc, data = oc_bin(), ds[-1]
    if len(ds) > 1: todo.append(f"有 {len(ds)} 个 OpenCode 账号，用了最近登录的那个")
    vault = sys.argv[sys.argv.index("--vault") + 1] if "--vault" in sys.argv else f"{H}/Obsidian/Workspace"
    vault = os.path.abspath(os.path.expanduser(vault))
    if not os.path.isdir(vault): todo.append("没有知识库，bot 查不了以前的记录，别的不影响")
    def fill(t):
        t = re.sub(r"\{\{BOT:(.+?)\}\}", lambda m: have[m[1]], t)
        for k, v in (("OPENCODE_BIN", oc), ("OPENCODE_DATA", data), ("VAULT", vault)): t = t.replace("{{" + k + "}}", v)
        return t
    # 先记下“没装完”，装到一半断了，面板会接着让装；全部做完才去掉
    os.makedirs(f"{TEAM}/state", exist_ok=True)
    if not os.path.exists(MARK): open(MARK + ".half", "w").close()
    # 脚本和团队文件
    for d in ("tasks", "worklog", "state", "projects", "backups", "souls"): os.makedirs(f"{TEAM}/{d}", exist_ok=True)
    for f in ("card.py", "modelrouter.py", "test_card.py"): put(f"{TEAM}/bin/{f}", fill(read(f"{P}/team/bin/{f}")), True)
    for n in ("card", "modelrouter"):
        l = f"{TEAM}/bin/{n}"
        if not os.path.lexists(l): os.symlink(f"{TEAM}/bin/{n}.py", l)
    new, old = json.loads(fill(read(f"{P}/team/models.json"))), {}
    try: old = json.loads(read(f"{TEAM}/models.json"))
    except (OSError, ValueError): pass
    for n, x in (old.get("roles") or {}).items():  # 这台电脑上在面板里选过的备用顺序、自己加的 bot 都留着
        if n not in new["roles"]: new["roles"][n] = x
        elif "backups" in x: new["roles"][n]["backups"] = [b for b in x["backups"] if b in new["candidates"]]
    put(f"{TEAM}/models.json", json.dumps(new, ensure_ascii=False, indent=1) + "\n")
    put(f"{TEAM}/TEAM.md", read(f"{P}/team/TEAM.md")); put(f"{TEAM}/souls/kb-知识库.md", fill(read(f"{P}/team/souls/kb-知识库.md")))
    tree(f"{P}/team/design", f"{TEAM}/design")
    for s in os.listdir(f"{P}/skills"):
        if not os.path.exists(f"{H}/.agents/skills/{s}"): shutil.copytree(f"{P}/skills/{s}", f"{H}/.agents/skills/{s}")
    # 流程分工：这台电脑上没改过的才换成新的，自己改过或恢复过默认的留着
    f, last = f"{TEAM}/flow.json", f"{TEAM}/state/workflow-flow.json"
    get = lambda p: read(p) if os.path.exists(p) else None
    new = fill(read(f"{P}/team/flow.json")) if os.path.exists(f"{P}/team/flow.json") else None
    if get(f) == get(last):
        for p in (f, last):
            if new is not None: put(p, new)
            elif os.path.exists(p): os.remove(p)
    # bot 设定
    for b in want:
        d = dirs[have[b["name"]]]; put(f"{d}/SOUL.md", fill(read(f"{P}/bots/{b['name']}/SOUL.md")))
        if os.path.isdir(f"{P}/bots/{b['name']}/skills"): tree(f"{P}/bots/{b['name']}/skills", f"{d}/skills")
        a = ["bot", "set", "--bot", b["name"], "--agent", b["agent"]]
        for k in ("model", "effort"): a += [f"--{k}", b[k]] if b.get(k) else []
        if b["agent"] == "claude":  # 聊天到 20% 就自动压缩，省额度
            f = f"{d}/.claude/settings.json"
            try: s = json.loads(read(f)) if os.path.exists(f) else {}
            except ValueError: s = None
            if s is None: todo.append(f"{f} 读不懂，没加自动压缩设置")
            else: s.setdefault("env", {})["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"] = "20"; put(f, json.dumps(s, ensure_ascii=False, indent=2) + "\n")
        r = orca(*a)
        if not r.get("ok"): todo.append(f"{b['name']} 的模型没设上，在 Orca 里选 {b.get('model') or b['agent']}")
    # 早报
    if any(a["name"] == "小队早报" for a in (orca("automations", "list").get("result") or {}).get("automations", [])): pass
    elif orca("automations", "create", "--name", "小队早报", "--bot", "Alex管家", "--trigger", "30 9 * * 1-5", "--prompt",
              "先运行 ~/.orca/team/bin/card tick（把意外中断的开发卡接着跑），再看 ~/.orca/team/bin/card board 和 ~/.orca/team/bin/modelrouter status，以及你的 MEMORY.md 里非开发类任务。给主人一份 5 行以内的早报：进行中、卡住的、待主人决定的、模型切换。除了 card tick，其余只读，不派新活、不合并。").get("ok"): pass
    else: todo.append("早报没建成，可以在 Orca 的自动任务里自己加")
    rc, o, err = sh(sys.executable, f"{TEAM}/bin/card.py", "board")
    if rc: out(ok=False, error="流程脚本跑不起来：" + (err or o)[-300:])
    put(MARK, read(f"{P}/version"))
    if os.path.exists(MARK + ".half"): os.remove(MARK + ".half")
    os.makedirs(f"{ORCA}/workflow", exist_ok=True); shutil.copytree(f"{P}/头像", f"{ORCA}/workflow/头像", dirs_exist_ok=True)
    out(ok=True, todo=todo, backup=BACK if os.path.isdir(BACK) else None)

try: main()
except (OSError, ValueError, KeyError) as e: out(ok=False, error=f"{type(e).__name__}: {e}")
