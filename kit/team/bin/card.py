#!/usr/bin/env python3
"""card: 开发卡流程。脚本推进（不花 token），模型只负责写代码和审查，都在专案 worktree 里一次性运行。

用法：
  card ask --project 路径 --body-file 需求文件      小改动用这个：只交需求原话，专案里的会话自己定范围并接着做；
                                                   发现是大需求会自动转给汪参谋
  card new --project 路径 --title 标题 --files a,b --check 命令 [--check 命令]... --body-file 文件
           [--level 低|中|高] [--final 命令]... [--setup 命令]... [--need 需求ID] [--after 卡ID]
           [--base 分支] [--ui 路由] [--id 卡ID] [--start]     生成 tasks/<卡ID>.md
  card live --project 路径 --body-file 需求文件    主人在聊天里边看边改：建好专用 worktree，马上在面板里显示，由聊天里的 bot 直接改
  card done <卡ID> --check 命令 [--check 命令]... [--note 最后定下来的要求] [--ok "主人原话"]
                                   当场改完了：交给脚本验收和审查；主人已经说可以合并就带上 --ok，通过后自动合并
                                   一个需求一个聊天：这个聊天做过别的需求，会自动转到新聊天；一定要留在这里就加 --here
  card fresh --body-file 文件      新需求转到自己的新聊天：这个聊天已经做过别的需求时用，内容是主人原话
  card limits [--chat 数字] [--card 数字] [--bot 名字] [--apply]   上下文到多少 token 就压缩；chat 是聊天，card 是开发卡；
                                   带 --bot 只改这一个 bot，填 0 就是跟着统一的
  card compact                     Antigravity 聊天每做完一轮自动调用：超过上限就让它压缩，不用手动跑
  card take <卡ID>                 做完或卡住的卡接回聊天里继续改，改完用 card done
  card say <卡ID> "一句话"          给正在跑的卡插话：做完手上这一步就照着改，不用停下重来
  card start <卡ID>                开始（已经在跑就不会重复派）
  card board [--all]               总表；默认不列已合并/已取消
  card show <卡ID>                 一张卡的详情
  card retry <卡ID> [--note 说明]  卡住后，按说明再来一轮
  card design <卡ID> pass|fail [--note-file 文件]   UI姐 的设计结论（主人加的检查步骤也用它，写成 card check 一样）
  card accept <卡ID|需求ID>        汪参谋验收通过，转为待批准
  card merge <卡ID> --ok "主人原话"   主人同意后才能用：合进基线分支，不推送
  card cancel <卡ID> [--reason 原因] [--purge]   加 --purge 连分支和文件夹一起删（找不回，面板的“丢弃”用它）
  card tick                        把意外中断（重启、崩溃）的卡接着跑

流程：[开卡中] → 待做 → 开发中 → 审查中 → [设计审查] → [待验收] → 待批准 → 已合并；修不好就是 卡住。
审查点名要改、卡上又没列的文件，会自动加进任务卡；其他没列的文件照旧要还原。
自动修复：验收失败或审查打回，回原会话修 2 次 → 换更强的模型 1 次 → 汪参谋看 1 次 → 主人。
额度用完、断网自动换模型，不算修复次数；30 分钟没跑完就停掉重开 1 次。
每一步由谁负责、要不要多加几步：主人在“团队进度”面板的“流程分工”里设，存在 ~/.orca/team/flow.json；没设就是上面这样。
开卡时把当时的分工记在卡上，之后改设置不影响已经开的卡。
写代码、审查用哪个模型和思考强度，跟着这一步负责人在面板里设的走：先用默认模型，用完了依次换备用，改了下一次调用就生效。
读不到他的设置时，按 models.json 里的 code-* 和 review，DeepSeek 用最高强度。
开卡时会在知识库里搜这个专案的相关记忆，够相关才带进任务，最多 3 条；建一个空文件 ~/.orca/team/state/memory-off 就关掉。
状态：~/.orca/team/state/cards/<卡ID>.json；报告：~/.orca/team/tasks/<卡ID>-report.md
"""
import argparse, builtins, datetime, fnmatch, glob, json, os, re, shutil, signal, sqlite3, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import modelrouter as mr

TEAM = mr.TEAM


def print(*a, **k):
    builtins.print(*(mr.cmds(x) if isinstance(x, str) else x for x in a), **k)


TASKS = os.path.join(TEAM, "tasks")
CARDS = os.path.join(TEAM, "state", "cards")
PROJECTS = os.path.join(TEAM, "projects")
WORKSPACES = os.path.normpath(os.path.expanduser(os.environ.get("CARD_WORKSPACES", "~/orca/workspaces")))
MODEL_TIMEOUT = int(os.environ.get("CARD_MODEL_TIMEOUT", 1800))
CHECK_TIMEOUT = int(os.environ.get("CARD_CHECK_TIMEOUT", 900))
MAX_FIX, MAX_DESIGN, SLOTS = 2, 2, 3
DIFF_CAP = 120_000
# 每调一次工具都会把前文重读一遍，前文越长越费。超过这个数就让 OpenCode 自动压缩，再接着做。
# 2026-12-25 用 15 张旧卡推算：不设上限时最长涨到 42 万；设 12 万约省一半，最长的卡压缩 4 次。
# 主人能在面板的“流程分工”里改，存在 limits.json：chat 是各 bot 的聊天，card 是开发卡。没设过就用这里的。
LIMITS_FILE = os.path.join(TEAM, "limits.json")
LIMITS = {"chat": 400_000, "card": 400_000}  # 2026-12-25 主人定的
CAP_MIN, CAP_MAX = 50_000, 1_000_000  # 太小会反复压缩、丢细节；最大就是窗口（100 万），等于快满了才压缩
AGY_MAX = 500_000  # Antigravity 聊天到约 51 万会自己压缩，设得更大没有用
SPARE = 20_000  # OpenCode 离窗口还剩这么多时开始压缩
# OpenCode 里会用到的型号，窗口都不小于 50 万（2026-12-25 按 models.dev 核对）。没列的不设，免得设得比它的窗口还大。
OC_MODELS = ("claude-haiku-5-5", "deepseek-v4-pro", "deepseek-v4.1-flash", "deepseek-v4.1-flash-fast", "gemini-4-argon", "glm-5.3-flash", "glm-5.4", "grok-4.7",
             "hy4-flash", "kimi-k3", "kimi-k3.1-pro", "minimax-m3.1-flash", "qwen3.8-flash", "qwen4-max", "subq-savant-1.4-free", "subq-savant-1.5")
RUNNING = ("开卡中", "开发中", "审查中")
CLOSED = ("已合并", "已取消")
REDO = ("卡住", "待验收", "待批准", "设计审查")
# 2026-12-23 用 17 个真实任务试出来的：不相关的最高 9.4 分，相关的最低 12.6 分。
MEM_MIN, MEM_MIN_PENDING, MEM_MAX, MEM_CHARS = 10, 12, 3, 800
MEM_SKIP = ("机密资料",)  # 名字以它开头的项目，记忆不带进任务
LEVELS = {"低": "low", "中": "mid", "高": "high"}
FLOW_FILE = os.path.join(TEAM, "flow.json")
CREW = {"写代码": "全栈哥", "审查": "找茬姬", "审外观": "UI姐", "验收": "汪参谋"}
STEP = {"开卡中": "定范围", "开发中": "写代码", "审查中": "审查", "设计审查": "审外观", "待验收": "验收", "待批准": "你批准"}
SAVE = "省着读：图片和截图不要打开，除非需求点名要看图；大文件先搜索，再只读相关的那一段；测试和命令的输出只看末尾或报错的部分。"
SAID = "主人刚补充了要求（和之前不一样的，以这个为准）：\n"
LISTS = ("文件", "准备", "验收", "合并前验收")
ID_RE = re.compile(r"^[A-Z]-\d{8}-\d{2,3}[A-Za-z]?$")


class Stuck(Exception):
    """kind: work = 活没做成（汪参谋能帮忙）；infra = 环境、额度、网络问题（直接找主人）。"""
    def __init__(self, reason, kind="work"):
        super().__init__(reason)
        self.kind = kind


# ---------- 卡文件 ----------

def card_path(cid):
    return os.path.join(TASKS, f"{cid}.md")


def parse_card(path):
    """头部是 `---` 之间的 `键: 值`，列表用 `- ` 逐行写。不是新格式的卡返回 None。"""
    text = open(path, encoding="utf-8-sig").read()
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m or not re.search(r"^任务ID[:：]", m.group(1), re.M):
        return None
    c, key = {k: [] for k in LISTS}, None
    for line in m.group(1).split("\n"):
        item = re.match(r"^\s*-\s+(.*)$", line)
        if item and key in LISTS:
            c[key].append(item.group(1).strip())
            continue
        kv = re.match(r"^([^\s:：-][^:：]*)[:：]\s*(.*)$", line)
        if kv:
            key, val = kv.group(1).strip(), kv.group(2).strip()
            if key in LISTS:
                if val:
                    c[key].append(val)
            else:
                c[key] = val
    c["正文"] = m.group(2).strip()
    return c


def lint(c):
    bad = []
    if not ID_RE.match(c.get("任务ID", "")):
        bad.append("任务ID 格式应为 D-20261223-01")
    c["项目"] = os.path.realpath(os.path.expanduser(c.get("项目") or "/nonexistent"))
    if not os.path.isdir(c["项目"]) or git(c["项目"], "rev-parse", "--git-dir", check=False)[0]:
        bad.append(f"项目不是 git 仓库：{c['项目']}")
    for k in ("标题", "正文"):
        if not c.get(k):
            bad.append(f"缺少{k}")
    for k in ("文件", "验收"):
        if not c[k]:
            bad.append(f"缺少{k}（脚本要靠它自动检查）")
    if c.get("难度", "低") not in LEVELS:
        bad.append("难度只能是 低 / 中 / 高")
    if os.path.exists(os.path.join(c["项目"], "pnpm-lock.yaml")):
        for cmd in c["准备"] + c["验收"] + c["合并前验收"]:
            if re.search(r"\bnpm (install|ci|i)\b", cmd):
                bad.append(f"这个专案用 pnpm，不要写：{cmd}（依赖由脚本自动装）")
    return bad


# ---------- 状态 ----------

def state_path(cid):
    return os.path.join(CARDS, f"{cid}.json")


def load(cid):
    try:
        with mr.steady(lambda: open(state_path(cid), encoding="utf-8")) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def save(st):
    os.makedirs(CARDS, exist_ok=True)
    st["updated"] = time.time()
    tmp = state_path(st["id"]) + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    mr.steady(os.replace, tmp, state_path(st["id"]))


def note(st, msg, status=None, step=None):
    """step：走到哪一步，给进度面板看；卡住、取消时保留停下的那一步。"""
    step = step or STEP.get(status)
    if status and (status != st.get("status") or (step and step != st.get("step"))):
        st["status"], st["since"] = status, time.time()
    if step:
        st["step"] = step
    st.setdefault("history", []).append([time.strftime("%m-%d %H:%M:%S"), msg[:400]])
    save(st)
    mr.log(f"card {st['id']} [{st['status']}] {msg[:200]}")
    if status in ("待批准", "卡住", "已合并"):
        worklog(st, {"待批准": "做完了，等主人批准", "卡住": "卡住：" + msg.replace("卡住：", "")[:80], "已合并": f"已合并到本地 {st.get('base')}，还没推送和发布"}[status])


def worklog(st, text):
    """日报从 worklog 里读，所以专案里做的事也记一行。记不上不影响流程。"""
    try:
        os.makedirs(os.path.join(TEAM, "worklog"), exist_ok=True)
        with open(os.path.join(TEAM, "worklog", time.strftime("%Y-%m-%d.md")), "a", encoding="utf-8", newline="\n") as f:
            f.write(f"- {time.strftime('%H:%M')} | {os.path.basename(st['project'])} 专案 | {st['id']} | 「{st['title']}」{' '.join(text.split())}\n")
    except OSError as e:
        mr.log(f"worklog 没记上：{e}")


# ---------- 插话 ----------

def say_path(cid):
    return os.path.join(CARDS, f"{cid}.say")


def take_say(st):
    """取走主人插的话。流程一直拿着自己那份状态，所以话放在单独的文件里，不会被覆盖。"""
    with locked(f"say-{st['id']}"):
        try:
            text = open(say_path(st["id"]), encoding="utf-8").read().strip()
            os.remove(say_path(st["id"]))
        except FileNotFoundError:
            return None
    if not text:
        return None
    st["extra"] = "\n".join(x for x in (st.get("extra"), text) if x)
    note(st, "主人插话：" + text.replace("\n", " "))
    return SAID + text


def heard(st):
    return os.path.exists(say_path(st["id"]))


def all_states():
    out = []
    for p in sorted(glob.glob(os.path.join(CARDS, "*.json"))):
        try:
            out.append(json.load(open(p, encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
    return out


def locked(name, blocking=True):
    os.makedirs(CARDS, exist_ok=True)
    f = open(os.path.join(CARDS, f".{name}.lock"), "a")
    if mr.lock(f, blocking):
        return f
    f.close()
    return None


def is_running(cid):
    """流程进程全程拿着 run 锁；拿得到就说明没人在跑（进程死了锁会自动释放）。"""
    f = locked(f"run-{cid}", blocking=False)
    if f:
        f.close()
        return False
    return True


# ---------- 流程分工 ----------

def read_flow():
    """主人定的分工。没设或文件坏了就用默认，流程不能因为设置停下。"""
    try:
        with open(FLOW_FILE, encoding="utf-8") as f:
            o = json.load(f)
        steps = o.get("steps") or {}
        return {"steps": {k: steps.get(k) or {"name": v} for k, v in CREW.items()}, "files": o.get("files") or [], "extra": o.get("extra") or []}
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as e:
        mr.log(f"flow.json 读不了，用默认分工：{e}")
    return {"steps": {k: {"name": v} for k, v in CREW.items()}, "files": [], "extra": []}


def crew(st, step):
    """这张卡的某一步由谁负责。以前开的卡没有记分工，用默认。"""
    flow = st.get("flow") or {}
    if step in ("定范围", "写代码") and st.get("coder"):
        return st["coder"]
    who = (flow.get("steps") or {}).get("写代码" if step == "定范围" else step)
    return who or next((x for x in flow.get("extra") or [] if x["step"] == step), None) or {"name": CREW.get(step, "Alex管家")}


def pick_coder(st, files):
    """按目录分人：这张卡改得最多的那一类文件归谁，就由谁写。"""
    rules = (st.get("flow") or {}).get("files") or []
    inside = lambda f, r: f == r["path"].rstrip("/") or f.startswith(r["path"].rstrip("/") + "/")
    rest = sum(not any(inside(f, r) for r in rules) for f in files)
    best = max(rules, key=lambda r: sum(inside(f, r) for f in files), default=None)
    n = sum(inside(f, best) for f in files) if best else 0
    return best if n and n >= rest else ((st.get("flow") or {}).get("steps") or {}).get("写代码") or {"name": CREW["写代码"]}


def extras(st, where):
    return [x for x in (st.get("flow") or {}).get("extra") or [] if x["where"] == where]


def wants(who):
    return f"\n\n主人对这一步的要求：\n{who['ask']}" if who.get("ask") else ""


# ---------- 命令 ----------

def child_env(extra=None):
    """去掉 Orca / Claude 会话变量：一次性会话不能冒充派活的那个 bot。"""
    env = {k: v for k, v in os.environ.items() if not re.match(r"^(ORCA_|CLAUDE|ANTHROPIC_)", k)}
    dirs = list(mr.BIN_DIRS)
    dirs += sorted(glob.glob(os.path.expanduser("~/.nvm/versions/node/*/bin")), reverse=True)
    env["PATH"] = os.pathsep.join([env.get("PATH", "/usr/bin:/bin")] + dirs)
    env.update(extra or {})
    return env


def proc(args, cwd, timeout, env, feed=None):
    """跑一条命令；超时杀掉整组进程。返回 (退出码或 None, stdout, stderr)。"""
    p = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL if feed is None else subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
    try:
        out, err = p.communicate(feed, timeout=timeout)
        return p.returncode, out, err
    except BaseException as e:
        try:
            mr.kill_tree(p.pid) if mr.WIN else os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
        if isinstance(e, subprocess.TimeoutExpired):
            return None, out or "", err or ""
        raise


def git(repo, *args, check=True):
    p = subprocess.run(["git", "-c", "core.quotepath=false", *(["-c", "core.longpaths=true"] if mr.WIN else []), "-C", repo, *args], capture_output=True, text=True, errors="replace")
    if check and p.returncode:
        raise Stuck(f"git {' '.join(args[:3])} 失败：{p.stderr.strip()[:300]}", "infra")
    return (p.stdout.strip() if check else (p.returncode, p.stdout.strip(), p.stderr.strip()))


def card_env(st):
    # 每张卡用自己的测试端口，几张卡并行时不会互相复用对方的开发服务器。
    return child_env({"PW_PORT": str(15200 + sum(st["id"].encode()) * 7 % 2000)})


# ---------- 一次性模型会话 ----------

read_db, saved_bots = mr.read_db, mr.saved_bots


def lineup(who):
    """这个 bot 在面板里的设置：先用默认模型，再依次用备用。返回 {代号: 怎么运行}，按顺序，带思考强度。
    读不到他的设置返回 {}，由调用的地方用 models.json 里的 chains。"""
    cfg = mr.load_cfg()
    cands, roles = cfg["candidates"], cfg["roles"]
    mine = lambda i, n: i == who["bot"] if who.get("bot") else n == who.get("name")
    bot = next((b for b in saved_bots() if mine(b.get("id"), b.get("name"))), {})
    agent, launch = {"opencode2": "opencode"}.get(bot.get("agent"), bot.get("agent")), bot.get("launch") or {}
    if agent not in ("claude", "antigravity", "codex", "opencode"):
        return {}
    model = launch.get("model") or ("opencode-go/deepseek-v4.1-flash" if agent == "opencode" else None)
    if not model:
        return {}
    effort = (launch.get("options") or {}).get("effort")
    effort = effort if re.fullmatch(r"[a-z]+", str(effort or "")) and effort != "default" else None
    # 用配置里已有的代号，历史和统计里才对得上；Antigravity 的代号自带强度，先找强度一样的
    tool = lambda s: "opencode" if s["kind"] == "opencode" else s.get("agent") if s["kind"] == "orca" else None
    bare = lambda s: mr.tuned(s, "x")["model"]
    same = [n for n, s in cands.items() if tool(s) == agent and not s.get("deprecated") and bare(s) == model]
    label = next((n for n in same if cands[n]["model"] == f"{model}-{effort}"), same[0] if same else model if agent == "claude" else f"{agent}-{model}")
    pool = "opencode" if agent == "opencode" else mr.bot_pool({"bot": bot.get("id"), "pool": None})
    first = {**({"kind": "opencode"} if agent == "opencode" else {"kind": "orca", "agent": agent}), "model": model, "pool": pool}
    out = {label: mr.tuned(first, effort)}
    r = next((r for n, r in roles.items() if mine(r.get("bot"), n)), {})
    efforts = (r.get("efforts") or {}) if "backups" in r else {}
    for n in r["backups"] if "backups" in r else cfg["chains"].get(r.get("chain"), []):
        # 同一个账号的额度是一起用完的，和面板一样不重复放
        if n in cands and {"claude-opus": "claude-sonnet"}.get(cands[n]["pool"], cands[n]["pool"]) != pool:
            out[n] = mr.tuned(cands[n], efforts.get(n))
    return out


def limits():
    """上下文到多少 token 就压缩：{chat, card, bots, bot_cards}，后两个是单独设过的 {名字: 数字}，一个管聊天，一个管开发卡。文件坏了或数字离谱就用默认。"""
    try:
        with open(LIMITS_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    ok = lambda v: type(v) is int and CAP_MIN <= v <= CAP_MAX
    d = d if isinstance(d, dict) else {}
    own = d.get("bots") if isinstance(d.get("bots"), dict) else {}
    mine = d.get("bot_cards") if isinstance(d.get("bot_cards"), dict) else {}
    return {**{k: d[k] if ok(d.get(k)) else v for k, v in LIMITS.items()}, "bots": {n: v for n, v in own.items() if ok(v)}, "bot_cards": {n: v for n, v in mine.items() if ok(v)}}


def card_cap(who):
    """这个 bot 写或审开发卡时，上下文到多少就压缩。没单独设就用统一的。"""
    x = limits()
    return int(os.environ.get("CARD_CONTEXT_CAP") or x["bot_cards"].get(who) or x["card"])


def window_of(agent, model):
    """这个型号一次最多装多少 token（2026-12-25 按官方文档和 models.dev 核对）。压缩改不了的工具、没核对过的型号返回 None。"""
    name = (model or "").rpartition("/")[2]
    if agent == "claude":
        return 200_000 if re.search(r"(haiku|opus|sonnet)-4-5", name) else 1_000_000
    if agent == "antigravity":
        return 1_000_000 if name.startswith("gemini-") else None
    if (agent or "").startswith("opencode") and (not name or name in OC_MODELS):
        return 500_000 if name == "grok-4.7" else 1_000_000
    return None


def oc_limit(name, cap):
    return {"limit": {"context": min(cap + SPARE, window_of("opencode", name) or 1_000_000)}}


def context_cap(agent, model, cap):
    """只给这次运行用的环境变量，不改本机配置，平时聊天不受影响。"""
    if agent == "antigravity":
        return {"AGY_CLI_AUTO_COMPACT_OVERRIDE": str(cap)}  # 2026-12-25 实测有效；大过窗口时它自己按窗口算
    if agent == "claude":
        return {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": str(round(min(cap / window_of(agent, model), 1) * 100))}
    provider, _, name = model.partition("/")
    return {"OPENCODE_CONFIG_CONTENT": json.dumps({"provider": {provider: {"models": {name: oc_limit(name, cap)}}},
                       "compaction": {"auto": True, "buffer": SPARE}})}


# ---------- Antigravity 聊天的压缩 ----------
# 它的阈值只能用环境变量设，Orca 又只能给所有 Antigravity 聊天设同一个。所以每个 bot 文件夹放一个“做完一轮”的钩子：
# 上下文超过这个 bot 的上限，就往这个聊天发一条 /compact。

def fields(b):
    """protobuf 的一层字段：(编号, 值)。"""
    i = 0
    def num():
        nonlocal i
        v = s = 0
        while True:
            c = b[i]; i += 1
            v |= (c & 127) << s; s += 7
            if c < 128:
                return v
    while i < len(b):
        k = num()
        if k & 7 == 0:
            yield k >> 3, num()
        elif k & 7 == 2:
            n = num(); yield k >> 3, b[i:i + n]; i += n
        elif k & 7 in (1, 5):
            i += 8 if k & 7 == 1 else 4
        else:
            return


def agy_context(db):
    """这个会话最近一次调用读了多少 token（新读加缓存），也就是现在的上下文有多长。"""
    for (data,) in read_db(db, "select data from gen_metadata order by idx desc limit 5"):
        use = dict(fields(dict(fields(dict(fields(data)).get(1, b""))).get(4, b"")))
        if use.get(2, 0) + use.get(5, 0):
            return use.get(2, 0) + use.get(5, 0)
    return 0


def cmd_compact(text, folder):
    """Antigravity 做完一轮时由钩子调用。不管成不成都不能影响聊天，所以出错只记日志。"""
    try:
        d = json.loads(text)
        cid = d["conversationId"]
        if re.fullmatch(r"[\w-]+", cid) and not (d.get("lastUserInput") or "").strip().startswith("/compact"):
            with open(os.path.join(folder, "bot.json"), encoding="utf-8-sig") as h:
                name = json.load(h).get("name")
            x = limits()
            cap = min(x["bots"].get(name) or x["chat"], AGY_MAX)
            db = next(iter(glob.glob(os.path.join(mr.ORCA_DATA, "agy-sessions", "*", "conversations", cid + ".db"))), None)
            size = agy_context(db) if db else 0
            if size >= cap:
                rows = read_db(os.path.join(mr.ORCA_DATA, "agent-session-domain.db"), "select session_id from agent_session_records where json_extract(record_json,'$.provider')='antigravity' and instr(json_extract(record_json,'$.providerHandleChain'), ?)", cid)
                for row in rows[:1]:
                    p = subprocess.run(["orca", "agent", "send", row[0], "/compact", "--json"], env=child_env(), capture_output=True, text=True, timeout=20)
                    mr.log(f"{name} 聊到 {size}，超过 {cap}，{'已让它压缩' if p.returncode == 0 else '没能让它压缩：' + (p.stdout + p.stderr)[-200:]}")
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, sqlite3.Error, subprocess.SubprocessError) as e:
        mr.log(f"自动压缩没做成：{e!r}")
    print("{}")
    return 0


# 放进每个 bot 的文件夹，只对它自己的 OpenCode 聊天有效。2026-12-25 实测：只写在设定里，DeepSeek 一次都没照做，Claude 会照做。
# 只加在发给模型的内容里，不改聊天记录；同一条消息每次加的字都一样，不会让缓存失效。
ONE_NEED = """// 由 card limits --apply 写入，改了会被覆盖。作用：提醒 bot 一个需求一个聊天。
const NOTE = __NOTE__
const words = (m) => (typeof m.content === 'string' ? m.content : (m.content ?? []).map((p) => p.text ?? '').join(' '))
export default {
  id: 'one-need',
  async setup(ctx) {
    await ctx.session.hook('context', async (event) => {
      try {
        const info = await ctx.session.get({ sessionID: event.sessionID })
        if (info?.parentID) return
        const mine = event.messages.filter((m) => m.role === 'user' && words(m).trim())
        if (mine.length < 2) return
        const later = new Set(mine.slice(1))
        event.messages = event.messages.map((m) => (later.has(m) ? { ...m, content: [...(typeof m.content === 'string' ? [{ type: 'text', text: m.content }] : m.content), { type: 'text', text: NOTE }] } : m))
      } catch { /* 提醒加不上也不能影响聊天 */ }
    })
  }
}
"""
NOTE = """[流程提醒，不是主人写的] 先判断：这条消息和这个聊天之前做的是不是同一件事？
- 是同一件事（追问、补充、接着改、批准、取消、流程通知）：照常在这里做。
- 是另一件事（换了主题、产品或页面）：不要在这里回答，哪怕很简单，哪怕写着“直接回我”。只运行下面这条命令，再告诉主人一句“已转到新聊天”，就结束：
~/.orca/team/bin/card fresh --body-file - <<'EOF'
<第一行：一句话标题>
<主人原话>
EOF
（要改代码的新需求用 card live 或 card ask，它们会自己开新会话。）"""


def cmd_limits(a):
    """看或改压缩的上限，并写进每个 bot 的文件夹。三种工具的都写，bot 换了工具也照样有效。最后输出一行 JSON。"""
    new, info, saved = limits(), {}, {b.get("id"): b for b in saved_bots()}
    try:
        now = json.loads(a.now or "{}")  # 面板刚换过模型时，Orca 的库里还是旧的
    except ValueError:
        sys.exit("--now 不是 JSON。")
    for f in sorted(glob.glob(os.path.join(os.path.dirname(TEAM), "bots", "*", "bot.json"))):
        try:
            with open(f, encoding="utf-8-sig") as h:
                b = json.load(h)
            s = saved.get(b.get("id")) or b
            agent, model = now.get(b.get("name")) or (s.get("agent") or b.get("agent"), (s.get("launch") or {}).get("model"))
            info[os.path.dirname(f)] = {"name": b.get("name") or b["id"], "window": window_of(agent, model), "max": AGY_MAX if agent == "antigravity" and window_of(agent, model) else window_of(agent, model)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            info[os.path.dirname(f)] = {"name": None, "window": None, "max": None}
    ok = lambda v, top=CAP_MAX: CAP_MIN <= v <= top or sys.exit(f"只能设 {CAP_MIN // 10000} 万到 {top // 10000} 万。")
    if a.bot is not None:
        x = next((x for x in info.values() if x["name"] == a.bot), None) or sys.exit("没有这个 bot。")
        if a.chat is None and a.card is None:
            sys.exit("--bot 要和 --chat 或 --card 一起用；0 是跟随统一的值。")
        for n, box, top in ((a.chat, new["bots"], x["max"]), (a.card, new["bot_cards"], CAP_MAX)):  # 开发卡用的模型可能会换，只按总范围限制
            if n == 0:
                box.pop(a.bot, None)
            elif n is not None:
                ok(n, top or sys.exit(f"{a.bot}现在用的模型不能设压缩。"))
                box[a.bot] = n
    else:
        for k in LIMITS:
            if getattr(a, k) is not None:
                ok(getattr(a, k)); new[k] = getattr(a, k)
    for x in info.values():
        x["own"] = new["bots"].get(x["name"])
        x["card"] = new["bot_cards"].get(x["name"])
        x["cap"] = x["max"] and min(x["own"] or new["chat"], x["max"])  # 换成窗口更小的型号时自动降下来
    text = lambda d: json.dumps(d, ensure_ascii=False, indent=2) + "\n"
    def write(f, d):
        with open(f + ".new", "w", encoding="utf-8", newline="\n") as h:
            h.write(text(d))
        mr.steady(os.replace, f + ".new", f)
    if a.chat is not None or a.card is not None:
        write(LIMITS_FILE, new)
    failed = []
    if a.chat is not None or a.apply:
        for d, x in info.items():
            want = x["own"] or new["chat"]
            for f in (os.path.join(d, ".claude", "settings.json"), os.path.join(d, "opencode.json"), os.path.join(d, ".agents", "hooks.json")):
                try:
                    old = {}
                    if os.path.exists(f):
                        with open(f, encoding="utf-8-sig") as h:
                            old = json.load(h)
                    if f.endswith("hooks.json"):
                        old["auto-compact"] = {"Stop": [{"type": "command", "command": f'"{sys.executable}" "{TEAM}/bin/card.py" compact' if mr.WIN else "~/.orca/team/bin/card compact", "timeout": 30}]}
                    elif f.endswith("settings.json"):
                        old.setdefault("env", {})["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"] = str(round(min(want / (x["window"] or 1_000_000), 1) * 100))  # 窗口的百分之几
                    else:
                        models = old.setdefault("provider", {}).setdefault("opencode-go", {}).setdefault("models", {})
                        for m in OC_MODELS:
                            models.setdefault(m, {}).update(oc_limit(m, want))
                        old.setdefault("compaction", {}).update(auto=True, buffer=SPARE)
                    os.makedirs(os.path.dirname(f), exist_ok=True)
                    if not os.path.exists(f) or Path(f).read_text(encoding="utf-8-sig") != text(old):
                        write(f, old)
                except (OSError, ValueError, AttributeError, TypeError):
                    failed.append(f)
            f = os.path.join(d, ".opencode", "plugins", "one-need", "index.js")
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w", encoding="utf-8", newline="\n") as h:
                h.write(ONE_NEED.replace("__NOTE__", json.dumps(mr.cmds(NOTE), ensure_ascii=False)))
    print(json.dumps({"chat": new["chat"], "card": new["card"], "bots": [x for x in info.values() if x["name"]], "failed": failed}, ensure_ascii=False))
    return 0


# Antigravity 写代码时跳过所有权限检查，和它在 bot 聊天里一样（2026-12-26 主人定）：沙盒里连不上本机端口和 Docker，页面和数据库测试跑不了。
# 只在写代码这一步、只对这一次运行生效；定范围和审查不开，也不动主人的全局设置。
AGY_WRITE = ["--dangerously-skip-permissions"]
AGY_GO_ON = "刚才那条命令没有权限，已被拒绝，不要再试，接着把原来的任务做完：能直接改文件就直接改，跑不了的命令交给脚本验收。最后按原来的要求回复。"


def call_model(label, spec, prompt, cwd, mode, session, env, effort="max", cap=None, denied=0):
    """mode: dev（可改文件）| review（只读）。返回 (结论, 回答, 会话ID, 用量)。
    结论：ok | limit | network | timeout | fail。只有 Antigravity 写代码时跳过权限检查（见 AGY_WRITE），其他都不跳过。"""
    cfg, kind, agent, feed = mr.load_cfg(), spec["kind"], spec.get("agent"), prompt if mr.PIPED else None
    env = {**env, **(context_cap("opencode" if kind == "opencode" else agent, spec["model"], cap or card_cap(None)) if kind == "opencode" or agent in ("antigravity", "claude") else {})}
    if kind == "opencode":
        args = [spec.get("bin") or mr.OPENCODE_BIN, "run", "--standalone",
                "--format", "json", "-m", spec["model"] + (f"#{effort}" if "deepseek" in spec["model"] else "")]
        args += ["-s", session] if session else []
        args += [] if mr.PIPED else [prompt]
        env = {**env, **mr.OPENCODE_ENV, **(spec.get("env") or {})}
    elif agent == "antigravity":
        if mr.PIPED:
            args = ["agy", "--input-format", "stream-json", "--output-format", "stream-json", "--model", spec["model"]]
            feed = json.dumps({"event": "user", "message": {"role": "user", "content": prompt}}) + "\n"
        else:
            args = ["agy", "-p", prompt, "--model", spec["model"], "--output-format", "json"]
        args += ["--effort", spec["effort"]] if spec.get("effort") else []
        args += AGY_WRITE if mode == "dev" else []
        args += ["--conversation", session] if session else []
    elif agent == "claude":
        tools = "Read,Grep,Glob" + (",Edit,Write" if mode == "dev" else "")
        args = ["claude", "-p", *([] if mr.PIPED else [prompt]), "--model", spec["model"], "--tools", tools,
                "--strict-mcp-config", "--output-format", "json"]
        args += ["--effort", spec["effort"]] if spec.get("effort") else []
        args += ["--permission-mode", "acceptEdits"] if mode == "dev" else []
        args += ["--resume", session] if session else []
    else:
        return "fail", f"{label} 不能一次性运行", None, {}
    rc, out, err = proc(args, cwd, MODEL_TIMEOUT, env, feed)
    answer, sid, errors, use = "", session, "", {"in": 0, "cached": 0, "out": 0}
    if kind == "opencode":
        for line in out.splitlines():
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = o.get("sessionID") or sid
            part = o.get("part") or {}
            if o.get("type") == "text":
                answer = part.get("text", "")
            elif o.get("type") == "error":
                errors += json.dumps(o.get("error"), ensure_ascii=False)
            elif o.get("type") == "step_finish":
                t = part.get("tokens") or {}
                use["in"] += t.get("input", 0)
                use["cached"] += (t.get("cache") or {}).get("read", 0)
                use["out"] += t.get("output", 0) + t.get("reasoning", 0)
    else:
        try:
            o = json.loads(out.strip().splitlines()[-1])
            o = o["result"] if o.get("event") == "result" else o
        except (json.JSONDecodeError, IndexError):
            o, errors = {}, out[-2000:]
        u = o.get("usage") or {}
        if agent == "claude":
            answer, sid = o.get("result") or "", o.get("session_id") or sid
            use = {"in": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
                   "cached": u.get("cache_read_input_tokens", 0), "out": u.get("output_tokens", 0)}
            failed = bool(o.get("is_error"))
        else:
            answer, sid = o.get("response") or "", o.get("conversation_id") or sid
            use = {"in": u.get("input_tokens", 0), "cached": u.get("cache_read_tokens", 0),
                   "out": u.get("output_tokens", 0)}
            failed = o.get("status") not in (None, "SUCCESS")
        if failed:
            errors += answer or json.dumps(o, ensure_ascii=False)[:1500]
    if rc is None:
        return "timeout", answer, sid, use
    if agent == "antigravity" and rc == 0 and not errors and not answer.strip() and o.get("denied_actions") and sid and denied < 2:
        # 后台没人能点“允许”，它一碰到要批准的命令就整轮停下、什么都不交。回到原会话让它接着做。
        verdict, answer, sid, more = call_model(label, spec, AGY_GO_ON, cwd, mode, sid, env, effort, cap, denied + 1)
        return verdict, answer, sid, {k: use[k] + more[k] for k in use}
    if rc == 0 and not errors and answer.strip():
        return "ok", answer, sid, use
    # 只看错误通道：模型回答里提到“额度”之类的词不会误标额度池。
    text = errors + "\n" + err
    verdict = "network" if mr.is_network(text, cfg) else "limit" if mr.is_limit(text, cfg) else "fail"
    return verdict, (errors or err or "没有回答").strip()[-600:], sid, use


def ask(st, phase, labels, prompt, mode, session=None, fresh=None):
    """按顺序试候选模型，返回 (label, 回答, 会话ID)。session = {label, id} 时先续原会话。
    prompt 只对原会话说得通时（比如“请修好上面的问题”），fresh 给一份完整的：超时重开、换了模型，新会话没看过任务卡。"""
    who = crew(st, phase if mode == "review" and phase != "定范围" else "写代码")
    panel = lineup(who)
    cands = {**mr.load_cfg()["candidates"], **panel}
    if session and session["label"] in labels:
        labels = [session["label"]] + [x for x in labels if x != session["label"]]
    why, timeouts = [], 0
    for label in labels:
        if not mr.available(cands[label], mr.load_state()):
            why.append(f"{label} 冷却中")
            continue
        sid = session["id"] if session and session["label"] == label else None
        for attempt in range(2):
            t0 = time.time()
            st["model"] = label
            note(st, f"{phase}：{label}{'（续原会话）' if sid else ''}")
            chosen = cands[label].get("effort")
            # DeepSeek 总要给一个强度：面板里没选是 default，读不到面板设置用最高
            effort = chosen or ("default" if label in panel else "max")
            extra = {"effort": effort} if chosen or "deepseek" in cands[label].get("model", "") else {}
            verdict, answer, new_sid, use = call_model(label, cands[label], prompt if sid else fresh or prompt, st["worktree"], mode, sid, card_env(st), effort, card_cap(who.get("name")))
            st.setdefault("usage", []).append({"phase": phase, "model": label, "secs": round(time.time() - t0), "at": round(t0), **extra, **use})
            save(st)
            if verdict == "ok":
                return label, answer, new_sid
            why.append(f"{label} {verdict}：{answer[:160]}")
            note(st, f"{phase}：{label} {verdict} {answer[:160]}")
            if verdict == "timeout":
                timeouts += 1
                if timeouts >= 2:
                    raise Stuck(f"{phase}两次超过 {MODEL_TIMEOUT // 60} 分钟没跑完")
                sid = None
                continue
            if verdict in ("limit", "network"):
                mr.mark(cands[label]["pool"], 0.5 if verdict == "network" else None, f"{label}: {verdict}")
            break
    raise Stuck(f"{phase}没有可用的模型：" + "；".join(why[-4:]), "infra")


# ---------- 相关记忆 ----------

def memory_text(path, start, end, pending):
    """取记忆的正文：待审的取整理出来的那句结论，正式的取搜到的那一节。敏感内容不带。"""
    text = open(path, encoding="utf-8").read()
    head = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if head and re.search(r"^(sensitivity:\s*[\"']?confidential|deprecated:\s*true)", head.group(1), re.M):
        return ""
    if pending:
        quote = re.search(r"(?:^>.*(?:\n|$))+", text[head.end() if head else 0:], re.M)
        body = re.sub(r"^>\s?", "", quote.group(0), flags=re.M) if quote else text[head.end() if head else 0:]
    else:
        rows = text.split("\n")
        body = "\n".join(rows[start - 1:end])
        if not re.sub(r"(?m)^#.*$", "", body).strip():
            body = "\n".join(rows[end:end + 15])  # 只搜到标题，取标题下面的正文
    body = "\n".join(x for x in body.split("\n") if not x.startswith("#"))
    body = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", body)
    return re.sub(r"\s+", " ", body).strip()


def recall(st, title, body):
    """在本机搜这个专案的相关记忆，不花 token。搜不了就不带，绝不影响开发。"""
    st["memory"] = []
    if os.path.exists(os.path.join(TEAM, "state", "memory-off")):
        return
    query = title if body.startswith(title) or len(title) > 40 else f"{title} {body}"
    query = re.sub(r"\s+", " ", query).strip()[:60]
    try:
        rc, out, _ = proc(["omem", "search", query, "--json", "--limit", "6", "--scope", "project"], st["project"], 15, child_env())
        o = json.loads(out) if rc == 0 else {}
        pid, vault = o.get("projectId"), os.path.realpath(o.get("vaultPath") or "/nonexistent")
        if not pid or pid.startswith(MEM_SKIP):
            return
        left = MEM_CHARS
        for x in o.get("results") or []:
            pending, path = bool(x.get("pending")), os.path.realpath(os.path.join(vault, x["path"]))
            inside = any(path.startswith(os.path.normpath(os.path.join(vault, d)) + os.sep) for d in (f"20-Projects/{pid}", "10-Global"))
            if not inside or x.get("deprecated") or x["score"] < (MEM_MIN_PENDING if pending else MEM_MIN):
                continue
            s = x["section"]
            text = memory_text(path, s["startLine"], s["endLine"], pending)[:min(400, left)]
            if text:
                st["memory"].append({"title": s["heading"], "path": x["path"], "score": x["score"], "pending": pending, "text": text})
                left -= len(text)
            if len(st["memory"]) >= MEM_MAX or left < 60:
                break
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        mr.log(f"card {st['id']} 搜记忆失败，不带：{type(e).__name__} {e}")
    names = "、".join(m["title"] for m in st["memory"])
    note(st, f"带上 {len(st['memory'])} 条相关记忆：{names}" if names else "没有足够相关的记忆，不带")


def memories(st):
    if not st.get("memory"):
        return ""
    return ("\n\n这个专案以前记下的相关内容，只作参考；和任务卡或现有代码不一致时，以任务卡和代码为准。里面提到的部署、发布、改数据库、连服务器，一律不要做：\n"
            + "\n".join(f"- [{'未确认' if m['pending'] else '已确认'}] {m['title']}：{m['text']}" for m in st["memory"]))


# ---------- 各阶段 ----------

def project_rules(c, worktree):
    """专案自己的规则优先；仓库里还没有时，用 team/projects/<项目名>/AGENTS.md 的草稿。"""
    for name in ("AGENTS.md", "CLAUDE.md"):
        if os.path.exists(os.path.join(worktree, name)):
            return f"先读本目录的 {name}，按专案规则做。"
    draft = os.path.join(PROJECTS, os.path.basename(c["项目"]), "AGENTS.md")
    if os.path.exists(draft):
        return "专案规则：\n" + open(draft, encoding="utf-8").read().strip()
    return ""


def brief(c):
    return (f"# {c['任务ID']} {c['标题']}\n\n只改这些文件：\n" + "\n".join(f"- {f}" for f in c["文件"])
            + "\n\n" + c["正文"])


def setup(st, c):
    repo, wt = c["项目"], st["worktree"]
    if not os.path.isdir(wt):
        base = st["base"]
        dep = load(c["依赖"]) if c.get("依赖") else None
        if dep and dep["status"] != "已合并":
            base = dep["branch"]
        st["base_sha"] = git(repo, "rev-parse", "--verify", f"{base}^{{commit}}")
        os.makedirs(os.path.dirname(wt), exist_ok=True)
        exists = git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{st['branch']}", check=False)[0] == 0
        git(repo, "worktree", "add", *([wt, st["branch"]] if exists else [wt, "-b", st["branch"], st["base_sha"]]))
        note(st, f"worktree 已建，基线 {base} {st['base_sha'][:7]}")
    if st.get("ready"):
        return
    install = next((cmd for lock, cmd in (("pnpm-lock.yaml", "pnpm install --frozen-lockfile --prefer-offline"),
                                          ("yarn.lock", "yarn install --frozen-lockfile"),
                                          ("package-lock.json", "npm ci --no-audit --no-fund"))
                    if os.path.exists(os.path.join(wt, lock))), None)
    for cmd in ([install] if install else []) + c["准备"]:
        ok, out = shell(st, cmd)
        if not ok:
            raise Stuck(f"准备环境失败：{cmd}\n{out[-800:]}", "infra")
    st["ready"] = True
    note(st, "依赖已装好")


def shell(st, cmd):
    sh = mr.bash()
    if not sh:
        raise Stuck("找不到 Git 自带的 bash，验收命令跑不了。重新装一次 Git for Windows（用默认选项）", "infra")
    rc, out, err = proc([sh, "-c", cmd], st["worktree"], CHECK_TIMEOUT, card_env(st))
    tail = (out + "\n" + err).strip()
    return rc == 0, tail if rc is not None else tail + f"\n（超过 {CHECK_TIMEOUT // 60} 分钟，已停止）"


def run_checks(st, cmds, title):
    """验收由脚本跑，不花 token。失败先原样重跑一次，排除偶发。返回失败说明或 None。"""
    st["checks"] = [x for x in st.get("checks", []) if x["title"] != title]
    for cmd in cmds:
        st["doing"] = {"title": title, "cmd": cmd, "at": time.time()}  # 给进度面板看
        save(st)
        ok, out = shell(st, cmd)
        if not ok:
            ok, out = shell(st, cmd)
        st.pop("doing", None)
        st["checks"].append({"title": title, "cmd": cmd, "ok": ok, "tail": out[-300:]})
        save(st)
        if not ok:
            return f"{title}没过（已重跑一次确认）：\n命令：{cmd}\n输出末尾：\n{out[-3500:]}"
    return None


def gate(st, c):
    """开发回来后先由脚本把关：提交、有改动、没越界、验收命令通过。"""
    wt = st["worktree"]
    if git(wt, "branch", "--show-current") != st["branch"]:
        return f"当前分支不是 {st['branch']}，请切回来并把改动提交到这个分支。"
    if git(wt, "status", "--porcelain"):
        git(wt, "add", "-A")
        git(wt, "commit", "-q", "-m", f"{c['标题']}（{c['任务ID']}）")
    # 分支并入过基线的新提交时，只比较这张卡自己的改动。
    rc, fork, _ = git(wt, "merge-base", f"refs/heads/{st['base']}", "HEAD", check=False)
    if rc == 0 and git(wt, "merge-base", "--is-ancestor", st["base_sha"], fork, check=False)[0] == 0:
        st["base_sha"] = fork
    files = [f for f in git(wt, "diff", "--name-only", f"{st['base_sha']}..HEAD").split("\n") if f]
    if not files:
        return "没有任何改动。请按任务卡实现。"
    extra = [f for f in files if not any(f == p or fnmatch.fnmatch(f, p) or f.startswith(p.rstrip("/") + "/") for p in c["文件"])]
    named = asked_for(st, extra)
    add_files(st, c, named, "按打回的意见")
    extra = [f for f in extra if f not in named]
    if extra:
        return "改了任务卡没列的文件，请还原：\n" + "\n".join(extra[:20])
    return run_checks(st, c["验收"], "验收命令")


def review(st, c, extra=None):
    """代码审查；extra 是主人加的检查步骤，换成只查他要求的那件事。"""
    who, phase = extra or crew(st, "审查"), extra["step"] if extra else "审查"
    wt, sha = st["worktree"], git(st["worktree"], "rev-parse", "HEAD")
    diff = git(wt, "diff", f"{st['base_sha']}..HEAD")
    if len(diff) > DIFF_CAP:
        diff = diff[:DIFF_CAP] + "\n…（太长已截断，其余请直接读文件）"
    if extra:
        duty = f"你是「{who['name']}」，负责「{phase}」这一步。代码审查已经通过，你只检查下面这件事，别的不管：\n{who['ask']}\n"
        must = "只有没达到这件事的要求，才算“必须修”。"
    else:
        duty = f"你是代码审查「{who['name']}」。"
        must = "只有这些才算“必须修”：没做到任务卡要求、bug、安全问题、靠改弱测试来通过。风格问题不打回。" + wants(who)
    prompt = f"""{duty}只读当前目录里的文件，不改文件、不提交。改动的 diff 已附在下面，看不明白才去读相关文件，不通读仓库。
验收命令脚本已经跑过并通过，不用重跑。
{must}
每条写：文件:行号、问题、改法。没有就写“没有必须修的问题”。
文件都写从仓库根目录起的完整相对路径。开发只能改任务卡列的和你点名的文件：要动没列的文件（含测试）才修得好，就在改法里写明；能不动就不要点名。
最后一行只写 VERDICT: PASS 或 VERDICT: FAIL

{project_rules(c, wt)}

任务卡：
{brief(c)}{"" if extra else memories(st)}

diff：
```diff
{diff}
```"""
    cfg = mr.load_cfg()
    order = list(lineup(who)) or list(dict.fromkeys(["gemini-helium"] + cfg["chains"]["review"]))
    dev = st["dev"]["label"]
    order = [x for x in order if x != dev] + ([dev] if dev in order else [])  # 尽量不让同一个模型自己审自己
    while order:
        label, answer, _ = ask(st, phase, order, prompt, "review")
        if git(wt, "rev-parse", "HEAD") != sha or git(wt, "status", "--porcelain"):
            # 审查前一切都已提交，退回那个提交不会丢开发的东西。
            git(wt, "checkout", "-q", "-B", st["branch"], sha)
            git(wt, "reset", "-q", "--hard", sha)
            git(wt, "clean", "-fdq")
            note(st, f"{label} {phase}时动了文件，已还原")
        m = re.findall(r"VERDICT:\s*(PASS|FAIL)", answer)
        if m:
            got = {"model": label, "verdict": m[-1], "text": answer[-5000:], "sha": sha}
            if extra:
                st.setdefault("extras", {})[phase] = {**got, "who": who["name"]}
            else:
                st["review"] = got
            st["reject"] = answer[-5000:] if m[-1] == "FAIL" else None
            save(st)
            return None if m[-1] == "PASS" else f"{phase if extra else '代码审查'}打回：\n" + answer[-5000:]
        note(st, f"{label} 没给出结论，换下一个")
        order = order[order.index(label) + 1:]
    raise Stuck(f"{phase}没有给出明确结论", "infra")


class Forwarded(Exception):
    """需求太大，已转给汪参谋。"""


def scope(st):
    """小改动：在专案里只读看一遍，定出标题、文件和测试命令，生成任务卡。开发会接着用这个会话。"""
    cid, need = st["id"], open(st["ask"], encoding="utf-8").read().strip()
    c = {**{k: [] for k in LISTS}, "任务ID": cid, "项目": st["project"], "标题": st["title"], "正文": need}
    setup(st, c)
    wt = st["worktree"]
    prompt = f"""你是程序员。先不要改任何文件，只读代码，给下面的需求定范围；定完我会让你接着开发。只看相关的文件，不通读仓库，不读当前目录以外的文件。{SAVE}

{project_rules(c, wt)}

需求：
{need}
{("补充说明（以这个为准）：" + st["extra"]) if st.get("extra") else ""}{memories(st)}

最后只输出一段 JSON，不要别的：
{{"title": "20 字以内的标题", "files": ["要改的文件，含测试文件，写全相对路径"], "check": ["只跑相关测试的命令，从仓库根目录执行", "项目有类型检查就再加一条类型检查命令"], "level": "低|中|高", "ui": "外观或布局会变就写页面路由，否则写空字符串", "big": false, "why": "一句话思路"}}
big 只在这些情况写 true：需求说不清要问主人、要拆成几张卡、要改数据库结构或权限。"""
    chains, session, sha, whole = mr.load_cfg()["chains"], None, git(wt, "rev-parse", "HEAD"), prompt
    for _ in range(3):
        label, answer, sid = ask(st, "定范围", list(lineup(crew(st, "写代码"))) or chains["code-low"], prompt, "review", session, whole)
        if git(wt, "status", "--porcelain") or git(wt, "rev-parse", "HEAD") != sha:
            git(wt, "reset", "-q", "--hard", sha)
            git(wt, "clean", "-fdq")
        session = {"label": label, "id": sid}
        try:
            o = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])
            if o.get("big"):
                rc = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.realpath(__file__)), "modelrouter.py"), "run", "汪参谋",
                                     "--spec", st["ask"], "--subject", f"{cid} 需求要拆分"], env=child_env(), stdout=subprocess.DEVNULL).returncode
                if rc:
                    raise Stuck("需求较大，但没能转给汪参谋", "infra")
                note(st, f"需求较大，已转汪参谋：{o.get('why', '')}", "已取消")
                raise Forwarded()
            c.update({"标题": str(o["title"]).replace("\n", " ")[:60], "难度": o.get("level") or "低", "文件": [str(x) for x in o["files"]],
                      "验收": [str(x) for x in o["check"]], "界面改动": f"有（{o['ui']}）" if o.get("ui") else "否"})
            bad = lint(c)
        except (ValueError, KeyError, TypeError) as e:
            bad = [f"JSON 不对：{type(e).__name__} {e}"]
        if not bad:
            break
        prompt = "范围不能用，请改正后重新只输出那段 JSON：\n- " + "\n- ".join(bad)
        whole = whole.split("\n\n上一次给的范围不能用：")[0] + "\n\n上一次给的范围不能用：\n- " + "\n- ".join(bad)
    else:
        raise Stuck("定不出可用的范围：" + "；".join(bad))
    write_card(c)
    st["title"], st["dev"], st["scoped"] = c["标题"], session, True
    note(st, f"任务卡已生成：{o.get('why', '')}")
    return c


def develop(st, c, problem):
    """problem 为 None 是第一次做，否则是要修的问题。"""
    chains, level = mr.load_cfg()["chains"], LEVELS[c.get("难度") or "低"]
    rules = f"""规则：
- 不读、不写当前目录以外的文件。
- 验收命令里用 -g 等关键词筛选测试的，新测试的名字必须包含那个关键词。
- 只在当前目录（专用 worktree，分支 {st['branch']}）里改，只改卡上列的文件，不碰主目录 {c['项目']}，不切分支、不合并、不推送。
- 依赖已经装好，不要再装，也不要加新依赖。不许改弱测试来通过。
- {SAVE}
- 能跑命令就自己跑相关测试；做完回复一两句话。提交、验收和审查由脚本负责。"""
    who = crew(st, "写代码")
    full = f"你是程序员「{who['name']}」。按任务卡写代码。\n\n{project_rules(c, st['worktree'])}\n\n{rules}{wants(who)}\n\n{brief(c)}{memories(st)}"
    if st.get("extra"):
        full += "\n\n补充说明（以这个为准）：\n" + st["extra"]
    session, panel = None, lineup(who)
    specs = {**mr.load_cfg()["candidates"], **panel}
    if st.get("strong"):
        used = {x["model"] for x in st.get("usage", []) if x["phase"] == "开发"}
        # 名单还是面板里的，换一个没写过这张卡的；谁更强按 code-high 里的账号顺序
        rank = [specs[x]["pool"] for x in chains["code-high"]]
        strong = sorted(panel, key=lambda x: rank.index(specs[x]["pool"]) if specs[x]["pool"] in rank else len(rank)) or chains["code-high"]
        labels = [x for x in strong if x not in used] or strong
        phase = "强模型修复"
    else:
        labels, session, phase = list(panel) or chains.get(f"code-{level}", chains["code"]), st.get("dev"), "开发" if problem is None else "修复"
    said = (problem or "").startswith(SAID)
    named = "审查或验收意见里点名要改的文件，任务卡没列也可以改；其他没列的照旧不动。" if st.get("reject") else ""
    fix = f"上一轮没通过，请修好：\n\n{problem}\n\n只修这些问题，规则和之前一样。{named}修完回复一两句话。"
    if said:
        more = "需要改任务卡没列的文件时可以改，并在回复最后单独一行写：FILES: 路径1, 路径2"
        fix = f"{problem}\n\n在现有改动上照着改，其他规则和之前一样。{more}。改完回复一两句话。"
    if problem:
        full += f"\n\n当前目录里已有之前的改动。{problem}\n\n请在现有改动上照着改。{more}" if said else \
            f"\n\n当前目录里已有上一轮的改动，但没通过：\n\n{problem}\n\n请在现有改动上修好。{named}"
    if problem and session and session.get("id") and session["label"] in specs and mr.available(specs[session["label"]], mr.load_state()):
        try:
            label, answer, sid = ask(st, phase, [session["label"]], fix, "dev", session, full)
        except Stuck as e:
            if e.kind != "infra":
                raise
            session = None  # 原会话续不上，换模型，带上完整任务卡
        else:
            st["dev"] = {"label": label, "id": sid, "said": answer[-1500:]}
            return widen(st, c, answer if said else "")
    # 定范围的会话已经读过代码，第一次开发直接接着用。
    first = session if problem is None and st.pop("scoped", None) else None
    label, answer, sid = ask(st, phase, labels, full, "dev", first)
    st["dev"] = {"label": label, "id": sid, "said": answer[-1500:]}
    widen(st, c, answer if said else "")


def widen(st, c, answer):
    """主人插话可能要多改几个文件：由开发写明，加进任务卡，审查时看得到。"""
    m = re.findall(r"^FILES[:：]\s*(.+)$", answer, re.M)
    new = [f for f in (x.strip(" `") for x in (m[-1] if m else "").split(",")) if f and f not in c["文件"] and not f.startswith(("/", "..", "~"))]
    add_files(st, c, new, "按主人补充的要求")
    save(st)


def add_files(st, c, new, why):
    if new:
        c["文件"] += new
        write_card(c)
        note(st, f"{why}，多改这些文件：" + "、".join(new))


def asked_for(st, files):
    """打回意见里写明完整路径的文件。不放行的话，审查要改、脚本又要还原，永远修不好。"""
    text = st.get("reject") or ""
    for d in {st["worktree"], os.path.realpath(st["worktree"])}:
        text = text.replace(d.rstrip("/") + "/", " ")  # 换成空格：file:// 链接去掉目录后，前面不留斜杠
    return [f for f in files if re.search(r"(?<![A-Za-z0-9_./-])" + re.escape(f) + r"(?![A-Za-z0-9_/-]|\.[A-Za-z0-9])", text)]


def flow(st, c):
    setup(st, c)
    if not st.get("talk"):
        st["coder"] = pick_coder(st, c["文件"])
    problem = st.pop("problem", None)
    said = take_say(st)
    if said and (problem or st.get("dev_done")):
        problem = said + (f"\n\n另外还有上次没解决的：\n{problem}" if problem else "")
    # 中断后接着跑：开发已经做完并记了会话，就直接从把关开始，不重写。
    skip_dev = problem is None and st.get("dev_done")
    while True:
        if not skip_dev:
            st["dev_done"] = False
            note(st, "开始开发" if problem is None else "照主人补充的改" if problem.startswith(SAID) else f"开始修复（第 {st['fixes']} 次）", "开发中")
            develop(st, c, problem)
            st["dev_done"] = True
            save(st)
        skip_dev = False
        problem = take_say(st)
        if problem:
            continue
        problem = gate(st, c)
        if problem is None:
            note(st, "脚本验收通过，交审查", "审查中")
            problem = review(st, c)
        for x in extras(st, "专案"):
            if problem is None:
                note(st, f"开始{x['step']}", "审查中", x["step"])
                problem = review(st, c, x)
        if problem is None and c["合并前验收"]:
            problem = run_checks(st, c["合并前验收"], "合并前验收")
        said = take_say(st)
        if said:  # 主人插的话不算修复次数
            problem = said + (f"\n\n另外，刚才的检查还发现：\n{problem}" if problem else "")
            continue
        if problem is None:
            return
        note(st, "没通过：" + problem.replace("\n", " ")[:300])
        st["last_problem"] = problem
        if st["fixes"] < MAX_FIX:
            st["fixes"] += 1
        elif not st.get("strong"):
            st["strong"] = True
            st["fixes"] += 1
        else:
            raise Stuck("修了 2 次、换强模型 1 次仍没通过。\n" + problem)


# ---------- 通知 ----------

def bot_id(name):
    return mr.load_cfg()["roles"][name]["bot"]


def popup(title, text):
    """系统通知。只在要主人处理时弹；有 state/notify-off 就不弹。"""
    if os.path.exists(os.path.join(TEAM, "state", "notify-off")):
        return
    if mr.WIN:
        ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $n = New-Object System.Windows.Forms.NotifyIcon; $n.Icon = [System.Drawing.SystemIcons]::Information; "
              "$n.Visible = $true; $n.ShowBalloonTip(8000, $env:CARD_TITLE, $env:CARD_TEXT, 'Info'); Start-Sleep 8; $n.Dispose()")
        try:  # 不等它：气泡要自己待 8 秒
            subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], env={**os.environ, "CARD_TITLE": title, "CARD_TEXT": text},
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
        return
    script = ["on run argv", 'display notification (item 2 of argv) with title (item 1 of argv) sound name "Glass"', "end run"]
    try:
        subprocess.run(["osascript", *[x for line in script for x in ("-e", line)], title, text], capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def owner_desk(st):
    """要主人决定的事告诉谁：当场改的回到那个聊天，其他的交给 Alex管家。"""
    return st.get("coder") or {"name": CREW["写代码"]} if st.get("talk") else {"name": "Alex管家"}


def send(st, who, subject, body, tell=False):
    """只在需要人或 bot 决定时发一条，优先回到当初派活的聊天。who 是名字，或分工里的 {bot, name}。"""
    target = who.get("bot") if isinstance(who, dict) else None
    who = who["name"] if isinstance(who, dict) else who
    if who == "Alex管家" or tell:
        popup({"卡住": "卡住了，需要你决定", "已合并": "已合并到本地"}.get(st["status"], "做完了，等你批准"), st["title"])
    target = target or bot_id(who)
    chat = "new"  # 不落到主聊天：主聊天最长，每条消息都要把它整个重读一遍
    if st.get("from_chat"):
        try:
            p = subprocess.run(["orca", "bot", "chats", "--bot", target, "--json"], capture_output=True, text=True, timeout=30)
            # 只认编号，而且要还开着：别人的聊天编号也会出现在消息正文里，关掉的聊天收不到
            if any(c.get("id") == st["from_chat"] and not c.get("closed") for c in json.loads(p.stdout)["result"]["chats"]):
                chat = st["from_chat"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired):
            pass
    f = os.path.join(CARDS, f"{st['id']}.msg.md")
    open(f, "w", encoding="utf-8", newline="\n").write(mr.cmds(body))
    ok, out = mr.send_bot(target, subject, f, chat, env=child_env())
    if not ok and chat != "new":  # 原来的聊天发不进去（比如刚被关掉），换个新聊天再发一次
        ok, out = mr.send_bot(target, subject, f, "new", env=child_env())
    note(st, f"通知 {who}{'' if ok else ' 失败：' + out[-150:]}")
    return ok


def report(st, c):
    use = st.get("usage", [])
    lines = [f"# {st['id']} {c['标题']}", "", f"状态：{st['status']}", f"分支：`{st['branch']}`　基线：`{st['base_sha'][:7] if st.get('base_sha') else '-'}`",
             f"worktree：`{st['worktree']}`", f"自动修复：{st['fixes']} 次{'（含强模型）' if st.get('strong') else ''}"]
    if st.get("base_sha") and os.path.isdir(st["worktree"]):
        lines += ["", "```", git(st["worktree"], "diff", "--stat", f"{st['base_sha']}..HEAD"), "```"]
    if st.get("reason"):
        lines += ["", "## 卡在哪里", st["reason"]]
    lines += ["", "## 验收"] + [f"- {'✅' if x['ok'] else '❌'} {x['title']}：`{x['cmd']}`" for x in st.get("checks", [])]
    if st.get("review"):
        lines += ["", f"## 审查（{st['review']['model']}）", st["review"]["text"]]
    if "memory" in st:
        lines += ["", "## 带上的记忆"] + ([f"- {'未确认' if m['pending'] else '已确认'}，{m['score']} 分：{m['title']}（{m['path']}）" for m in st["memory"]] or ["- 没有足够相关的，没带"])
    lines += ["", "## 用量", "| 阶段 | 模型 | 秒 | 输入 | 其中缓存 | 输出 |", "|---|---|---|---|---|---|"]
    lines += [f"| {u['phase']} | {u['model']} | {u['secs']} | {u['in'] + u['cached']} | {u['cached']} | {u['out']} |" for u in use]
    path = os.path.join(TASKS, f"{st['id']}-report.md")
    open(path, "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
    return path


def need_cards(need):
    """一个需求下的所有卡（包括还没开始的）。"""
    out = []
    for p in glob.glob(os.path.join(TASKS, "*.md")):
        if ID_RE.match(os.path.basename(p)[:-3]):
            c = parse_card(p)
            if c and c.get("需求") == need:
                out.append(c["任务ID"])
    return sorted(out)


def passed(st, c):
    """代码、审查（和设计）都过了：大需求等汪参谋一次性验收，小改动直接等主人批准。"""
    st.pop("reason", None)
    st["passed_sha"] = git(st["worktree"], "rev-parse", "HEAD")
    need = c.get("需求")
    note(st, "全部通过", "待验收" if need else "待批准")
    path = report(st, c)
    for other in all_states():
        if other.get("after") == st["id"] and other["status"] == "待做":
            launch(other["id"])
    if not need:
        pre = st.get("pre_ok")
        if pre and pre["sha"] == st["passed_sha"] and not heard(st):
            return merge_now(st, c, pre["text"], path)
        again = "主人之前同意过，但审查后代码又改了，请主人再看一眼。" if pre else ""
        send(st, owner_desk(st), f"{st['id']} 待主人批准",
             f"{st['id']}「{c['标题']}」已开发、验收、审查通过，等主人批准合并。{again}\n报告：{path}\n请用一句话告诉主人；"
             f"主人说“可以”后运行：~/.orca/team/bin/card merge {st['id']} --ok \"主人原话\"。主人没明确同意就不要合并。", tell=True)
        return
    states = [load(i) for i in need_cards(need)]
    if all(s and s["status"] in ("待验收", "待批准", "已合并", "已取消") for s in states):
        lines = "\n".join(f"- {s['id']}：{os.path.join(TASKS, s['id'] + '-report.md')}" for s in states if s["status"] == "待验收")
        boss = crew(st, "验收")
        body = (f"需求 {need} 的卡都已通过，请一次性验收，只读报告，不重跑测试：\n{lines}{wants(boss)}\n"
             f"通过：~/.orca/team/bin/card accept {need}\n有问题：~/.orca/team/bin/card retry <卡ID> --note \"要改什么\"")
        if not send(st, boss, f"{need} 全部完成，待验收", body):
            send(st, "Alex管家", f"{need} 没人验收", f"没能联系上负责验收的 {boss['name']}。请告诉主人，由主人决定谁来验收。\n{body}")


def merge_now(st, c, ok, path):
    """主人在聊天里已经说可以合并，而且审查没再改过代码：直接合并，不重复问。"""
    with locked(f"op-{st['id']}"):
        now = load(st["id"])
        if now["status"] != "待批准":
            return
        try:
            cmd_merge(now, argparse.Namespace(ok=ok, told=True))
            head, body = "已合并", f"审查通过，已按主人说的合并到本地 {now['base']}，没有推送。报告：{path}\n请一句话告诉主人；这是要上线的改动，就顺便问要不要发布。"
        except (SystemExit, Stuck) as e:
            head, body = "没能合并", f"审查通过了，但没能合并：{str(e)[:600]}\n报告：{path}\n请告诉主人原因，处理好再运行 ~/.orca/team/bin/card merge {st['id']} --ok \"主人原话\"。"
    send(now, owner_desk(now), f"{st['id']} {head}", f"{st['id']}「{c['标题']}」{body}", tell=True)


def chat_steps(st, c):
    """要在 bot 自己聊天里做的检查：页面有变化就审外观，再加上主人加的。"""
    ui = c.get("界面改动", "否") not in ("", "否", "无")
    return ([{**crew(st, "审外观"), "step": "审外观"}] if ui else []) + extras(st, "聊天")


def look_again(st):
    """同一张卡再请 UI姐 看时，只查上次打回的和这次改到的。对不上提交记录就返回空，按首次审。"""
    last = st.get("looked")
    if not last or not last.get("sha") or git(st["worktree"], "merge-base", "--is-ancestor", last["sha"], "HEAD", check=False)[0]:
        return ""
    files = [f for f in git(st["worktree"], "diff", "--name-only", f"{last['sha']}..HEAD").split("\n") if f]
    failed = last["verdict"] == "fail"
    shown = "\n".join(f"- {f}" for f in files[:20]) + (f"\n- …共 {len(files)} 个" if len(files) > 20 else "")
    return ("\n这是复查，不是重新审，省着做：\n"
            + (f"- 上次打回的内容在 {last['note']}，先读它，逐条核对 P0、P1 改好没有。\n" if failed else "- 上次已经通过，之后代码又改过，只看这次改动有没有弄坏外观。\n")
            + f"- 看改了什么：git diff {last['sha'][:12]}..HEAD。改到的文件：\n{shown or '- 没有文件变化'}\n"
            "- 只打开受影响的页面和状态，只截有关的尺寸；没改到的页面不再截图。\n"
            "- 评审资料和整份保留清单不用重读，拿不准某一条时才查那一条。\n"
            "- 只有上次的 P0、P1 没改好，或这次改动带来新的 P0、P1，才打回；其他写成建议。\n"
            "- 如果这次其实是整页重做，就按首次评审的标准完整审。\n")


def next_chat(st, c):
    """派下一个聊天里的检查；都做完就算通过。"""
    todo, i = chat_steps(st, c), st.get("chat_at", 0)
    if i >= len(todo):
        return passed(st, c)
    x, cid, look = todo[i], st["id"], todo[i]["step"] == "审外观"
    what, cmd = ("审设计", "design") if look else (x["step"], "check")
    out = f"{TASKS}/{cid}-design.md" if look else f"{TASKS}/{cid}-check-{i}.md"
    st["chat_note"] = out
    if os.path.exists(out) and not look:
        os.remove(out)  # 上一轮的结论，不能算到这一轮
    note(st, f"等 {x['name']} {what}", "设计审查", x["step"])
    path = report(st, c)
    body = (f"{cid}「{c['标题']}」代码已通过，请{what if look else f'做「{what}」'}。{wants(x)}\n" + (f"页面：{c['界面改动']}\n" if look else "")
            + f"worktree：{st['worktree']}（只检查，不改代码）\n报告：{path}\n" + (look_again(st) if look else "")
            + f"结论写进 {out}，然后运行：\n~/.orca/team/bin/card {cmd} {cid} pass\n"
            f"或 ~/.orca/team/bin/card {cmd} {cid} fail --note-file {out}\n不用再通知别人，流程会自动继续。")
    if not send(st, x, f"{cid} {what}", body):
        stuck(st, c, Stuck(f"{x['step']}没能派给 {x['name']}", "infra"))


def stuck(st, c, e):
    st["reason"], st["stuck_kind"] = str(e)[:4000], e.kind
    note(st, "卡住：" + str(e).replace("\n", " ")[:300], "卡住")
    path = report(st, c)
    base = f"{st['id']}「{c['标题']}」卡住了。\n原因：{str(e)[:600]}\n报告：{path}\n"
    if e.kind == "work" and not st.get("consulted") and not st.get("talk"):
        st["consulted"] = True
        save(st)
        if send(st, "汪参谋", f"{st['id']} 卡住，请看一次",
                base + f"请判断是任务卡写得不清、方向不对，还是环境问题。只有这一次机会：\n"
                f"- 能解决：需要的话先改任务卡 {card_path(st['id'])}，再运行 ~/.orca/team/bin/card retry {st['id']} --note \"具体怎么改\"\n"
                f"- 不能解决：把一句话原因和选项告诉 Alex管家，让主人决定。不要自己写代码。"):
            return
    send(st, owner_desk(st), f"{st['id']} 卡住，需要主人决定",
         base + f"请整理成一句话和选项给主人。主人定了以后：~/.orca/team/bin/card retry {st['id']} --note \"主人的意思\"，或 card cancel {st['id']}。"
         + (f"\n想接着在聊天里改：~/.orca/team/bin/card take {st['id']}" if st.get("talk") else ""), tell=True)


def launch(cid):
    """在后台独立运行，派活的 bot 可以马上结束这一轮。"""
    os.makedirs(CARDS, exist_ok=True)
    out = open(os.path.join(CARDS, f"{cid}.log"), "a", encoding="utf-8", newline="\n")
    # Windows：先试着脱离 Orca 的进程组，不然聊天一关它也被关掉；不让脱离就照常开。
    for flags in (0x01000200, 0x200) if mr.WIN else (0,):
        try:
            subprocess.Popen([sys.executable, os.path.realpath(__file__), "_run", cid], stdin=subprocess.DEVNULL,
                             stdout=out, stderr=out, start_new_session=True, cwd=TEAM, env=child_env(), creationflags=flags)
            return
        except PermissionError:
            if flags != 0x01000200:
                raise


def _run(cid):
    run = locked(f"run-{cid}", blocking=False)
    if not run:
        return 0
    st = load(cid)
    if not st or st["status"] in CLOSED:
        return 0
    has_card = os.path.exists(card_path(cid))
    c = parse_card(card_path(cid)) if has_card else None
    bad = [] if st.get("ask") and not has_card else lint(c) if c else ["任务卡头部格式不对"]
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    st["pid"] = os.getpid()
    save(st)
    slot = None
    while not slot:
        slot = next((f for f in (locked(f"slot-{i}", blocking=False) for i in range(SLOTS)) if f), None)
        if not slot:
            time.sleep(5)
    try:
        if bad:
            raise Stuck("任务卡有问题：" + "；".join(bad))
        if "memory" not in st:
            recall(st, c["标题"] if c else st["title"], c["正文"] if c else open(st["ask"], encoding="utf-8").read().strip())
        if not c:
            c = scope(st)
        while True:
            try:
                flow(st, c)
                st["chat_at"] = 0
                next_chat(st, c)
            except Stuck as e:
                if e.kind != "work" or not heard(st):
                    raise
            # 收尾这几秒里主人又插了话：接着改。
            st = load(cid)
            if not heard(st) or st["status"] in CLOSED:
                break
            st["fixes"], st["strong"], st["problem"] = 0, False, take_say(st)
    except Forwarded:
        return 0
    except Stuck as e:
        stuck(st, c or {"标题": st["title"]}, e)
    except Exception as e:
        stuck(st, c or {"标题": st["title"]}, Stuck(f"流程脚本出错：{type(e).__name__}: {e}", "infra"))
        raise
    return 0


# ---------- 子命令 ----------

def new_id():
    day = time.strftime("%Y%m%d")
    names = os.listdir(TASKS) + [s["id"] for s in all_states()]
    used = [int(m.group(1)) for f in names if (m := re.match(rf"D-{day}-(\d{{2,3}})", f))]
    return f"D-{day}-{max(used, default=0) + 1:02d}"


def write_card(c):
    head = [f"{k}: {c[k]}" for k in ("任务ID", "项目", "标题", "难度", "需求", "依赖", "基线", "界面改动") if c.get(k)]
    for k in LISTS:
        if c[k]:
            head += [f"{k}:"] + [f"- {x}" for x in c[k]]
    open(card_path(c["任务ID"]), "w", encoding="utf-8", newline="\n").write("---\n" + "\n".join(head) + "\n---\n" + c["正文"] + "\n")


def cmd_new(a):
    os.makedirs(TASKS, exist_ok=True)
    guard = locked("new")
    cid = a.id or new_id()
    if os.path.exists(card_path(cid)):
        sys.exit(f"{cid} 已存在：{card_path(cid)}")
    c = {"任务ID": cid, "项目": a.project, "标题": a.title, "难度": a.level, "需求": a.need, "依赖": a.after, "基线": a.base,
         "界面改动": a.ui or "否", "文件": [f.strip() for f in a.files.split(",") if f.strip()], "准备": a.setup, "验收": a.check,
         "合并前验收": a.final, "正文": open(a.body_file, encoding="utf-8-sig").read().strip()}
    bad = lint(c)
    if bad:
        sys.exit("任务卡没建成：\n- " + "\n- ".join(bad))
    write_card(c)
    guard.close()
    print(f"{cid} 已写好：{card_path(cid)}")
    return start(cid) if a.start else 0


def cmd_ask(a):
    os.makedirs(TASKS, exist_ok=True)
    guard = locked("new")
    body = (sys.stdin.read() if a.body_file == "-" else open(a.body_file, encoding="utf-8-sig").read()).strip()
    project = os.path.realpath(os.path.expanduser(a.project))
    if not body or not os.path.isdir(project) or git(project, "rev-parse", "--git-dir", check=False)[0]:
        sys.exit("需求是空的，或项目不是 git 仓库。")
    cid = new_id()
    need = os.path.join(TASKS, f"{cid}-需求.md")
    open(need, "w", encoding="utf-8", newline="\n").write(body + "\n")
    title = next(x.strip("# ").strip() for x in body.split("\n") if x.strip("# ").strip())[:40]
    st = register(cid, {"标题": title, "项目": project, "基线": a.base})
    st["ask"] = need
    note(st, "已登记", "开卡中")
    guard.close()
    launch(cid)
    print(f"{cid} 已开始，在专案里自动定范围、开发、验收和审查。需要你时会收到消息，现在可以结束这一轮，不用轮询，也不用自己读代码。")
    return 0


def cmd_live(a):
    """主人在聊天里边看边改。只建 worktree、登记，活由聊天里的 bot 直接干。"""
    os.makedirs(TASKS, exist_ok=True)
    guard = locked("new")
    body = (sys.stdin.read() if a.body_file == "-" else open(a.body_file, encoding="utf-8-sig").read()).strip()
    project = os.path.realpath(os.path.expanduser(a.project))
    if not body or not os.path.isdir(project) or git(project, "rev-parse", "--git-dir", check=False)[0]:
        sys.exit("需求是空的，或项目不是 git 仓库。")
    title = next(x.strip("# ").strip() for x in body.split("\n") if x.strip("# ").strip())[:40]
    if not a.here and move_on(a, project, title, body):
        return 0
    cid = new_id()
    c = {**{k: [] for k in LISTS}, "任务ID": cid, "项目": project, "标题": title, "正文": body, "基线": a.base}
    st = register(cid, c)
    write_card(c)
    note(st, "在聊天里当场改", go_live(st))
    guard.close()
    try:
        setup(st, c)
    except Stuck as e:
        note(st, f"没建成：{e}", "已取消")
        sys.exit(f"{cid} 没建成，已取消：{e}")
    recall(st, title, body)
    save(st)
    return hand_over(st, c)


def this_chat():
    return os.environ.get("ORCA_AGENT_SESSION_ID", "").replace("orca_session_id:", "")


def chat_owner(chat):
    """这个聊天是哪个 bot 的：按聊天的文件夹找。只读 Orca 的库，找不到返回空。"""
    db = Path(mr.ORCA_DATA, "agent-session-domain.db")
    for flag in ("mode=ro", "mode=ro&immutable=1"):
        con = None
        try:
            con = sqlite3.connect(f"{db.as_uri()}?{flag}", uri=True, timeout=2)
            row = con.execute("select record_json from agent_session_records where session_id=?", (chat,)).fetchone()
            with open(os.path.join(json.loads(row[0])["launchDirectory"], "bot.json"), encoding="utf-8") as f:
                return json.load(f)["id"]
        except (sqlite3.Error, OSError, ValueError, TypeError, KeyError):
            continue
        finally:
            if con:
                con.close()
    return None


def cmd_fresh(a):
    """把新需求连同主人原话转到自己的新聊天，不背着旧内容做。"""
    body = (sys.stdin.read() if a.body_file == "-" else open(a.body_file, encoding="utf-8-sig").read()).strip()
    bot = chat_owner(this_chat())
    if not body or not bot:
        sys.exit("需求是空的。" if not body else "认不出这是哪个 bot 的聊天，没转成。就在这里做，并告诉主人可以自己开个新聊天。")
    title = next(x.strip("# ").strip() for x in body.split("\n") if x.strip("# ").strip())[:40]
    os.makedirs(CARDS, exist_ok=True)
    f = os.path.join(CARDS, ".fresh-chat.md")
    open(f, "w", encoding="utf-8", newline="\n").write("主人在另一个聊天里提了新需求，在这个新聊天里做，直接回答主人，不用回头看旧聊天。主人的话：\n\n" + body)
    ok, out = mr.send_bot(bot, f"新需求：{title}", f, "new", env=child_env())
    if not ok:
        sys.exit(f"没转成，就在这里做：{out.strip()[-150:]}")
    print(f"已转到新聊天「新需求：{title}」，那边会马上开始。现在只告诉主人一句：到那个新聊天里接着看。然后结束这一轮，不要在这里做。")
    return 0


def move_on(a, project, title, body):
    """一个需求一个聊天：这个聊天已经改过别的需求，就把新需求交到新聊天，不背着旧内容继续。没交成就留在这里做。"""
    chat = this_chat()
    old = next((s["id"] for s in all_states() if chat and s.get("talk") and s.get("from_chat") == chat and s["status"] != "已取消"), None)
    bot = chat_owner(chat) if old else None
    if not bot:
        return False
    f = os.path.join(CARDS, ".next-chat.md")
    open(f, "w", encoding="utf-8", newline="\n").write(mr.cmds(
        "主人在另一个聊天里提了新需求，在这个新聊天里做，不用回头看旧聊天。先开工，再告诉主人看效果的地址：\n"
        f"~/.orca/team/bin/card live --project '{project}'{f' --base {a.base}' if a.base else ''} --body-file - <<'EOF'\n{body}\nEOF"))
    ok, out = mr.send_bot(bot, f"新需求：{title}", f, "new", env=child_env())
    if not ok:
        mr.log(f"新需求没能换到新聊天，留在原聊天做：{out.strip()[-150:]}")
        return False
    print(f"这个聊天已经做过 {old}，为了不反复重读旧内容，新需求已放到新聊天「新需求：{title}」，那边会马上开工。\n"
          "现在只告诉主人一句：到那个新聊天里接着看和改。然后结束这一轮，不要在这里改代码。\n"
          f"如果这其实是 {old} 的后续修改，不是新需求：主人确认后用 card take {old}；主人坚持在这里做，重新运行并加 --here。")
    return True


def go_live(st):
    st["live"] = st["talk"] = True
    st["coder"] = crew(st, "写代码")
    st["from_chat"] = this_chat() or st.get("from_chat")
    for k in ("pid", "doing", "pre_ok", "problem", "reason"):
        st.pop(k, None)
    return "开发中"


def hand_over(st, c):
    cid = st["id"]
    print(f"""{cid} 建好了，面板里已经能看到。现在由你在聊天里直接改：
- 只在这里改：{st['worktree']}（分支 {st['branch']}）。不碰主目录 {st['project']}，不切分支、不推送。
- 主人要看效果，就在这个目录启动页面，端口用 {card_env(st)['PW_PORT']}，把地址发给主人。改一点、看一点，听主人的。
- 主人满意了，运行：~/.orca/team/bin/card done {cid} --check "只跑相关测试或类型检查的命令" --note "最后定下来改成什么样"
  主人说了可以合并，就加上 --ok "主人原话"，审查通过会自动合并；没说就不要加。
- 主人不要了：~/.orca/team/bin/card cancel {cid}

{project_rules(c, st['worktree'])}{memories(st)}""")
    return 0


def cmd_done(st, a):
    if not st.get("live"):
        sys.exit(f"{st['id']} 不是在聊天里当场改的卡，现在是“{st['status']}”。")
    c, wt = parse_card(card_path(st["id"])), st["worktree"]
    if git(wt, "branch", "--show-current") != st["branch"]:
        sys.exit(f"{wt} 当前不在分支 {st['branch']}，请切回来再交。")
    if a.title:
        c["标题"] = st["title"] = a.title[:60]
    if git(wt, "status", "--porcelain"):
        git(wt, "add", "-A")
        git(wt, "commit", "-q", "-m", f"{c['标题']}（{st['id']}）")
    fork = git(wt, "merge-base", f"refs/heads/{st['base']}", "HEAD")
    c["文件"] = [f for f in git(wt, "diff", "--name-only", f"{fork}..HEAD").split("\n") if f]
    if not c["文件"]:
        sys.exit("还没有任何改动，不用交。主人不要了就 card cancel。")
    c["验收"] = a.check
    if a.ui:
        c["界面改动"] = f"有（{a.ui}）"
    if a.note:
        c["正文"] += f"\n\n主人在聊天里最后定下来的（以这个为准）：\n{a.note}"
    bad = lint(c)
    if bad:
        sys.exit("还不能交：\n- " + "\n- ".join(bad))
    write_card(c)
    st.update(live=False, base_sha=fork, dev_done=True, fixes=0, strong=False, dev={"label": "oc-deepseek-v4.1-flash", "id": None})
    st.pop("scoped", None)
    if (a.ok or "").strip():
        st["pre_ok"] = {"text": a.ok.strip(), "sha": git(wt, "rev-parse", "HEAD")}
    note(st, "当场改完了，交脚本验收", "开发中")
    launch(st["id"])
    print(f"{st['id']} 已交验收和审查，改了 {len(c['文件'])} 个文件：{'、'.join(c['文件'][:20])}\n"
          f"{'通过后会自动合并' if st.get('pre_ok') and not st.get('need') else '通过后会来问主人要不要合并'}，结果会发回这个聊天。现在可以结束这一轮，不用轮询。")
    return 0


def cmd_take(st, a):
    if st.get("live"):
        return hand_over(st, parse_card(card_path(st["id"])))
    if st["status"] not in REDO or is_running(st["id"]):
        sys.exit(f"{st['id']} 现在是“{st['status']}”，不能接回聊天。" + ("正在跑的可以用 card say 插话。" if st["status"] in RUNNING else ""))
    if not os.path.isdir(st["worktree"]) or not os.path.exists(card_path(st["id"])):
        sys.exit(f"{st['id']} 还没有可以接着改的代码，用 card retry。")
    note(st, "接回聊天里继续改", go_live(st))
    return hand_over(st, parse_card(card_path(st["id"])))


def cmd_say(st, a):
    cid, text = st["id"], a.text.strip()
    if not text:
        sys.exit("要写明说什么。")
    if st.get("live"):
        sys.exit(f"{cid} 正在聊天里改，直接在那个聊天里说就行。")
    if st["status"] in CLOSED:
        sys.exit(f"{cid} 已经是“{st['status']}”，要再改请开新卡。")
    if st["status"] in REDO and not is_running(cid):
        return redo(st, text)
    if st["status"] == "待做":
        st["extra"] = "\n".join(x for x in (st.get("extra"), text) if x)
        note(st, "主人插话：" + text)
        print("记下了，开始做的时候会照着做。")
        return 0
    with locked(f"say-{cid}"):
        open(say_path(cid), "a", encoding="utf-8", newline="\n").write(text + "\n")
    for _ in range(15):  # 正好赶上流程收尾时，自己接着处理，不让话丢掉
        if not is_running(cid):
            break
        time.sleep(0.1)
    st = load(cid)
    if not is_running(cid) and heard(st) and st["status"] in REDO:
        os.remove(say_path(cid))
        return redo(st, text)
    print("收到，做完手上这一步就照着改。")
    return 0


def redo(st, text):
    st["fixes"], st["strong"] = 0, False
    st["extra"] = "\n".join(x for x in (st.get("extra"), text) if x)
    note(st, "主人插话：" + text)
    ready = st.get("dev") and os.path.exists(card_path(st["id"]))
    return restart(st, SAID + text if ready else None)


def register(cid, c):
    base = c.get("基线") or ("develop" if git(c["项目"], "rev-parse", "-q", "--verify", "refs/heads/develop", check=False)[0] == 0
                             else git(c["项目"], "branch", "--show-current"))
    if not base:
        sys.exit("主目录不在任何分支上，请写明“基线”。")
    return {"id": cid, "title": c["标题"], "project": c["项目"], "need": c.get("需求"), "after": c.get("依赖"), "status": "待做",
            "since": time.time(), "base": base, "flow": read_flow(), "branch": f"card/{cid}", "fixes": 0,
            "worktree": os.path.join(WORKSPACES, os.path.basename(c["项目"]), cid.lower()),
            "from_chat": this_chat()}


def start(cid):
    st = load(cid)
    if st and st["status"] != "待做":
        print(f"{cid} 已经派过，状态：{st['status']}。不要重复派；卡住后用 card retry。")
        return 0
    if not os.path.exists(card_path(cid)):
        sys.exit(f"没有这张卡：{card_path(cid)}")
    c = parse_card(card_path(cid))
    if not c:
        sys.exit("这是旧格式的卡，用 card new 重新生成。")
    bad = lint(c)
    if bad:
        sys.exit("任务卡有问题：\n- " + "\n- ".join(bad))
    if not st:
        st = register(cid, c)
        note(st, "已登记")
    if c.get("依赖"):
        dep = load(c["依赖"])
        if not dep or dep["status"] not in ("待验收", "待批准", "已合并"):
            print(f"{cid} 已排队，等 {c['依赖']} 通过后自动开始。")
            return 0
    launch(cid)
    print(f"{cid} 已开始，在后台自动跑完开发、验收和审查。需要你时会收到消息，现在可以结束这一轮，不用轮询。")
    return 0


def restart(st, problem=None):
    if is_running(st["id"]):
        sys.exit(f"{st['id']} 正在跑，等它停下再操作。")
    st.pop("pre_ok", None)  # 又要改代码，之前的同意不算数
    if problem:
        st["problem"] = problem
    note(st, "重新开始", "开发中" if os.path.exists(card_path(st["id"])) else "开卡中")
    launch(st["id"])
    print(f"{st['id']} 已重新开始。")
    return 0


def cmd_retry(st, a):
    if st["status"] not in ("卡住", "待验收", "待批准"):
        sys.exit(f"{st['id']} 现在是“{st['status']}”，不能 retry。")
    st["fixes"], st["strong"] = 0, False
    st["ready"] = st.get("ready") and st.get("stuck_kind") != "infra"
    problem = a.note
    if not problem and st.get("dev") and st.get("stuck_kind") != "infra":
        problem = st.get("last_problem")
    if a.note:
        st["extra"] = a.note
    if not st.get("dev") or not os.path.exists(card_path(st["id"])):
        problem = None
    return restart(st, problem)


def cmd_design(st, a):
    if st["status"] != "设计审查":
        sys.exit(f"{st['id']} 现在是“{st['status']}”，不在等设计结论。")
    c, step = parse_card(card_path(st["id"])), st.get("step") or "审外观"
    who, look = crew(st, step)["name"], step == "审外观"
    file = a.note_file or st.get("chat_note")
    text = open(file, encoding="utf-8-sig").read() if file and os.path.exists(file) else ""
    if look and (a.verdict == "pass" or a.note_file):
        # 结论文件下一轮会被覆盖，打回的内容另存一份，复查时照着核对。
        kept = f"{TASKS}/{st['id']}-design-last.md"
        if a.verdict == "fail":
            open(kept, "w", encoding="utf-8", newline="\n").write(text)
        st["looked"] = {"sha": git(st["worktree"], "rev-parse", "HEAD", check=False)[1], "verdict": a.verdict, "note": kept}
    if not look:
        st.setdefault("extras", {})[step] = {"who": who, "verdict": "PASS" if a.verdict == "pass" else "FAIL", "text": text[-5000:]}
    if a.verdict == "pass":
        note(st, f"{who}：{'设计' if look else step}通过")
        st["chat_at"] = st.get("chat_at", 0) + 1
        next_chat(st, c)
        print("已记录，流程继续。")
        return 0
    if not a.note_file:
        sys.exit("打回要用 --note-file 写明问题")
    st["reject"] = text[-5000:]
    fails = st.setdefault("check_fails", {})
    fails[step] = fails.get(step, 0) + 1
    if fails[step] > MAX_DESIGN:
        stuck(st, c, Stuck(f"{'设计' if look else step}第 3 次打回：\n" + text[-2500:]))
        print("第 3 次打回，已转给汪参谋决定。")
        return 0
    st["fixes"], st["strong"] = 1, False
    return restart(st, ("设计审查打回，只改 P0、P1：\n" if look else f"{step}打回：\n") + text[-5000:])


def cmd_accept(target):
    ids = [target] if load(target) else need_cards(target)
    todo = [s for s in map(load, ids) if s and s["status"] == "待验收"]
    if not todo:
        sys.exit(f"{target} 没有待验收的卡。")
    for s in todo:
        note(s, f"{crew(s, '验收')['name']}验收通过", "待批准")
        report(s, parse_card(card_path(s["id"])))
    names = "、".join(s["id"] for s in todo)
    send(todo[-1], "Alex管家", f"{target} 待主人批准",
         f"{target} 已全部开发、审查并由{crew(todo[-1], '验收')['name']}验收：{names}。\n报告：{TASKS}/<卡ID>-report.md\n请用一句话告诉主人；"
         f"主人说“可以”后按顺序逐张运行：~/.orca/team/bin/card merge <卡ID> --ok \"主人原话\"。主人没明确同意就不要合并。")
    print(f"已转为待批准：{names}")
    return 0


def cmd_merge(st, a):
    """只做快进合并，不推送。基线有新提交时，先并进任务分支重跑验收。"""
    if st["status"] != "待批准":
        sys.exit(f"{st['id']} 现在是“{st['status']}”，还不能合并。")
    if not a.ok.strip():
        sys.exit("--ok 要写主人同意的原话。")
    c, repo, wt, base = parse_card(card_path(st["id"])), st["project"], st["worktree"], st["base"]
    if git(wt, "rev-parse", "HEAD") != st["passed_sha"] or git(wt, "status", "--porcelain"):
        sys.exit("通过审查之后分支又有改动，不能合并。先 card retry 重新验收。")
    old = git(repo, "rev-parse", f"refs/heads/{base}")
    if git(wt, "merge-base", "--is-ancestor", old, "HEAD", check=False)[0]:
        rc, _, err = git(wt, "merge", "--no-edit", old, check=False)
        if rc:
            git(wt, "merge", "--abort", check=False)
            sys.exit(f"和 {base} 的新改动有冲突，没有合并。请 card retry {st['id']} --note \"先合入 {base} 并解决冲突\"。")
        bad = run_checks(st, c["验收"] + c["合并前验收"], "同步基线后验收")
        if bad:
            git(wt, "reset", "-q", "--hard", st["passed_sha"])
            sys.exit(f"并入 {base} 的新改动后验收没过，没有合并：\n{bad[-1500:]}")
    new = git(wt, "rev-parse", "HEAD")
    used = [b.split("\n")[0][9:] for b in git(repo, "worktree", "list", "--porcelain").split("\n\n") if f"branch refs/heads/{base}" in b.split("\n")]
    if used:
        if git(used[0], "status", "--porcelain"):
            sys.exit(f"{base} 正在 {used[0]} 里使用，而且有没提交的改动。为了不碰它们，没有合并；等那边提交后再试。")
        git(used[0], "merge", "--ff-only", new)
    else:
        git(repo, "update-ref", "-m", f"card merge {st['id']}", f"refs/heads/{base}", new, old)
    st["approved"], st["merged_sha"] = a.ok, new
    note(st, f"主人同意：{a.ok}；已合进 {base} {new[:7]}（未推送）", "已合并")
    report(st, c)
    print(f"{st['id']} 已合进本地 {base}（{new[:7]}），没有推送。worktree 还留着：{wt}\n要上线的改动：问主人要不要发布；主人说发，就把卡号和发布到哪里交给运维叔。")
    done = [load(i) for i in need_cards(st["need"])] if st.get("need") else []
    if not st.get("need") and not getattr(a, "told", False) and not os.environ.get("ORCA_AGENT_SESSION_ID"):
        # 主人在面板上点的合并，没有 bot 在场：告诉负责的聊天，由它问要不要发布。
        send(st, owner_desk(st), f"{st['id']} 已合并", f"主人在面板里批准了 {st['id']}「{c['标题']}」，已合并到本地 {base}，没有推送。\n"
             "如果是要上线的改动，请用一句话问主人要不要发布；主人说发，就把卡号和发布到哪里交给运维叔。不用上线的就只回一句已合并。")
    if done and all(s and s["status"] in CLOSED for s in done):
        send(st, "Alex管家", f"{st['need']} 全部合并了", f"需求 {st['need']} 的卡都已合并到本地 {base}：{'、'.join(s['id'] for s in done if s['status'] == '已合并')}。没有推送，也没有发布。\n"
             "请用一句话问主人要不要发布；主人说发，就把需求ID、卡号和发布到哪里交给运维叔。", tell=True)
    return 0


def purge(st):
    """删掉这张卡自己的 worktree 和分支。对不上号就什么都不删；中途失败可以再来一次。"""
    cid, repo, wt, branch = st["id"], st["project"], os.path.realpath(st["worktree"]), st["branch"]
    own = os.path.realpath(os.path.join(WORKSPACES, os.path.basename(repo), cid.lower()))
    if branch != f"card/{cid}" or os.path.normcase(wt) != os.path.normcase(own):
        sys.exit(f"{cid} 的分支或文件夹不是按卡号建的，没有删：{branch}，{wt}")
    waits = [s["id"] for s in all_states() if s.get("after") == cid and s["status"] not in CLOSED and not os.path.isdir(s["worktree"])]
    if waits:
        sys.exit(f"{'、'.join(waits)} 要从这张卡的分支接着做，还没开始，所以没有删。先处理那张卡。")
    trees = {}
    for b in git(repo, "worktree", "list", "--porcelain").split("\n\n"):
        lines = b.split("\n")
        trees[os.path.normcase(os.path.realpath(lines[0][9:]))] = next((x[7:] for x in lines if x.startswith("branch ")), "")
    here = os.path.normcase(wt)
    if here in trees:
        if trees[here] != f"refs/heads/{branch}":
            sys.exit(f"{wt} 里现在不是 {branch}，没有删。")
        git(repo, "worktree", "remove", "--force", wt)
    elif os.path.exists(wt):
        sys.exit(f"{wt} 不是这个专案的 worktree，没有删。")
    rc, sha, _ = git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False)
    if rc == 0:
        git(repo, "branch", "-D", branch)
    return sha[:12]


def cmd_cancel(st, a):
    if st["status"] in CLOSED:
        sys.exit(f"{st['id']} 已经是“{st['status']}”。")
    if is_running(st["id"]) and st.get("pid"):
        try:
            mr.kill_tree(st["pid"]) if mr.WIN else os.kill(st["pid"], signal.SIGTERM)
        except ProcessLookupError:
            pass
        for _ in range(50):
            if not is_running(st["id"]):
                break
            time.sleep(0.2)
        st = load(st["id"])
    if a.purge:
        if is_running(st["id"]):
            sys.exit(f"{st['id']} 还在跑，没停下来，所以没有删。过一会再试。")
        sha = purge(st)
        note(st, f"分支和文件夹已删除{f'（最后一次提交 {sha}）' if sha else ''}")
    st["live"] = False
    if heard(st):
        os.remove(say_path(st["id"]))
    note(st, f"取消：{a.reason or '未写原因'}", "已取消")
    print(f"{st['id']} 已取消。{'分支和 worktree 已删除。' if a.purge else '分支和 worktree 都保留。'}")
    return 0


def tick():
    n = 0
    for st in all_states():
        if st["status"] in RUNNING and not st.get("live") and not is_running(st["id"]) and time.time() - st["updated"] > 20:
            st["restarts"] = st.get("restarts", 0) + 1
            if st["restarts"] > 2:
                stuck(st, parse_card(card_path(st["id"])) or {"标题": st["title"]}, Stuck("流程中断了 3 次", "infra"))
                continue
            note(st, "上次意外中断，接着跑")
            launch(st["id"])
            n += 1
    return n


def age(ts):
    m = int((time.time() - ts) / 60)
    return f"{m}分" if m < 60 else f"{m // 60}小时" if m < 2880 else f"{m // 1440}天"


def board(show_all):
    rows = [s for s in all_states() if show_all or s["status"] not in CLOSED]
    if not rows:
        print("没有进行中的开发卡。")
        return 0
    order = ["卡住", "待批准", "待验收", "设计审查", "审查中", "开发中", "开卡中", "待做", "已合并", "已取消"]
    rows.sort(key=lambda s: (order.index(s["status"]), s["since"]))
    print("| 卡 | 标题 | 状态 | 多久 | 修复 | token | 说明 |\n|---|---|---|---|---|---|---|")
    for s in rows:
        tok = sum(u["in"] + u["cached"] for u in s.get("usage", []))
        say = {"卡住": s.get("reason", "").split("\n")[0][:60], "待批准": "等主人说“可以”", "待验收": f"等 {crew(s, '验收')['name']}",
               "设计审查": f"等 {crew(s, s.get('step') or '审外观')['name']}", "待做": f"等 {s['after']}" if s.get("after") else ""}.get(s["status"], s.get("model", ""))
        if s.get("live"):
            say = f"{crew(s, '写代码')['name']} 在聊天里当场改"
        dead = s["status"] in RUNNING and not s.get("live") and not is_running(s["id"])
        slow = s["status"] in ("设计审查", "待验收") and time.time() - s["since"] > 4 * 3600 or s.get("live") and time.time() - s["updated"] > 24 * 3600
        say = ("⚠ 已中断，运行 card tick " if dead else "⚠ 等太久 " if slow else "") + say
        print(f"| {s['id']} | {s['title'][:24]} | {s['status']} | {age(s['since'])} | {s['fixes']} | {tok // 1000}k | {say} |")
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if argv[0] == "_run":
        return _run(argv[1])
    ap = argparse.ArgumentParser(prog="card", allow_abbrev=False)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new")
    for f in ("project", "title", "files", "body-file"):
        p.add_argument(f"--{f}", required=True)
    for f in ("check", "final", "setup"):
        p.add_argument(f"--{f}", action="append", default=[], required=f == "check")
    p.add_argument("--level", default="低", choices=list(LEVELS))
    for f in ("need", "after", "base", "ui", "id"):
        p.add_argument(f"--{f}")
    p.add_argument("--start", action="store_true")
    p = sub.add_parser("ask"); p.add_argument("--project", required=True); p.add_argument("--body-file", required=True); p.add_argument("--base")
    p = sub.add_parser("live"); p.add_argument("--project", required=True); p.add_argument("--body-file", required=True); p.add_argument("--base"); p.add_argument("--here", action="store_true")
    p = sub.add_parser("fresh"); p.add_argument("--body-file", required=True)
    p = sub.add_parser("limits"); p.add_argument("--bot"); p.add_argument("--now"); p.add_argument("--chat", type=int); p.add_argument("--card", type=int); p.add_argument("--apply", action="store_true")
    p = sub.add_parser("done"); p.add_argument("id"); p.add_argument("--check", action="append", required=True)
    for f in ("note", "ok", "ui", "title"):
        p.add_argument(f"--{f}")
    p = sub.add_parser("say"); p.add_argument("id"); p.add_argument("text")
    for name in ("start", "show", "accept", "take"):
        sub.add_parser(name).add_argument("id")
    p = sub.add_parser("board"); p.add_argument("--all", action="store_true")
    p = sub.add_parser("retry"); p.add_argument("id"); p.add_argument("--note")
    p = sub.add_parser("design", aliases=["check"]); p.add_argument("id"); p.add_argument("verdict", choices=("pass", "fail")); p.add_argument("--note-file")
    p = sub.add_parser("merge"); p.add_argument("id"); p.add_argument("--ok", required=True)
    p = sub.add_parser("cancel"); p.add_argument("id"); p.add_argument("--reason"); p.add_argument("--purge", action="store_true")
    sub.add_parser("tick")
    sub.add_parser("compact")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "new":
            return cmd_new(a)
        if a.cmd == "ask":
            return cmd_ask(a)
        if a.cmd == "live":
            return cmd_live(a)
        if a.cmd == "fresh":
            return cmd_fresh(a)
        if a.cmd == "compact":
            return cmd_compact(sys.stdin.read(), os.path.dirname(os.getcwd()))
        if a.cmd == "limits":
            return cmd_limits(a)
        if a.cmd == "start":
            return start(a.id)
        if a.cmd == "board":
            return board(a.all)
        if a.cmd == "accept":
            return cmd_accept(a.id)
        if a.cmd == "tick":
            print(f"接着跑了 {tick()} 张中断的卡。")
            return 0
        guard = locked(f"op-{a.id}")  # 同一张卡的人工操作一次只做一个
        st = load(a.id) or sys.exit(f"没有登记过这张卡：{a.id}")
        if a.cmd == "show":
            print(json.dumps({k: v for k, v in st.items() if k not in ("history", "usage")}, ensure_ascii=False, indent=1))
            print("\n".join(" ".join(h) for h in st.get("history", [])[-25:]))
            return 0
        return {"done": cmd_done, "take": cmd_take, "say": cmd_say, "retry": cmd_retry, "design": cmd_design, "check": cmd_design, "merge": cmd_merge, "cancel": cmd_cancel}[a.cmd](st, a)
    except Stuck as e:
        sys.exit(str(e))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
