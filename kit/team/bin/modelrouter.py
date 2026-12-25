#!/usr/bin/env python3
"""modelrouter: pick the first non-exhausted model for a role and run the task there.

Usage:
  modelrouter status                         show pools and which are cooling down
  modelrouter pick <role|chain> [--level low|mid|high]   print the candidate that would be used
  modelrouter mark <pool> [--hours H] [--reason TEXT]   mark a pool exhausted
  modelrouter clear <pool>                   clear an exhausted mark
  modelrouter run <role> --spec FILE [--level low|mid|high] [--worktree SEL] [--name NAME] [--subject TEXT] [--out FILE] [--no-bot] [--chat new|home|ID]

A bot gets every task in a new chat (--chat new, the default), so one task never drags another's
context along; --chat home or --chat <id> (from `orca bot chats`) continues an existing chat.
For a bot, --worktree is written into the message, since a bot picks its own folder.

--level picks the chain "<chain>-<level>" when it exists (e.g. code-low, plan-high). Then the role's
own bot is tried first only when its model pool is the same as that chain's first choice. Without such
a chain, --level changes nothing: the bot still goes first.

A pool is skipped while it is marked exhausted, and also when Orca shows the account's real quota at
100%. The bot's pool follows the model it really uses in Orca, wherever the owner changed it.

A role with its own "backups" list in models.json (the owner sets it in the board panel) uses the
bot, then that list; its chain and --level are then ignored. Its "efforts" ({label: level}) says how
hard each of those stand-ins thinks; a label without one keeps the model's own default.

A development card made by `card new` runs in the project itself: sending one to 全栈哥 starts
`card start`, and sending one to 找茬姬 is refused, because the card flow already reviews it.

run order: the role's own Orca bot (if its pool is not exhausted, and --no-bot not given),
then the role's chain in models.json. An Orca bot or worker that reports a usage limit, or a
Hermes run whose provider error matches limitPatterns (or says the account is overdue), marks
that pool exhausted and moves on. A blocked or broken network (networkPatterns, e.g. Claude's
HTTP 403) rests the pool for half an hour and moves on too. An `opencode` candidate runs
`opencode run --standalone -m <model> <prompt>` (bin and data root defaulted in this file)
and only its error lines are checked for limit words.

exit codes: 0 done; 2 every candidate exhausted or failed (nothing left to try); 3 the run
stopped early -- Hermes used up its tool-call budget, or ended with an answer before its last
step. Nothing was marked and no other candidate was tried, so continue the same task instead
of switching models.
Config: ~/.orca/team/models.json   State: ~/.orca/team/state/exhausted.json
"""
import json, os, re, shutil, sqlite3, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

# ---------- Windows 和 Mac 的差别都收在这一段 ----------
WIN = os.name == "nt"
if WIN:
    import msvcrt
    os.environ["PYTHONUTF8"] = "1"  # Windows 默认不是 UTF-8，中文会乱码：自己和子进程都改成 UTF-8
    for s in (sys.stdin, sys.stdout, sys.stderr):
        if s:
            s.reconfigure(encoding="utf-8")

    class _Popen(subprocess.Popen):
        """不弹黑窗口；命令按 PATH 找，.exe 和 .cmd 都认。"""
        def __init__(self, args, *a, **k):
            k["creationflags"] = k.get("creationflags", 0) | 0x08000000  # CREATE_NO_WINDOW
            if k.get("text"):
                k.setdefault("encoding", "utf-8")
            if isinstance(args, (list, tuple)):
                args = [shutil.which(args[0], path=(k.get("env") or os.environ).get("PATH")) or args[0], *args[1:]]
            super().__init__(args, *a, **k)
    subprocess.Popen = _Popen
    ORCA_DATA = os.environ.get("ORCA_USER_DATA_PATH") or os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~/AppData/Roaming"), "orca")
    BIN_DIRS = [os.path.expanduser("~/.local/bin"), os.path.join(os.environ.get("APPDATA", ""), "npm"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Orca", "resources", "bin")]
else:
    import fcntl
    ORCA_DATA = os.path.expanduser("~/Library/Application Support/orca")
    BIN_DIRS = [os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin"]
# 提示词走标准输入：Windows 的命令行最长 3.2 万字，审查的改动经常超过。
PIPED = WIN or bool(os.environ.get("CARD_STDIN"))


def lock(f, blocking=True):
    """锁住整个文件，拿不到返回 False。进程退出或关掉文件，锁自动放开。"""
    while True:
        try:
            if WIN:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            return True
        except OSError:
            if not blocking:
                return False
            time.sleep(0.1)


def steady(fn, *a):
    """Windows 上别的程序正好在读这个文件时会被拒绝，等一下再来。"""
    for i in range(60 if WIN else 1):
        try:
            return fn(*a)
        except PermissionError:
            if i == (59 if WIN else 0):
                raise
            time.sleep(0.05)


def kill_tree(pid):
    """Windows：停掉这个进程和它开的所有进程。"""
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=30)


def bash():
    """验收命令按 bash 写。Windows 用 Git 自带的；System32 里那个 bash 是 WSL，看不到这边的工具，不能用。"""
    if not WIN:
        return "bash"
    up = os.path.abspath(shutil.which("git") or "")
    for _ in range(4):
        up = os.path.dirname(up)
        if os.path.exists(os.path.join(up, "bin", "bash.exe")):
            return os.path.join(up, "bin", "bash.exe")
    return None


def cmds(text):
    """给 bot 看的命令。Windows 没有 card 这个快捷方式，换成在 Git Bash 和 PowerShell 里都能跑的写法。"""
    if not WIN:
        return text
    py = "py" if shutil.which("py") else "python"
    return re.sub(r"~/\.orca/team/bin/(card|modelrouter)(?![\w.-])", lambda m: f'{py} "$HOME/.orca/team/bin/{m[1]}.py"', text)


TEAM = os.path.expanduser("~/.orca/team")
CFG = os.path.join(TEAM, "models.json")
STATE = os.path.join(TEAM, "state", "exhausted.json")
LOG = os.path.join(TEAM, "state", "router.log")


def load_cfg():
    with open(CFG, encoding="utf-8") as f:
        return json.load(f)


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            s = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        s = {}
    now = time.time()
    return {k: v for k, v in s.items() if v.get("until", 0) > now}


def save_state(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8", newline="\n") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)


def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8", newline="\n") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def mark(pool, hours=None, reason=""):
    cfg = load_cfg()
    h = hours if hours is not None else cfg["cooldownHours"].get(pool, 5)
    s = load_state()
    s[pool] = {"until": time.time() + h * 3600, "reason": reason,
               "since": time.strftime("%Y-%m-%d %H:%M")}
    save_state(s)
    log(f"mark {pool} {h}h {reason}")


HIT_LIMIT = re.compile(r"hit your [\w -]{1,30}limit")  # Claude: You've hit your weekly limit · resets …


def is_limit(text, cfg):
    t = (text or "").lower()
    return bool(HIT_LIMIT.search(t)) or any(p.lower() in t for p in cfg["limitPatterns"])


def is_network(text, cfg):
    t = (text or "").lower()
    return any(p.lower() in t for p in cfg.get("networkPatterns", []))


# What `hermes chat -Q` prints on its own (v0.23.6, checked 2026-12-14 against a local mock
# provider -- see tasks/D-20261214-04-额度误判-dev.md):
#   stdout = the final answer, or the model's summary when the tool-call budget ran out (exit 1,
#            no other marker), or Hermes' failure copy ending in "Provider said: <provider error>";
#   stderr = only the "Session:" / "session_id:" trailer.
# So a limit word inside the model's own text or code never reaches the checks below.
STEP_MARKERS = (
    "ran out of steps for this turn",          # budget spent, and the summary request came back empty
    "reached maximum iterations",              # same cap, other wording
    "iteration budget exhausted",
    "max_iterations_reached",
    "maximum tool-iteration limit was reached",  # explainer, English
    "已达到工具迭代次数上限",                      # explainer, 中文
)
OVERDUE_MARKERS = ("overdue balance", "accountoverdueerror", "overdue", "欠费")
PROVIDER_ERROR_MARK = "provider said:"

# opencode candidates carry only a model, so the CLI and its data root are defaults here.
# Without XDG_DATA_HOME the CLI cannot see the OpenCode Go models.
OPENCODE_BIN = os.environ.get("CARD_OPENCODE") or "{{OPENCODE_BIN}}"
OPENCODE_ENV = {
    "XDG_DATA_HOME": "{{OPENCODE_DATA}}",
    # 一次性会话不要插件的查记忆提示：开发卡已自带记忆
    "OBSIDIAN_MEMORY_HINTS": "off",
}


def provider_error_text(text):
    """The provider's own words from Hermes' failure copy, or "" for a reply/step-cap summary."""
    low = (text or "").lower()
    i = low.rfind(PROVIDER_ERROR_MARK)
    return (text or "")[i + len(PROVIDER_ERROR_MARK):] if i >= 0 else ""


def hermes_verdict(rc, out, err, cfg):
    """ok | steps | stopped | overdue | limit | fail for one `hermes chat -Q` run."""
    if rc == 0:
        return "ok"
    text = f"{out}\n{err}"
    low = text.lower()
    if any(m in low for m in STEP_MARKERS):
        return "steps"
    provider = provider_error_text(text).lower()
    if any(m in provider for m in OVERDUE_MARKERS):
        return "overdue"
    if provider and is_limit(provider, cfg):
        return "limit"
    # No failure copy from Hermes and the model still printed an answer: the turn stopped
    # before its last step (the tool-call cap with a summary), not a quota wall.
    if (out or "").strip() and not provider:
        return "stopped"
    return "fail"


def reachable(url):
    try:
        urllib.request.urlopen(url, timeout=2)
        return True
    except Exception as e:  # HTTP errors still mean the host answered
        return hasattr(e, "code")


def tuned(spec, effort):
    """这个备用模型按主人在面板里选的思考强度跑。Antigravity 的型号名自带强度（-medium），另外指定时要去掉。"""
    if not effort:
        return spec
    model = re.sub(r"-(low|medium|high)$", "", spec["model"]) if spec.get("agent") == "antigravity" else spec["model"]
    return {**spec, "model": model, "effort": effort}


def read_db(file, query, *args):
    """只读查一次。读不到就抛 sqlite3.Error。"""
    for flag in ("mode=ro", "mode=ro&immutable=1"):  # 别的程序收起 -wal 后 ro 打不开，这时主文件就是全的
        con = None
        try:
            con = sqlite3.connect(f"{Path(file).as_uri()}?{flag}", uri=True, timeout=2)
            return con.execute(query, args).fetchall()
        except sqlite3.Error:
            if "immutable" in flag:
                raise
        finally:
            if con:
                con.close()


def saved_bots():
    """Orca 里每个 bot 的正式设置（工具、型号、思考强度）。只读；读不到返回空的。"""
    try:
        rows = read_db(os.path.join(ORCA_DATA, "profiles/local-default/profile-state.db"), "select payload from profile_state_documents where domain in ('bots','botsNewerAgents')")
        return [b for (p,) in rows for b in json.loads(p) if isinstance(b, dict)]
    except (sqlite3.Error, ValueError, TypeError):
        return []


def bot_pool(r):
    """这个 bot 现在用的是哪个账号的额度，按 Orca 里的正式设置算；读不到才用 models.json 里记的。"""
    b = next((b for b in saved_bots() if b.get("id") == r.get("bot")), {})
    agent, model = b.get("agent") or "", str((b.get("launch") or {}).get("model") or "")
    if agent == "antigravity":
        return "antigravity-claude" if "claude" in model else "gemini-helium"
    return {"claude": "claude-sonnet", "codex": "codex", "opencode": "opencode", "opencode2": "opencode"}.get(agent, r["pool"])


_spent = (0, set())


def spent():
    """真实额度已经到 100% 的额度池，问 Orca，一分钟内不重复问。问不到就当都没用完，照旧靠报错来换。"""
    global _spent
    if time.time() - _spent[0] < 60:
        return _spent[1]
    out = set()
    try:
        limits = json.loads(sh(["orca", "account", "list", "--json"], timeout=15)[1])["result"]["rateLimits"]
        def full(*windows, old=False):
            now = time.time() * 1000
            return any(w and (w.get("usedPercent") or 0) >= 100 and (w["resetsAt"] > now if w.get("resetsAt") else not old) for w in windows)
        for name, pools in (("claude", ("claude-sonnet", "claude-opus")), ("opencodeGo", ("opencode",)), ("codex", ("codex",)), ("antigravity", ("gemini-helium", "gemini-neon", "gemini-hydrogen"))):
            a = limits.get(name) or {}
            if a.get("status") not in ("ok", "error"):
                continue
            old, buckets = a["status"] == "error", a.get("buckets") if name == "antigravity" else None
            windows = [b for b in buckets if str(b.get("id")).startswith("gemini-")] if buckets else [a.get(k) for k in ("session", "weekly", "monthly")]
            if full(*windows, old=old):
                out.update(pools)
            if full(*[b for b in buckets or [] if str(b.get("id")).startswith("3p-")], old=old):
                out.add("antigravity-claude")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        out = set()
    _spent = (time.time(), out)
    return out


def candidates(cfg, role_or_chain, use_bot=True, level=None):
    """Yield (label, spec) in order."""
    roles, chains, cands = cfg["roles"], cfg["chains"], cfg["candidates"]
    def leveled(name):
        return f"{name}-{level}" if level and f"{name}-{level}" in chains else name
    if role_or_chain in roles:
        r = roles[role_or_chain]
        if "backups" in r:  # set by the owner in the board panel: the bot, then exactly these
            if use_bot and r.get("bot"):
                yield (f"bot:{r['bot']}", {"kind": "bot", "bot": r["bot"], "pool": bot_pool(r)})
            for name in r["backups"]:
                if name in cands:
                    yield (name, tuned(cands[name], (r.get("efforts") or {}).get(name)))
            return
        chain = chains[leveled(r["chain"])]
        first_pool = cands[chain[0]]["pool"] if chain else None
        if use_bot and r.get("bot") and (leveled(r["chain"]) == r["chain"] or bot_pool(r) == first_pool):
            yield (f"bot:{r['bot']}", {"kind": "bot", "bot": r["bot"], "pool": bot_pool(r)})
    elif role_or_chain in chains:
        chain = chains[leveled(role_or_chain)]
    else:
        sys.exit(f"unknown role or chain: {role_or_chain}")
    for name in chain:
        yield (name, cands[name])


def available(spec, state):
    if spec["pool"] in state or spec["pool"] in spent():
        return False
    if spec.get("probe") and not reachable(spec["probe"]):
        return False
    return True


def role_spec_file(role, spec_path):
    """Prepend the role's SOUL draft so a stand-in keeps the same job description."""
    soul = None
    for f in os.listdir(os.path.join(TEAM, "souls")):
        if f.endswith(f"-{role}.md"):
            soul = os.path.join(TEAM, "souls", f)
    body = open(spec_path, encoding="utf-8").read()
    if not soul:
        return spec_path
    head = open(soul, encoding="utf-8").read()
    fd, path = tempfile.mkstemp(prefix=f"role-{role}-", suffix=".md")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        cfg_roles = load_cfg()["roles"]
        intro = (f"你现在代班岗位「{role}」（原岗位的模型额度暂时用尽）。岗位说明：" if cfg_roles.get(role, {}).get("bot")
                 else f"你现在担任「{role}」，只处理下面这一个任务。岗位说明：")
        f.write(f"{intro}\n\n{head}\n\n---\n\n任务：\n\n{body}")
    return path


def in_orca_session(env=None):
    return any((os.environ if env is None else env).get(k) for k in ("ORCA_AGENT_SESSION_ID", "ORCA_TERMINAL_HANDLE", "ORCA_PANE_KEY", "ORCA_AGENT_LAUNCH_TOKEN"))


def sh(args, timeout=900, cwd=None, env=None, feed=None):
    """Run one candidate; stdout and stderr stay apart so Hermes' own error copy can be told
    from the text the model wrote."""
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env, input=feed)
    return p.returncode, p.stdout or "", p.stderr or ""


def send_bot(bot, subject, body_file, chat="new", env=None):
    """Hand a message to a bot. Returns (ok, output)."""
    send = ["orca", "orchestration", "send", "--environment", "local", "--to", f"bot:{bot}",
            "--type", "handoff", "--subject", subject, "--body-file", body_file, "--json"]
    if chat != "home":
        send += ["--chat", chat]
    # Called from a bot or agent session: let Orca sign it as that session, so the
    # recipient's reply/question reaches the real sender. Only a plain shell or a
    # scheduled job (no Orca session) signs as team-automation.
    if in_orca_session(env):
        rc, out, err = sh(send, env=env)
        if rc == 0 or is_limit((out + err).replace(subject, ""), load_cfg()):
            return rc == 0, out + err
        log(f"send as session failed, retry as team-automation: {(out + err).strip()[:200]}")
    rc, out, err = sh(send + ["--from", "team-automation"], env=env)
    return rc == 0, out + err


BOT_ERROR = re.compile(r"\s*(API Error|Failed to authenticate|You['’]ve hit your [\w -]{1,30}limit)")


def bot_early_error(bot, subject, since, wait=None):
    """The send succeeds even when the bot's model cannot be reached; the error only shows up in
    its new chat a moment later. Watch that chat briefly and return its error text, or ""."""
    wait = float(os.environ.get("ROUTER_BOT_WAIT", 20)) if wait is None else wait
    end = time.time() + wait
    while time.time() < end:
        time.sleep(min(4, wait))
        try:
            rc, out, _ = sh(["orca", "bot", "chats", "--bot", bot, "--json"], timeout=30)
            chats = json.loads(out)["result"]["chats"] if rc == 0 else []
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            return ""
        for c in chats:
            if subject in (c.get("title") or "") and (c.get("lastActivityAt") or 0) / 1000 >= since - 5:
                said = c.get("lastSaid") or ""
                if said:
                    return said if BOT_ERROR.match(said) else ""
    return ""


def flow_card(path):
    """The card id when this file is a `card` flow card, else None."""
    try:
        with open(path, encoding="utf-8") as f:
            m = re.match(r"---\n任务ID[:：]\s*(\S+)", f.read(200))
    except OSError:
        return None
    return m.group(1) if m else None


def try_one(label, spec, role, a, cfg):
    """Try one candidate. Returns (verdict, output, note).

    verdict: ok | steps | stopped | limit | overdue | fail (see hermes_verdict)."""
    kind = spec["kind"]
    if kind == "bot":
        fd, body = tempfile.mkstemp(prefix="handoff-", suffix=".md")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("（如果你是在额度恢复后才看到这条：先查 worklog 和任务卡状态，已由代班完成就只确认、不重做。）\n\n")
            if a.get("worktree"):
                f.write(f"指定工作区（worktree）：{a['worktree']}。只在这里干活，不要在项目主目录里改。"
                        "开工前先读这个 worktree 根目录的 CLAUDE.md 和 AGENTS.md（有哪个读哪个），按专案规则做。\n\n")
            f.write(open(a["spec"], encoding="utf-8").read())
        stem = os.path.splitext(os.path.basename(a["spec"]))[0]
        subject = a.get("subject") or f"[{a.get('name') or role}] {stem}"
        chat = a.get("chat") or "new"
        sent = time.time()
        ok, out = send_bot(spec["bot"], subject, body, chat)
        rc, err = (0 if ok else 1), ""
        if ok and chat == "new":
            # Only a new chat: an old one may still show an earlier error.
            err = bot_early_error(spec["bot"], subject, sent)
            rc = 1 if err else 0
    elif kind == "orca":
        if not in_orca_session():
            # worker-start is refused with consumer_fenced unless the caller is a Run
            # coordinator or an active Dispatch worker; a plain shell is neither.
            log(f"skip {label} (no Orca session)")
            return "fail", "skip: no Orca session (worker-start needs a coordinator)", ""
        spec_file = role_spec_file(role, a["spec"]) if role else a["spec"]
        model, effort = spec["model"], spec.get("effort")
        if spec["agent"] == "antigravity" and (m := re.match(r"(.+)-(low|medium|high)$", model)):
            model, effort = m[1], effort or m[2]  # Orca 的型号名不带强度，要分开给
        cmd = ["orca", "orchestration", "worker-start", "--environment", "local",
               "--spec-file", spec_file, "--agent", spec["agent"], "--model", model, *(["--effort", effort] if effort else []), "--json"]
        wt = a.get("worktree") or "current"
        cmd += ["--worktree", wt]
        if wt.startswith("new-") and a.get("name"):
            cmd += ["--name", a["name"]]
        rc, out, err = sh(cmd)
    elif kind == "hermes":
        spec_file = role_spec_file(role, a["spec"]) if role else a["spec"]
        rc, out, err = sh(["hermes", "chat", "-Q", "--query-file", spec_file,
                           "-m", spec["model"], "--provider", spec["provider"]], timeout=1800,
                          cwd=os.path.join(TEAM, "state"))  # neutral folder: never pick up a bot's AGENTS.md
    elif kind == "opencode":
        # `opencode run --standalone -m <model> <任务内容>`: the candidate's env (defaults below)
        # is layered over ours, the role's soul is folded into the prompt, and no --auto is
        # passed (the owner's rule: never widen permissions on our own).
        spec_file = role_spec_file(role, a["spec"]) if role else a["spec"]
        with open(spec_file, encoding="utf-8") as f:
            body = f.read()
        env = {**os.environ, **OPENCODE_ENV, **(spec.get("env") or {})}
        wt = a.get("worktree")
        cwd = wt if wt and os.path.isabs(wt) else TEAM
        rc, out, err = sh([spec.get("bin") or OPENCODE_BIN, "run", "--standalone",
                           "-m", spec["model"] + (f"#{spec['effort']}" if spec.get("effort") else ""), *([] if PIPED else [body])], timeout=1800, cwd=cwd, env=env, feed=body if PIPED else None)
    else:
        return "fail", f"unknown kind {kind}", ""
    text = out + err
    if kind == "bot":
        # The receipt can echo our own subject (a card name like "额度误判"): not a quota wall.
        for echoed in (subject, json.dumps(subject)[1:-1]):
            text = text.replace(echoed, "")
    if rc != 0 and is_network(err or out, cfg):
        verdict = "network"
    elif kind == "hermes":
        verdict = hermes_verdict(rc, out, err, cfg)
    elif kind == "opencode":
        # opencode prints the answer on stdout and errors on stderr, so a limit word inside the
        # answer cannot mark the pool: only the error lines are checked.
        verdict = "ok" if rc == 0 else ("limit" if is_limit(err, cfg) else "fail")
    elif is_limit(text, cfg):
        # bot/orca candidates keep exactly the old rule: any limit word in their output marks
        # the pool, because they give no separate error stream to read.
        verdict = "limit"
    else:
        verdict = "ok" if rc == 0 else "fail"
    if verdict == "ok":
        log(f"ok {label} role={role}")
        if kind in ("hermes", "opencode") and a.get("out"):
            with open(a["out"], "w", encoding="utf-8", newline="\n") as f:
                f.write(out)  # the answer only: stderr carries the banner / Session trailer
        return "ok", text, ""
    if verdict == "steps":
        # A spent tool-call budget is not a quota wall and no other model would do better.
        log(f"steps {label} role={role}")
        return "steps", text, ""
    if verdict == "stopped":
        # Ended with an answer but without completing: same handling, Hermes just didn't say why.
        log(f"stopped {label} role={role}")
        return "stopped", text, ""
    if verdict == "limit":
        mark(spec["pool"], reason=f"{label}: limit")
        log(f"fail {label} (limit)")
        return "limit", text, f"额度用尽/限流，已标记 {spec['pool']} 池，换下一个候选"
    if verdict == "network":
        mark(spec["pool"], 0.5, f"{label}: network")
        log(f"fail {label} (network)")
        return "network", text, f"网络被拦或连不上，{spec['pool']} 池先停用半小时，换下一个候选"
    if verdict == "overdue":
        mark(spec["pool"], reason=f"{label}: 账号欠费")
        log(f"fail {label} (overdue)")
        return "overdue", text, f"账号欠费，已标记 {spec['pool']} 池，换下一个候选"
    log(f"fail {label} (exit {rc})")
    return "fail", text, f"失败（exit {rc}）"


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__); return 0
    cmd, rest = argv[0], argv[1:]
    cfg = load_cfg()
    if cmd == "status":
        st = load_state()
        for pool in cfg["cooldownHours"]:
            if pool in st:
                left = (st[pool]["until"] - time.time()) / 3600
                print(f"{pool:20s} 用尽，约 {left:.1f}h 后恢复（{st[pool].get('reason','')}）")
            else:
                print(f"{pool:20s} " + ("账号额度用完" if pool in spent() else "可用"))
        return 0
    if cmd == "mark":
        hours = float(rest[rest.index("--hours") + 1]) if "--hours" in rest else None
        reason = rest[rest.index("--reason") + 1] if "--reason" in rest else "manual"
        mark(rest[0], hours, reason); print(f"marked {rest[0]}"); return 0
    if cmd == "clear":
        s = load_state(); s.pop(rest[0], None); save_state(s); log(f"clear {rest[0]}")
        print(f"cleared {rest[0]}"); return 0
    if cmd == "pick":
        st = load_state()
        level = rest[rest.index("--level") + 1] if "--level" in rest else None
        for label, spec in candidates(cfg, rest[0], level=level):
            if available(spec, st):
                print(json.dumps({"use": label, **spec}, ensure_ascii=False)); return 0
        print("no candidate available"); return 2
    if cmd == "run":
        role = rest[0]
        a = {}
        i = 1
        while i < len(rest):
            if rest[i] == "--no-bot":
                a["no_bot"] = True; i += 1
            else:
                a[rest[i].lstrip("-").replace("-", "_")] = rest[i + 1]; i += 2
        if "spec" not in a:
            sys.exit("run needs --spec FILE")
        role_name = role if role in cfg["roles"] else None
        card = flow_card(a["spec"])
        if card and role == "全栈哥":
            card_py = os.path.join(os.path.dirname(os.path.realpath(__file__)), "card.py")
            return subprocess.call([sys.executable, card_py, "start", card])
        if card and role == "找茬姬":
            print(f"{card} 由 card 流程自动审查，不用另派。进度：" + cmds(f"~/.orca/team/bin/card show {card}"))
            return 0
        st = load_state()
        for label, spec in candidates(cfg, role, use_bot=not a.get("no_bot"), level=a.get("level")):
            if not available(spec, st):
                continue
            verdict, out, note = try_one(label, spec, role_name, a, cfg)
            print(f"== {label}: {'OK' if verdict == 'ok' else 'FAILED'}")
            print(out[-4000:])
            if verdict == "ok":
                return 0
            if note:
                print(f"-- {note}")
            if verdict == "steps":
                print("步数用完，请续做")
                return 3
            if verdict == "stopped":
                print("本次没跑完（有输出，未标记额度池），请续做")
                return 3
            st = load_state()
        print("all candidates exhausted or failed; ask the owner"); return 2
    print(__doc__); return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
