#!/usr/bin/env python3
"""把工作流和这个面板打成一个 zip，拿到别的电脑装。只带流程、分工和面板，不带项目、记忆、任务记录和账号。
python3 pack.py [--out 文件夹] [--drop]    最后一行输出 JSON：{ok, file, mb, lost: [没带走的分工]} 或 {ok: false, error, found: [{file, line, text}]}
只读 ~/.orca，不改它。--drop：把文字设定里写到项目的那几句去掉再打包。
这台电脑自己的规则在 ~/.orca/team/export-rules.json：{"ban": [不许带走的词], "cut": [{"file", "find", "put"}]}"""
import glob, json, os, re, shutil, sqlite3, sys, tempfile, time
from pathlib import Path
sys.dont_write_bytecode = True  # 不往插件文件夹里写东西
import plat

HERE = os.path.dirname(os.path.realpath(__file__)); H = os.path.expanduser("~"); BOARD = os.path.dirname(HERE)
ORCA, TEAM = f"{H}/.orca", f"{H}/.orca/team"
SKILLS, DATA = f"{H}/.agents/skills", plat.DATA
OUT = os.path.abspath(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else plat.downloads()
DROP, NAME = "--drop" in sys.argv, "Orca工作流"
TMP = tempfile.mkdtemp(prefix="orca-pack-"); ROOT = os.path.join(TMP, NAME); PLUG = os.path.join(ROOT, "team-board"); P = os.path.join(PLUG, "kit")
try: RULES = json.load(open(f"{TEAM}/export-rules.json", encoding="utf-8"))
except (OSError, ValueError): RULES = {}
BOTS = ["Alex管家", "汪参谋", "全栈哥", "找茬姬", "UI姐", "运维叔", "文案姐", "摄影师"]
# 出现这些就说明带了项目或本机内容，停止打包
own = [H, H.replace("\\", "/"), os.path.basename(H), *RULES.get("ban", []), *[os.path.basename(p) for p in glob.glob(f"{TEAM}/projects/*")]]
OWN = re.compile("|".join(re.escape(w) for w in own if len(w) > 1), re.I)
LOCAL = re.compile(r"/Users/|\\Users\\|\b\d{1,3}(\.\d{1,3}){3}\b")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

read = lambda f: open(f, encoding="utf-8").read()
def write(rel, text, x=False):
    f = os.path.join(P, rel); os.makedirs(os.path.dirname(f), exist_ok=True)
    open(f, "w", encoding="utf-8", newline="\n").write(text); os.chmod(f, 0o755 if x else 0o644)
def sub(text, a, b, n=1):
    """改写一处。找不到也没关系：最后会整包检查，有项目内容就不导出。"""
    return re.sub(a, lambda m: b, text, flags=re.S | re.M)
def fail(error, **x):
    print(json.dumps({"ok": False, "error": error, **x}, ensure_ascii=False)); sys.exit(1)

def bots():
    """自带的 8 个，加上在面板里点过“加入团队”的。"""
    out = {}
    for f in glob.glob(f"{ORCA}/bots/*/bot.json"):
        b = json.loads(read(f)); b["dir"] = os.path.dirname(f); out[b["name"]] = b
    miss = [n for n in BOTS if n not in out]
    if miss: fail("找不到这些 bot：" + "、".join(miss))
    try:
        for flag in ("mode=ro", "mode=ro&immutable=1"):  # Orca 收起 -wal 后 ro 打不开，这时主文件就是全的
            try:
                rows = sqlite3.connect(f"{Path(DATA, 'profiles/local-default/profile-state.db').as_uri()}?{flag}", uri=True).execute("select payload from profile_state_documents where domain in ('bots','botsNewerAgents')").fetchall()
                break
            except sqlite3.OperationalError:
                if flag != "mode=ro": raise
        for (p,) in rows:
            for b in json.loads(p):
                if b.get("name") in out:
                    l = b.get("launch") or {}
                    out[b["name"]].update(agent=b.get("agent") or out[b["name"]]["agent"], model=l.get("model"), effort=(l.get("options") or {}).get("effort"))
    except (sqlite3.Error, ValueError) as e:
        fail(f"读不到各 bot 的型号：{e}")
    try: roles = json.loads(read(f"{TEAM}/models.json"))["roles"]
    except (OSError, ValueError, KeyError): fail("读不到团队配置 models.json")
    want = BOTS + sorted(n for n, r in roles.items() if n not in BOTS and r.get("duty") and out.get(n, {}).get("id") == r.get("bot"))
    for n in want[len(BOTS):]: out[n]["duty"] = clean(n, roles[n]["duty"]).strip() or "见它自己的设定"
    for n in want:  # 没指定型号的 OpenCode bot 写明用哪个，免得新电脑的默认型号不一样
        if out[n]["agent"].startswith("opencode") and not out[n].get("model"): out[n]["model"] = "opencode-go/deepseek-v4.1-flash"
    return {n: out[n] for n in want}

def clean(name, t):
    """套用这台电脑自己的规则；--drop 时把还带着项目内容的整行去掉。"""
    if not name.endswith(".py"): t = plat.common(t)
    for c in RULES.get("cut", []):
        if c["file"] in (name, "*"): t = re.sub(c["find"], lambda m: c.get("put", ""), t, flags=re.S | re.M)
    if DROP and not name.endswith(".py"):  # 只去掉写到项目的那一句，同一行里的别的规矩要留着
        bad = lambda x: OWN.search(x) or LOCAL.search(x); lines = []
        for x in t.split("\n"):
            if bad(x):
                x = "".join(s for s in re.split(r"(?<=[。；])", x) if not bad(s))
                if not x.strip(): continue
            lines.append(x)
        t = "\n".join(lines)
    return t

def flow(B):
    """流程分工。没设过就不带，对方用默认。没加入团队的 bot 不带，归它的那几条也不带，返回说明。"""
    try: o = json.loads(read(os.environ.get("WORKFLOW_FLOW") or f"{TEAM}/flow.json"))
    except FileNotFoundError: return []
    except ValueError: fail("流程分工的设置读不懂，在“流程分工”里重新保存一次再导出")
    ids, lost = {b["id"]: n for n, b in B.items()}, []
    def who(x, what):
        n = ids.get(x.get("bot")) or (x.get("name") if not x.get("bot") and x.get("name") in B else None)
        if not n: lost.append(f"{what}（{x.get('name')}）"); return None
        return {"bot": "{{BOT:" + n + "}}", "name": n, "ask": clean("流程分工", x.get("ask") or "").strip()}
    own = lambda t: DROP and (OWN.search(t) or LOCAL.search(t))
    steps = {k: w for k, x in (o.get("steps") or {}).items() for w in [who(x, k)] if w}
    files = [{"path": x["path"], **w} for x in o.get("files") or [] if not own(x["path"]) for w in [who(x, x["path"])] if w]
    extra = [{"step": x["step"], "where": x["where"], **w} for x in o.get("extra") or [] if not own(x["step"]) for w in [who(x, x["step"])] if w and w["ask"]]
    write("team/flow.json", json.dumps({"steps": steps, "files": files, "extra": extra}, ensure_ascii=False, indent=1) + "\n")
    return lost

def main():
    os.makedirs(P)
    B = bots(); ids = {b["id"]: n for n, b in B.items()}
    mark = lambda t: UUID.sub(lambda m: f"{{{{BOT:{ids[m[0]]}}}}}" if m[0] in ids else m[0], t)
    # 脚本
    card, test = (clean(f, read(f"{TEAM}/bin/{f}")) for f in ("card.py", "test_card.py"))
    test = sub(test, r'^ALEX, WANG, UI = .*?$', 'ALEX, WANG, UI = ("{{BOT:Alex管家}}", "{{BOT:汪参谋}}", "{{BOT:UI姐}}")')
    router = clean("modelrouter.py", read(f"{TEAM}/bin/modelrouter.py"))
    router = sub(router, r'or "[^"\n]*opencode[^"\n]*"', 'or "{{OPENCODE_BIN}}"')
    router = sub(router, r'    "XDG_DATA_HOME": "[^,]*?/data",\n', '    "XDG_DATA_HOME": "{{OPENCODE_DATA}}",\n')
    for f, t in (("card.py", card), ("test_card.py", test), ("modelrouter.py", router)): write(f"team/bin/{f}", mark(t), True)
    # 模型：去掉已停用的和只有这台电脑能用的
    m = json.loads(read(f"{TEAM}/models.json")); m.pop("_comment", None)
    drop = {k for k, c in m["candidates"].items() if c["kind"] in ("hermes", "bot") or c.get("deprecated")}
    m["candidates"] = {k: c for k, c in m["candidates"].items() if k not in drop}
    m["chains"] = {k: [x for x in v if x not in drop] for k, v in m["chains"].items() if k not in ("oa", "oa-data", "hermes")}
    m["roles"] = {k: r for k, r in m["roles"].items() if k in B or k == "知识库"}
    for k, r in m["roles"].items():
        if "duty" in r: r["duty"] = B[k].get("duty", r["duty"])
        if "backups" in r: r["backups"] = [x for x in r["backups"] if x not in drop]
        if "efforts" in r: r["efforts"] = {k: v for k, v in r["efforts"].items() if k not in drop}
    pools = {c["pool"] for c in m["candidates"].values()}
    m["cooldownHours"] = {k: v for k, v in m["cooldownHours"].items() if k in pools}
    write("team/models.json", mark(json.dumps(m, ensure_ascii=False, indent=1)) + "\n")
    lost = flow(B)
    # 团队说明、知识库查询
    write("team/TEAM.md", sub(clean("TEAM.md", read(f"{TEAM}/TEAM.md")), r"^## 模型备选.*", "## 模型\n\n谁用什么模型、备用顺序，看 `models.json`，或在“团队进度”面板里改。\n"))
    k = sub(read(f"{TEAM}/souls/kb-知识库.md"), r"知识库：`(/|~)[^`]*`", "知识库：`{{VAULT}}`")
    write("team/souls/kb-知识库.md", clean("知识库", k))
    # bot
    info = []
    for n, b in B.items():
        soul = b["dir"] + "/SOUL.md"; duty = b.get("duty")
        write(f"bots/{n}/SOUL.md", mark(clean(n, read(soul) if not duty or os.path.exists(soul) else f"# {n}\n\n{duty}\n")))
        if duty and os.path.isdir(b["dir"] + "/skills"):  # 自己建的 bot，它的技能只有这里有
            shutil.copytree(b["dir"] + "/skills", f"{P}/bots/{n}/skills", ignore=shutil.ignore_patterns("*.bak*", ".*", "__pycache__", "node_modules"))
            for f in glob.glob(f"{P}/bots/{n}/skills/**/*.md", recursive=True):
                t = read(f); c = mark(clean(n, t))
                if c != t: open(f, "w", encoding="utf-8", newline="\n").write(c)
        if os.path.exists(b["dir"] + "/avatar.png"):
            os.makedirs(f"{P}/头像", exist_ok=True); shutil.copy(b["dir"] + "/avatar.png", f"{P}/头像/{n}.png")
        first = duty or read(f"{P}/bots/{n}/SOUL.md").split("\n\n")[1].strip()
        info.append({"name": n, "agent": b["agent"], "model": b.get("model"), "effort": b.get("effort"), "purpose": first})
    write("bots.json", json.dumps(info, ensure_ascii=False, indent=1) + "\n")
    shutil.copytree(f"{HERE}/release-runbook", f"{P}/bots/运维叔/skills/release-runbook")
    shutil.copytree(B["运维叔"]["dir"] + "/skills/release-readiness", f"{P}/bots/运维叔/skills/release-readiness")
    for f in glob.glob(f"{P}/bots/运维叔/skills/**/*.md", recursive=True):
        t = read(f)
        if plat.common(t) != t: open(f, "w", encoding="utf-8", newline="\n").write(plat.common(t))
    # 设计评审资料：UI姐 要读
    skip = shutil.ignore_patterns("*.bak*", ".DS_Store", ".git", "__pycache__")
    for d in ("skills", "design-md"): shutil.copytree(f"{TEAM}/design/{d}", f"{P}/team/design/{d}", ignore=skip)
    shutil.copy(f"{TEAM}/design/README.md", f"{P}/team/design/README.md")
    for s in ("cn-landing-rules", "design-taste-frontend", "unslop"):  # 只带文字资料，图片和脚本用不到
        for f in glob.glob(f"{SKILLS}/{s}/**/*", recursive=True):
            if os.path.isfile(f) and (f.endswith(".md") or "LICENSE" in os.path.basename(f)):
                d = f"{P}/skills/{os.path.relpath(f, SKILLS)}"; os.makedirs(os.path.dirname(d), exist_ok=True); shutil.copy(f, d)
    shutil.copytree(f"{HERE}/licenses", f"{P}/skills", dirs_exist_ok=True)  # 别人写的资料要带许可证
    # 面板自己
    shutil.copytree(BOARD, PLUG, dirs_exist_ok=True, ignore=shutil.ignore_patterns("kit", "test", "*.test.mjs", ".git*", ".orca", ".DS_Store", "node_modules", "__pycache__"))
    f = f"{PLUG}/src/board.mjs"; t = re.sub(r"\{ id: '[0-9a-f-]{36}', ", "{ id: null, ", read(f)); open(f, "w", encoding="utf-8", newline="\n").write(t)
    shutil.copy(f"{HERE}/安装说明.md", f"{ROOT}/安装说明.md")
    write("version", time.strftime("%Y-%m-%d %H:%M") + "\n")
    write(".source", (plat.machine() or "未知") + "\n")
    # 检查：不许有项目内容、本机路径、没换掉的编号
    slash = lambda x: x.replace("\\", "/"); found, third = [], (slash(f"{P}/skills/"), slash(f"{P}/team/design/"))
    for f in sorted(glob.glob(f"{ROOT}/**/*", recursive=True)):
        if not os.path.isfile(f) or f.endswith((".png", ".jpg")) or slash(f) == slash(f"{PLUG}/LICENSE"): continue  # 许可证里要写作者名
        text = open(f, encoding="utf-8", errors="replace").read(); ours = not f.startswith(PLUG) or f.startswith(P)
        for i, line in enumerate(text.split("\n"), 1):
            if slash(f).startswith(third): hit = OWN.search(line)
            else: hit = OWN.search(line) or ours and (LOCAL.search(line.replace("127.0.0.1", "")) or UUID.search(line))
            if hit and slash(os.path.relpath(f, P)) in ("team/models.json", "bots.json") and re.match(r'\s*"(duty|purpose)"', line): found.append({"file": "bot 的分工", "line": i, "text": line.strip()[:160]})
            elif hit: found.append({"file": slash(os.path.relpath(f, P)).replace("bots/", "").replace("/SOUL.md", " 的设定").replace("team/flow.json", "流程分工"), "line": i, "text": line.strip()[:160]})
    if found: fail("里面还有项目内容，没有导出", found=found[:40], droppable=all(x["file"].endswith(" 的设定") or x["file"] in ("team/TEAM.md", "流程分工", "bot 的分工") or "/skills/" in x["file"] and x["file"].split("/")[0] in B and x["file"].endswith(".md") for x in found))
    os.makedirs(OUT, exist_ok=True)
    z = shutil.make_archive(os.path.join(OUT, f"{NAME}-{time.strftime('%Y%m%d-%H%M')}"), "zip", TMP, NAME)
    print(json.dumps({"ok": True, "file": z, "mb": round(os.path.getsize(z) / 1e6, 1), "lost": lost}, ensure_ascii=False))

try: main()
finally: shutil.rmtree(TMP, ignore_errors=True)
