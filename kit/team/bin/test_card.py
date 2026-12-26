#!/usr/bin/env python3
"""card / modelrouter 的自动测试：假模型、假 orca、临时 HOME，不碰真实团队数据，不花额度。
运行：python3 ~/.orca/team/bin/test_card.py [名字的一部分 | 1/3]
在 Mac 上模拟 Windows 再跑一遍：前面加 TEST_OS=win。它走 Windows 那条路，但文件系统和命令是假的，不能代替在真 Windows 上试。"""
import concurrent.futures as cf, json, os, shutil, subprocess, sys, tempfile, time

BIN = os.path.dirname(os.path.realpath(__file__))
BOXES = []
WIN = os.environ.get("TEST_OS") == "win"
if os.name == "nt": sys.exit("这套测试只能在 Mac 上跑。Windows 上请运行面板里 setup/doctor.py。")
# 让脚本以为自己在 Windows 上：系统名、文件锁、进程标志都换成 Windows 的样子
SIM = r'''import fcntl, os, pathlib, shutil, subprocess, sys, tempfile, types
if os.path.basename(sys.argv[0] if getattr(sys, "argv", None) else "") not in ("opencode", "agy", "claude", "orca", "taskkill"):
    m = types.ModuleType("msvcrt"); m.LK_NBLCK = 2
    def locking(fd, mode, n): fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    m.locking = locking; sys.modules["msvcrt"] = m
    class Popen(subprocess.Popen):
        def __init__(self, args, *a, **k):
            assert k.pop("creationflags", 0) & 0x08000000, "会弹黑窗口"
            assert args[0] not in ("bash", "osascript"), args
            super().__init__(args, *a, **k)
    subprocess.Popen = Popen; pathlib.WindowsPath = pathlib.PosixPath; os.name = "nt"
    def no(*a): raise AssertionError("Windows 没有这个")
    os.killpg = no
'''
TASKKILL = '''#!/usr/bin/env python3
import os, subprocess, sys
def kill(p):
    kids = subprocess.run(["pgrep", "-P", str(p)], capture_output=True, text=True).stdout.split()
    try: os.kill(int(p), 9)
    except ProcessLookupError: pass
    for k in kids: kill(k)
kill(sys.argv[sys.argv.index("/PID") + 1])
'''
FAKE = r'''#!/usr/bin/env python3
import json, os, sys, time, subprocess, fcntl
d = os.environ["FAKE_DIR"]; name = os.path.basename(sys.argv[0]); args = sys.argv[1:]
lock = open(d + "/lock", "w"); fcntl.flock(lock, fcntl.LOCK_EX)
if os.environ.get("CARD_STDIN") and name in ("opencode", "agy", "claude"):  # 提示词从标准输入来，整理成和命令行一样
    feed = sys.stdin.read()
    args = ["-p", json.loads(feed)["message"]["content"], *args] if name == "agy" else ["-p", feed, *args[1:]] if name == "claude" else [*args, feed]
leak = [k for k in os.environ if k.startswith("ORCA_")]
open(d + "/calls", "a").write(json.dumps({"tool": name, "args": args, "cwd": os.getcwd(), "cfg": os.environ.get("OPENCODE_CONFIG_CONTENT"), "cap": os.environ.get("AGY_CLI_AUTO_COMPACT_OVERRIDE") or os.environ.get("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"), "leak": leak, "t": time.time()}) + "\n")
if name == "orca":
    if args[:2] == ["agent", "send"]: open(d + "/sent", "w").write(" ".join(args))
    elif args[:2] == ["account", "list"]:
        try: print(open(d + "/limits").read())
        except FileNotFoundError: print("{}")
    elif "chats" in args:
        try: print(open(d + "/chats").read())
        except FileNotFoundError: print('{"result":{"chats":[]}}')
    else:
        if "--chat" in args and args[args.index("--chat") + 1] == "chat-shut": print("this chat takes no mail", file=sys.stderr); sys.exit(1)
        b = args[args.index("--body-file") + 1]
        open(d + "/mail", "a").write(json.dumps({"to": args[args.index("--to") + 1], "chat": args[args.index("--chat") + 1] if "--chat" in args else "home", "subject": args[args.index("--subject") + 1], "body": open(b).read()}) + "\n")
        print('{"ok":true}')
    sys.exit(0)
plan = json.load(open(d + "/plan")); q = plan.get(name) or []
act = q.pop(0) if q else plan.get(name + "*", "fail-tool")
json.dump(plan, open(d + "/plan", "w")); lock.close()
sid = next((args[args.index(f) + 1] for f in ("-s", "--conversation", "--resume") if f in args), f"ses-{name}-{time.time()}")
if name == "agy":  # 真的 Antigravity 报的是整个会话的累计
    open(d + "/agy-" + sid, "a").write("x"); seen = 5 * os.path.getsize(d + "/agy-" + sid)
def out(text, err=None):
    if name == "opencode":
        if err: print(json.dumps({"type": "error", "sessionID": sid, "error": {"message": err}})); sys.exit(1)
        print(json.dumps({"type": "text", "sessionID": sid, "part": {"text": text}}))
        print(json.dumps({"type": "step_finish", "sessionID": sid, "part": {"tokens": {"input": 100, "output": 10, "reasoning": 0, "cache": {"read": 1000}}}}))
    elif name == "claude":
        print(json.dumps({"result": err or text, "is_error": bool(err), "session_id": sid, "usage": {"input_tokens": 5}})); sys.exit(1 if err else 0)
    else:
        r = {"response": err or text, "status": "ERROR" if err else "SUCCESS", "conversation_id": sid, "usage": {"input_tokens": seen}}
        print(json.dumps({"event": "result", "result": r} if "stream-json" in args else r)); sys.exit(1 if err else 0)
for a in act.split("+"):
    if a == "good": open("a.txt", "w").write("good\n")
    elif a == "ui":
        open("a.txt", "w").write("good\n"); open("web/a.vue", "a").write('<i class="old today" />\n'); open("web/e2e/a.spec.ts", "a").write("test('新的', async () => {\n  go()\n})\n")
    elif a == "grow": open("web/a.vue", "a").write("".join(f"<p>{i}</p>\n" for i in range(90)))
    elif a == "js": open("src/x.js", "a").write("2\n")
    elif a == "back2": open("b.txt", "w").write("base\n")
    elif a == "good2": open("b.txt", "w").write("good\n")
    elif a == "bad": open("a.txt", "a").write("bad\n")
    elif a == "extra": open("other.txt", "w").write("x\n")
    elif a == "unextra": os.remove("other.txt")
    elif a == "sleep": time.sleep(60)
    elif a == "slow": time.sleep(3)
    elif a == "denied":  # 后台没人点允许：整轮停下，什么都不交
        r = {"response": "", "status": "SUCCESS", "conversation_id": sid, "usage": {"input_tokens": seen}, "denied_actions": [{"action": "command"}]}
        print(json.dumps({"event": "result", "result": r} if "stream-json" in args else r)); sys.exit()
    elif a == "pass": out("额度字样不该误标\nVERDICT: PASS"); sys.exit()
    elif a == "tips": out("没有必须修的问题\n小建议：\n- a.txt:1 提示不准\nVERDICT: PASS"); sys.exit()
    elif a == "reject": out("a.txt:1 有 bug\nVERDICT: FAIL"); sys.exit()
    elif a == "rejectother": out("a.txt:1 有 bug，要连" + os.getcwd() + "/other.txt:1 一起改\nVERDICT: FAIL"); sys.exit()
    elif a == "rejectlist": out("1. other.txt:1 用到它，没问题\n\n**必须修：**\n- a.txt:1 有 bug\n\nVERDICT: FAIL"); sys.exit()
    elif a.startswith("scope"):
        out("好的\n" + json.dumps({"title": "改 a", "files": ["a.txt"], "check": [] if a == "scopebad" else ["grep -q good a.txt"], "level": "低", "ui": "", "big": a == "scopebig", "why": "简单"}, ensure_ascii=False)); sys.exit()
    elif a == "mute": out("我觉得还行"); sys.exit()
    elif a == "limit": out("", "usage limit reached")
    elif a == "network": out("", "API Error: Request blocked before it reached Anthropic's API (HTTP 403)")
    elif a == "fail-tool": out("", "boom")
out("done")
'''


class Box:
    def __init__(self, plan, **env):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="cardtest-"))
        BOXES.append(self.d)
        self.home, self.repo, self.team = self.d + "/home", self.d + "/proj", self.d + "/home/.orca/team"
        os.makedirs(self.team + "/bin"); os.makedirs(self.team + "/tasks"); os.makedirs(self.team + "/souls"); os.makedirs(self.d + "/bin")
        for f in ("card.py", "modelrouter.py"):
            shutil.copy(os.path.join(BIN, f), self.team + "/bin/" + f)
        cfg = json.load(open(os.path.join(BIN, "..", "models.json"), encoding="utf-8"))
        for r in cfg["roles"].values(): r.pop("efforts", None)  # 主人在面板里选的强度不影响测试
        json.dump(cfg, open(self.team + "/models.json", "w"))
        for n in ("opencode", "agy", "claude", "orca"):
            open(f"{self.d}/bin/{n}", "w").write(FAKE); os.chmod(f"{self.d}/bin/{n}", 0o755)
        # 假的搜索：测试绝不读真的知识库
        open(f"{self.d}/bin/omem", "w").write('#!/bin/sh\necho "$PWD|$*" >> "$FAKE_DIR/omem.calls"\ncat "$FAKE_DIR/omem.json" 2>/dev/null || echo "{}"\n'); os.chmod(f"{self.d}/bin/omem", 0o755)
        open(f"{self.d}/bin/osascript", "w").write('#!/bin/sh\nfor x; do :; done\necho "$x" >> "$FAKE_DIR/popups"\n'); os.chmod(f"{self.d}/bin/osascript", 0o755)
        json.dump(plan, open(self.d + "/plan", "w"))
        if WIN:
            os.makedirs(self.d + "/sim"); os.makedirs(self.d + "/Git/cmd"); os.makedirs(self.d + "/Git/bin")
            open(self.d + "/sim/sitecustomize.py", "w").write(SIM); os.symlink("/bin/bash", self.d + "/Git/bin/bash.exe"); os.symlink(shutil.which("git"), self.d + "/Git/cmd/git")
            for n, t in (("taskkill", TASKKILL), ("powershell", '#!/bin/sh\necho "$CARD_TEXT" >> "$FAKE_DIR/popups"\n')):
                open(f"{self.d}/bin/{n}", "w").write(t); os.chmod(f"{self.d}/bin/{n}", 0o755)
            os.remove(self.d + "/bin/osascript")
            env = {"PYTHONPATH": self.d + "/sim", "APPDATA": self.home + "/AppData/Roaming", "LOCALAPPDATA": self.home + "/AppData/Local", "CARD_STDIN": "1", **env}
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("ORCA_")}, "HOME": self.home, "FAKE_DIR": self.d,
                    "PATH": self.d + "/bin:" + (self.d + "/Git/cmd:" if WIN else "") + os.environ["PATH"], "CARD_OPENCODE": self.d + "/bin/opencode", "ROUTER_BOT_WAIT": "1",
                    "GIT_CONFIG_GLOBAL": self.d + "/gitconfig", **env}
        open(self.d + "/gitconfig", "w").write("[user]\nname=t\nemail=t@t\n")
        self.sh("git init -q -b main . && echo base > a.txt && echo base > b.txt && git add . && git commit -qm base && git branch develop", mk=self.repo)
        open(self.d + "/body", "w").write("把 a.txt 写成 good")

    def sh(self, cmd, mk=None):
        if mk: os.makedirs(mk)
        p = subprocess.run(["bash", "-c", cmd], cwd=self.repo, env=self.env, capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        return p.stdout.strip()

    def card(self, *a, ok=True, **env):
        p = subprocess.run([sys.executable, self.team + "/bin/card.py", *a], env={**self.env, **env}, capture_output=True, text=True)
        assert (p.returncode == 0) == ok, (a, p.returncode, p.stdout, p.stderr)
        return p.stdout + p.stderr

    def new(self, *extra, cid="D-20260101-01", ok=True, check="grep -q good a.txt", files="a.txt", start=True, **env):
        return self.card("new", "--id", cid, "--project", self.repo, "--title", "改 a", "--files", files, "--check", check,
                         "--body-file", self.d + "/body", *(["--start"] if start else []), *extra, ok=ok, **env)

    def st(self, cid="D-20260101-01"):
        return json.load(open(f"{self.team}/state/cards/{cid}.json"))

    def wait(self, *status, cid="D-20260101-01", t=45):
        end = time.time() + t
        while time.time() < end:
            try:
                s = self.st(cid)
                if s["status"] in status and (s["status"] in ("开发中", "审查中", "待做") or self.idle(cid)):
                    return s
            except FileNotFoundError:
                pass
            time.sleep(0.1)
        raise AssertionError(f"等不到 {status}：{json.dumps(self.st(cid), ensure_ascii=False)[-1500:]}")

    def idle(self, cid):
        import fcntl
        with open(f"{self.team}/state/cards/.run-{cid}.lock", "w") as f:
            try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB); return True
            except BlockingIOError: return False

    def lines(self, name):
        try: return [json.loads(x) for x in open(f"{self.d}/{name}")]
        except FileNotFoundError: return []

    def judge(self, verdict, text="结论：通过，看到了", cmd="design", cid="D-20260101-01", ok=True, turn=None):
        """像 bot 那样：先写结论文件，再原样运行消息里的命令。"""
        s = self.st(cid); f = s["chat_note"]; open(f, "w", encoding="utf-8").write(text)
        return self.card(cmd, cid, verdict, *(["--note-file", f] if verdict == "fail" else []), "--round", str(turn or s["round"]), ok=ok)

    def models(self): return [c["tool"] for c in self.lines("calls") if c["tool"] != "orca"]


ALEX, WANG, UI = ("{{BOT:Alex管家}}", "{{BOT:汪参谋}}", "{{BOT:UI姐}}")


def t_happy_and_merge():
    b = Box({"opencode": ["good"], "agy": ["pass"]})
    b.sh("echo mine > b.txt")  # 主目录有没提交的改动
    b.new(ORCA_AGENT_SESSION_ID="chat-1")
    s = b.wait("待批准")
    assert b.models() == ["opencode", "agy"] and not any(c["leak"] for c in b.lines("calls") if c["tool"] != "orca")
    m = b.lines("mail"); assert len(m) == 1 and ALEX in m[0]["to"] and m[0]["chat"] == "new"
    assert b.sh("cat a.txt b.txt; git branch --show-current") == "base\nmine\nmain"
    assert all(c["cwd"] == s["worktree"] for c in b.lines("calls") if c["tool"] != "orca")
    assert not os.path.exists(b.team + "/state/exhausted.json")  # 回答里的“额度”不误标
    b.card("merge", s["id"], "--ok", " ", ok=False)
    b.card("merge", s["id"], "--ok", "可以")
    assert b.sh("git show develop:a.txt; cat b.txt; git show main:a.txt") == "good\nmine\nbase"
    assert b.st()["approved"] == "可以" and "没有进行中" in b.card("board")

def t_no_duplicate_dispatch():
    b = Box({"opencode": ["slow+good"], "agy": ["pass"]})
    b.new(); b.wait("开发中")
    assert "不要重复派" in b.card("start", "D-20260101-01")
    r = lambda who: subprocess.run([sys.executable, b.team + "/bin/modelrouter.py", "run", who, "--spec", b.team + "/tasks/D-20260101-01.md"], env=b.env, capture_output=True, text=True).stdout
    assert "不要重复派" in r("全栈哥") and "不用另派" in r("找茬姬")
    b.wait("待批准"); assert b.models() == ["opencode", "agy"]

def t_check_failure_resumes_same_session():
    b = Box({"opencode": ["bad", "good"], "agy": ["pass"]}); b.new(); s = b.wait("待批准")
    c = [x for x in b.lines("calls") if x["tool"] == "opencode"]
    assert "-s" in c[1]["args"] and "验收命令没过" in c[1]["args"][-1] and s["fixes"] == 1

def t_review_reject_then_pass():
    b = Box({"opencode": ["good", "good+good"], "agy": ["reject", "pass"]}); b.new(); s = b.wait("待批准")
    assert s["fixes"] == 1 and "有 bug" in [x for x in b.lines("calls") if x["tool"] == "opencode"][1]["args"][-1]

def t_scope():
    b = Box({"opencode": ["good+extra", "unextra"], "agy": ["pass"]}); b.new(); b.wait("待批准")
    assert "other.txt" in [x for x in b.lines("calls") if x["tool"] == "opencode"][1]["args"][-1]

def t_review_names_unlisted_file():
    # 审查点名的文件可以改，并加进任务卡
    b = Box({"opencode": ["good", "extra"], "agy": ["rejectother", "pass"]}); b.new(); s = b.wait("待批准")
    oc = [x for x in b.lines("calls") if x["tool"] == "opencode"]; agy = [x for x in b.lines("calls") if x["tool"] == "agy"]
    assert s["fixes"] == 1 and "点名要改的文件" in oc[1]["args"][-1] and "点名要改" not in oc[0]["args"][-1]
    assert "- other.txt" in open(b.team + "/tasks/D-20260101-01.md").read() and any("- other.txt" in str(a) for a in agy[1]["args"]) and not s["reject"]
    # 没点名的照旧要还原
    b = Box({"opencode": ["good", "extra", "unextra+good"], "agy": ["reject", "pass"]}); b.new(); s = b.wait("待批准")
    assert s["fixes"] == 2 and "other.txt" not in open(b.team + "/tasks/D-20260101-01.md").read()

def t_asked_for_paths():
    sys.path.insert(0, BIN); import card
    st = {"worktree": "/w/x", "reject": "改src/a.ts:3，file:///w/x/e2e/b.ts#L1 和 `c.md`。另见 docs/README.md、lib/d.tsx"}
    assert card.asked_for(st, ["src/a.ts", "e2e/b.ts", "c.md", "README.md", "a.ts", "lib/d.ts", "z.ts"]) == ["src/a.ts", "e2e/b.ts", "c.md"]
    assert card.asked_for({"worktree": "/w/x"}, ["a"]) == []

def t_new_session_gets_whole_task():
    # 修复时超时重开、定范围换模型：新会话都要看得到需求；续原会话的不重复发
    b = Box({"opencode": ["bad", "sleep", "good"], "agy": ["pass"]}, CARD_MODEL_TIMEOUT="6"); b.new(); b.wait("待批准")
    oc = [x["args"] for x in b.lines("calls") if x["tool"] == "opencode"]
    assert ["-s" in a for a in oc] == [False, True, False] and ["把 a.txt 写成 good" in a[-1] for a in oc] == [True, False, True] and "验收命令没过" in oc[2][-1], oc
    b = Box({"opencode": ["scopebad", "limit"], "claude": ["scope", "good"], "agy": ["pass"]}); cid = ask_card(b); b.wait("待批准", cid=cid)
    c = [str(x["args"]) for x in b.lines("calls") if x["tool"] == "claude"]
    assert "只输出一段 JSON" in c[0] and "把 a.txt 写成 good" in c[0] and "上一次给的范围不能用" in c[0], c[0]

def t_escalate_then_consult_then_owner():
    b = Box({"opencode": ["bad"] * 3, "claude": ["bad"]}); b.new(); s = b.wait("卡住")
    assert b.models() == ["opencode"] * 3 + ["claude"]
    assert [WANG in m["to"] for m in b.lines("mail")] == [True]
    json.dump({"opencode": ["bad"] * 3, "claude": ["bad"]}, open(b.d + "/plan", "w"))
    b.card("retry", s["id"], "--note", "换个写法"); time.sleep(1); b.wait("卡住")
    m = b.lines("mail"); assert len(m) == 2 and ALEX in m[1]["to"], m
    assert "换个写法" in b.lines("calls")[-1]["args"][1] or any("换个写法" in str(c["args"]) for c in b.lines("calls"))

def t_strong_success_reviewed_by_other_model():
    b = Box({"opencode": ["bad"] * 3, "claude": ["good"], "agy": ["pass"]}); b.new(); s = b.wait("待批准")
    assert s["strong"] and s["review"]["model"] == "gemini-helium"

def t_network_and_limit_failover():
    b = Box({"opencode": ["limit"], "claude": ["good", "pass"], "agy": ["network"]}); b.new(); s = b.wait("待批准", "卡住")
    ex = json.load(open(b.team + "/state/exhausted.json"))
    assert s["status"] == "待批准" and "opencode" in ex and "gemini-helium" in ex and s["fixes"] == 0, (ex, s)
    assert ex["gemini-helium"]["until"] - time.time() < 1900 < ex["opencode"]["until"] - time.time()

def t_nothing_available_goes_to_owner():
    b = Box({"opencode*": "network", "agy*": "network", "claude*": "network"}); b.new(); s = b.wait("卡住")
    assert s["stuck_kind"] == "infra" and ALEX in b.lines("mail")[0]["to"]
    os.remove(b.team + "/state/exhausted.json"); json.dump({"opencode": ["good"], "agy": ["pass"]}, open(b.d + "/plan", "w"))
    b.card("retry", s["id"]); b.wait("待批准")

def t_timeout():
    b = Box({"opencode": ["sleep", "good"], "agy": ["pass"]}, CARD_MODEL_TIMEOUT="6"); b.new(); assert b.wait("待批准")["fixes"] == 0
    b = Box({"opencode": ["sleep", "sleep"]}, CARD_MODEL_TIMEOUT="6"); b.new(); b.wait("卡住")

def t_reviewer_cannot_change_code():
    b = Box({"opencode": ["good"], "agy": ["extra+bad+mute"], "claude": ["pass"]}); b.new(); s = b.wait("待批准")
    assert s["review"]["model"] == "claude-sonnet" and open(s["worktree"] + "/a.txt").read() == "good\n" and not os.path.exists(s["worktree"] + "/other.txt")

def t_crash_resume():
    b = Box({"opencode": ["good"], "agy": ["slow+pass", "pass"]}); b.new(); s = b.wait("审查中"); time.sleep(0.5)
    os.kill(b.st()["pid"], 9); time.sleep(0.3)
    assert "已中断" in b.card("board")
    s = b.st(); s["updated"] -= 60; json.dump(s, open(f"{b.team}/state/cards/{s['id']}.json", "w"))
    b.card("tick"); b.wait("待批准"); assert b.models().count("opencode") == 1

def t_cancel():
    b = Box({"opencode": ["sleep"]}); b.new(); b.wait("开发中"); time.sleep(1); b.card("cancel", "D-20260101-01"); assert b.st()["status"] == "已取消"
    assert "D-20260101-01" in b.card("board", "--all"); time.sleep(1); assert b.st()["status"] == "已取消"

def t_discard():
    b = Box({"opencode*": "good", "agy*": "pass"}); cid = "D-20260101-01"; b.new(); s = b.wait("待批准"); wt = s["worktree"]
    b.sh("git branch keep"); heads = lambda: b.sh("git for-each-ref --format='%(refname:short) %(objectname)' refs/heads"); dev = b.sh("git rev-parse develop")
    # 对不上号的一律不删
    f = f"{b.team}/state/cards/{cid}.json"; was = heads()
    for bad in ({"branch": "develop"}, {"worktree": b.repo}, {"worktree": os.path.dirname(wt)}):
        json.dump({**s, **bad}, open(f, "w")); b.card("cancel", cid, "--purge", ok=False); assert os.path.isdir(wt) and heads() == was
    json.dump(s, open(f, "w")); b.sh(f"git -C {wt} checkout -q --detach"); b.card("cancel", cid, "--purge", ok=False); assert os.path.isdir(wt) and b.st()["status"] == "待批准"
    b.sh(f"git -C {wt} checkout -q {s['branch']}")
    # 后面的卡还没建文件夹，要从这个分支接着做：不删
    b.new("--after", cid, cid="D-20260101-02", start=False); g = f"{b.team}/state/cards/D-20260101-02.json"
    json.dump({**s, "id": "D-20260101-02", "after": cid, "status": "待做", "worktree": wt + "-none"}, open(g, "w"))
    assert "D-20260101-02" in b.card("cancel", cid, "--purge", ok=False) and os.path.isdir(wt); os.remove(g)
    # 有没提交的文件也照删；别的分支不动
    open(wt + "/new.txt", "w").write("x"); b.card("cancel", cid, "--purge"); s = b.st()
    assert s["status"] == "已取消" and not os.path.exists(wt) and any("已删除" in h[1] for h in s["history"])
    assert "card/" not in heads() and "keep" in heads() and b.sh("git rev-parse develop") == dev and wt not in b.sh("git worktree list")
    # 不加 --purge 还是都留着；文件夹被手动删过也能丢弃
    b.new(cid="D-20260101-03"); s = b.wait("待批准", cid="D-20260101-03"); b.card("cancel", s["id"]); assert os.path.isdir(s["worktree"])
    b.new(cid="D-20260101-04"); s = b.wait("待批准", cid="D-20260101-04"); shutil.rmtree(s["worktree"]); b.card("cancel", s["id"], "--purge")
    assert s["branch"] not in heads() and "card/D-20260101-03" in heads()

def t_ui_flow():
    b = Box({"opencode*": "good", "agy*": "pass"}); b.new("--ui", "有（/logs）"); s = b.wait("设计审查")
    assert UI in b.lines("mail")[0]["to"] and len(b.lines("mail")) == 1
    b.judge("fail", "P1 太挤"); time.sleep(0.5); b.wait("设计审查")
    assert any("P1 太挤" in str(c["args"]) for c in b.lines("calls")); b.judge("pass"); b.wait("待批准")

def t_ui_recheck_is_small():
    b = Box({"opencode": ["good", "good+good2", "good"], "agy*": "pass"}); b.new("--ui", "有（/logs）", files="a.txt,b.txt"); s = b.wait("设计审查"); n = b.d + "/n"
    first = b.lines("mail")[0]["body"]; assert "这是复查" not in first
    b.judge("fail", "P1 太挤"); time.sleep(0.5); s = b.wait("设计审查")
    m = b.lines("mail")[-1]["body"]; kept = f"{b.team}/tasks/{s['id']}-design-last.md"
    assert "这是复查" in m and kept in m and s["looked"]["sha"][:12] in m and "- b.txt" in m and "- a.txt" not in m and open(kept).read() == "P1 太挤"
    assert f"design {s['id']} pass --round 2" in m and "报告：" in m  # 复查也要能交结论
    # 对不上提交记录：按首次审，不能漏看
    s["looked"]["sha"] = "0" * 40; sys.path.insert(0, BIN); import card; assert card.look_again(s) == "" and card.look_again({}) == ""
    # 通过以后又改了代码：只看这次改动
    s["looked"] = {"sha": b.sh(f"git -C {s['worktree']} rev-parse HEAD~1"), "verdict": "pass", "note": kept}; again = card.look_again(s)
    assert "上次已经通过" in again and kept not in again

def t_need_with_dependency():
    b = Box({"opencode": ["good", "good2"], "agy*": "pass"})
    b.new("--need", "R1", start=False)
    b.new("--need", "R1", "--after", "D-20260101-01", cid="D-20260101-02", check="grep -q good a.txt && grep -q good b.txt", files="b.txt")
    assert b.st("D-20260101-02")["status"] == "待做"
    b.card("start", "D-20260101-01"); b.wait("待验收", cid="D-20260101-02")
    m = b.lines("mail"); assert len(m) == 1 and WANG in m[0]["to"], m
    b.card("accept", "R1"); assert ALEX in b.lines("mail")[-1]["to"] and len(b.lines("mail")) == 2
    b.card("merge", "D-20260101-01", "--ok", "可以"); b.card("merge", "D-20260101-02", "--ok", "可以")
    assert b.sh("git show develop:a.txt develop:b.txt") == "good\ngood"

def t_merge_guards():
    b = Box({"opencode": ["good"], "agy": ["pass"]}); b.new("--base", "main"); s = b.wait("待批准")
    b.sh("echo wip > b.txt"); assert "没提交的改动" in b.card("merge", s["id"], "--ok", "可以", ok=False)
    b.sh("git commit -qam other"); b.card("merge", s["id"], "--ok", "可以"); assert b.sh("cat a.txt b.txt; git status --porcelain") == "good\nwip"
    b = Box({"opencode": ["good"], "agy": ["pass"]}); b.new(); s = b.wait("待批准")
    b.sh("git switch -q develop && echo clash > a.txt && git commit -qam x && git switch -q main")
    assert "冲突" in b.card("merge", s["id"], "--ok", "可以", ok=False); assert b.sh("git show develop:a.txt") == "clash" and b.st()["status"] == "待批准"
    b = Box({"opencode": ["good"], "agy": ["pass"]}); b.new(); s = b.wait("待批准")
    b.sh(f"cd {s['worktree']} && echo sneaky > b.txt"); assert "又有改动" in b.card("merge", s["id"], "--ok", "可以", ok=False)

def t_lint_and_auto_id():
    b = Box({}); assert "缺少文件" in b.new(files=" ", ok=False) and not os.listdir(b.team + "/tasks")
    b.sh("touch pnpm-lock.yaml"); assert "pnpm" in b.new(check="npm install && true", ok=False)
    day = time.strftime("%Y%m%d"); open(f"{b.team}/tasks/D-{day}-04-旧卡.md", "w").write("旧")
    assert f"D-{day}-05" in b.card("new", "--project", b.repo, "--title", "x", "--files", "a.txt", "--check", "true", "--body-file", b.d + "/body")

def live(b, **env):
    o = b.card("live", "--project", b.repo, "--body-file", b.d + "/body", **env); return o.split()[0], o

def t_live_edit():
    b = Box({"agy": ["pass"]}); cid, o = live(b, ORCA_AGENT_SESSION_ID="chat-9"); s = b.st(cid)
    json.dump({"result": {"chats": [{"id": "chat-9"}]}}, open(b.d + "/chats", "w"))
    # 面板要能认：开发中、没有死掉的进程号、写明是谁
    assert s["status"] == "开发中" and s["live"] and "pid" not in s and s["coder"]["name"] == "全栈哥" and s["worktree"] in o and b.models() == []
    s["updated"] -= 900; json.dump(s, open(f"{b.team}/state/cards/{cid}.json", "w"))
    assert "接着跑了 0 张" in b.card("tick"); bd = b.card("board"); assert "当场改" in bd and "中断" not in bd
    assert "还没有任何改动" in b.card("done", cid, "--check", "true", ok=False) and "直接在那个聊天" in b.card("say", cid, "x", ok=False)
    open(s["worktree"] + "/a.txt", "w").write("good\n"); open(s["worktree"] + "/new.txt", "w").write("n\n")
    b.card("done", cid, "--check", "grep -q good a.txt", "--note", "按钮用蓝色"); s = b.wait("待批准", cid=cid)
    assert b.models() == ["agy"] and "按钮用蓝色" in str(b.lines("calls")) and not s["live"]
    m = b.lines("mail"); assert len(m) == 1 and ALEX not in m[0]["to"] and m[0]["chat"] == "chat-9", m
    assert b.sh("git show develop:a.txt; cat a.txt") == "base\nbase"
    log = open(f"{b.team}/worklog/" + time.strftime("%Y-%m-%d.md")).read(); assert cid in log and "等主人批准" in log
    # 接回聊天再改
    assert s["worktree"] in b.card("take", cid) and b.st(cid)["live"]
    b.card("merge", cid, "--ok", "可以", ok=False); b.card("cancel", cid); assert b.st(cid)["status"] == "已取消" and os.path.isdir(s["worktree"])

def t_live_new_need_new_chat():
    import sqlite3
    b = Box({"agy*": "pass"}); d = b.home + ("/AppData/Roaming" if WIN else "/Library/Application Support") + "/orca"; os.makedirs(d, exist_ok=True); os.makedirs(b.home + "/bot")
    json.dump({"id": "bot-me"}, open(b.home + "/bot/bot.json", "w")); db = sqlite3.connect(d + "/agent-session-domain.db"); db.execute("create table agent_session_records(session_id text, record_json text)")
    db.execute("insert into agent_session_records values('chat-9',?)", (json.dumps({"launchDirectory": b.home + "/bot"}),)); db.commit(); db.close()
    me = {"ORCA_AGENT_SESSION_ID": "orca_session_id:chat-9"}; states = lambda: len([f for f in os.listdir(b.team + "/state/cards") if f.endswith(".json")])
    go = lambda *x, **e: b.card("live", "--project", b.repo, "--body-file", b.d + "/body", *x, **e)
    go(**me); assert states() == 1 and not os.path.exists(b.d + "/mail")  # 第一个需求：就在这里做
    assert "新聊天" in go(**me) and states() == 1; m = b.lines("mail")
    assert len(m) == 1 and "bot-me" in m[0]["to"] and m[0]["chat"] == "new" and "把 a.txt 写成 good" in m[0]["body"] and " live --project" in m[0]["body"]
    go("--here", **me); assert states() == 2 and len(b.lines("mail")) == 1
    go(ORCA_AGENT_SESSION_ID="orca_session_id:chat-10"); assert states() == 3 and len(b.lines("mail")) == 1  # 新聊天里照常开工，不会再转
    # 不写代码的新需求：转到自己的新聊天；认不出是谁的聊天就不转
    open(b.d + "/say", "w").write("# 写个标语\n要“短”一点\n"); assert "写个标语" in b.card("fresh", "--body-file", b.d + "/say", **me); m = b.lines("mail")
    assert len(m) == 2 and "bot-me" in m[1]["to"] and m[1]["chat"] == "new" and "要“短”一点" in m[1]["body"] and states() == 3
    assert "没转成" in b.card("fresh", "--body-file", b.d + "/say", ok=False) and len(b.lines("mail")) == 2

def t_limits():
    b = Box({}); d = b.home + "/.orca/bots/x"; os.makedirs(d + "/.claude"); json.dump({"id": "x", "name": "甲", "agent": "claude"}, open(d + "/bot.json", "w")); got = lambda f: json.load(open(d + f))
    raw = lambda *x: json.loads(b.card("limits", *x).strip().split("\n")[-1]); say = lambda *x: {k: v for k, v in raw(*x).items() if k != "bots"}; bot = lambda *x: {k: v for k, v in raw(*x)["bots"][0].items() if k not in ("max", "card")}
    assert say() == {"chat": 400000, "card": 400000, "failed": []} and not os.path.exists(d + "/opencode.json")  # 只看不写
    json.dump({"env": {"A": "1"}, "hooks": {}}, open(d + "/.claude/settings.json", "w")); json.dump({"theme": "t", "provider": {"opencode-go": {"models": {"glm-5.4": {"name": "g"}}}}}, open(d + "/opencode.json", "w"))
    assert say("--chat", "500000")["chat"] == 500000
    assert got("/.claude/settings.json") == {"env": {"A": "1", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50"}, "hooks": {}}  # 原来的设置都留着
    o = got("/opencode.json"); m = o["provider"]["opencode-go"]["models"]
    assert o["theme"] == "t" and m["glm-5.4"] == {"name": "g", "limit": {"context": 520000}} and m["grok-4.7"]["limit"]["context"] == 500000 and o["compaction"] == {"auto": True, "buffer": 20000}
    # 一个需求一个聊天的提醒：第一条不加，之后每条都加；子会话不加；不改原来的内容
    p = d + "/.opencode/plugins/one-need/index.js"; js = """import(process.argv[1]).then(async ({ default: x }) => { let f; const kid = { v: null }
      await x.setup({ session: { hook: async (n, g) => { f = g }, get: async () => ({ parentID: kid.v }) } })
      const u = (t) => ({ role: 'user', content: [{ type: 'text', text: t }] }), go = async (m) => { const e = { sessionID: 's', messages: m }; await f(e); return e.messages.map((y) => y.content.length).join('') }
      const m = [u('a'), { role: 'assistant', content: [] }, u('b')], out = [await go([u('a')]), await go(m), m[2].content.length]; kid.v = 'p'; console.log(out.concat(await go(m)).join(' ')) })"""
    assert subprocess.run(["node", "-e", js, p], capture_output=True, text=True).stdout.strip() == "1 102 1 101"
    assert "card" in open(p).read() and ("~/.orca" in open(p).read()) != WIN
    assert say("--card", "80000") == {"chat": 500000, "card": 80000, "failed": []} and got("/opencode.json") == o  # 只改开发卡，不动聊天
    b.card("limits", "--chat", "1100000", ok=False); assert say()["chat"] == 500000
    say("--chat", "1000000"); m = got("/opencode.json")["provider"]["opencode-go"]["models"]; assert m["glm-5.4"]["limit"]["context"] == 1000000 and m["grok-4.7"]["limit"]["context"] == 500000 and "100" in got("/.claude/settings.json")["env"].values()  # 不超过型号自己的窗口
    open(d + "/opencode.json", "w").write("{坏的"); r = say("--apply"); assert len(r["failed"]) == 1 and open(d + "/opencode.json").read() == "{坏的"  # 读不懂的不覆盖
    open(b.team + "/limits.json", "w").write('{"card": "多", "chat": 1}'); assert say() == {"chat": 400000, "card": 400000, "failed": []}
    # 每个 bot 单独设：不受统一值影响，选项不超过它那个型号的窗口，换了型号自动重算
    os.remove(d + "/opencode.json"); os.remove(b.team + "/limits.json"); pct = lambda: got("/.claude/settings.json")["env"]["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"]; oc = lambda m: got("/opencode.json")["provider"]["opencode-go"]["models"][m]["limit"]["context"]
    assert bot() == {"name": "甲", "window": 1000000, "own": None, "cap": 400000}
    assert bot("--bot", "甲", "--chat", "600000") == {"name": "甲", "window": 1000000, "own": 600000, "cap": 600000} and pct() == "60" and oc("glm-5.4") == 620000
    assert bot("--chat", "200000")["cap"] == 600000 and pct() == "60" and say()["chat"] == 200000
    small = json.dumps({"甲": ["claude", "claude-haiku-4-5-20251001"]}); assert bot("--now", small, "--apply")["cap"] == 200000 and pct() == "100"
    b.card("limits", "--now", small, "--bot", "甲", "--chat", "300000", ok=False); bot("--now", small, "--bot", "甲", "--chat", "100000"); assert pct() == "50"
    assert bot("--apply")["cap"] == 100000 and pct() == "10"  # 换回大窗口，还是 10 万
    assert bot("--now", json.dumps({"甲": ["opencode2", "opencode-go/grok-4.7"]}))["window"] == 500000
    for x in (["antigravity", "claude-opus-5-5-low"], ["opencode2", "opencode-go/没见过"]): assert bot("--now", json.dumps({"甲": x}))["cap"] is None; b.card("limits", "--now", json.dumps({"甲": x}), "--bot", "甲", "--chat", "300000", ok=False)
    assert bot("--bot", "甲", "--chat", "0") == {"name": "甲", "window": 1000000, "own": None, "cap": 200000} and pct() == "20"
    b.card("limits", "--bot", "没有", "--chat", "300000", ok=False)
    # Antigravity：聊天最多设 50 万；别人放在 hooks.json 里的钩子留着
    if os.path.exists(d + "/opencode.json"): os.remove(d + "/opencode.json")
    g = json.dumps({"甲": ["antigravity", "gemini-helium"]}); x = raw("--now", g, "--bot", "甲", "--chat", "500000")["bots"][0]; assert (x["cap"], x["max"], x["card"]) == (500000, 500000, None)
    b.card("limits", "--now", g, "--bot", "甲", "--chat", "600000", ok=False)
    k = got("/.agents/hooks.json"); assert "compact" in k["auto-compact"]["Stop"][0]["command"]; json.dump({**k, "mine": {"Stop": []}}, open(d + "/.agents/hooks.json", "w")); raw("--apply"); assert got("/.agents/hooks.json") == {**k, "mine": {"Stop": []}}
    # 开发卡单独设，和聊天互不影响
    x = raw("--now", g, "--bot", "甲", "--card", "200000")["bots"][0]; assert (x["own"], x["card"]) == (500000, 200000); assert raw("--bot", "甲", "--card", "0")["bots"][0]["card"] is None

def t_card_limit_per_bot():
    b = Box({"opencode": ["good"], "agy": ["pass"]}); json.dump({"card": 300000, "bot_cards": {"全栈哥": 100000, "找茬姬": 200000}}, open(b.team + "/limits.json", "w"))
    b.new(); b.wait("待批准"); c = {x["tool"]: x for x in b.lines("calls")}
    assert json.loads(c["opencode"]["cfg"])["provider"]["opencode-go"]["models"]["deepseek-v4.1-flash"]["limit"]["context"] == 120000 and c["agy"]["cap"] == "200000", c
    b = Box({"claude": ["good"], "agy*": "pass"}); json.dump({"card": 300000}, open(b.team + "/limits.json", "w")); b.new("--level", "高"); b.wait("待批准"); got = [(x["tool"], x["cap"]) for x in b.lines("calls") if x["tool"] != "orca"]; assert got == [("claude", "30"), ("agy", "300000")], got

def t_agy_chat_compact():
    import sqlite3
    b = Box({}); data = b.home + ("/AppData/Roaming" if WIN else "/Library/Application Support") + "/orca"; d = b.home + "/.orca/bots/x"; os.makedirs(d + "/.agents"); os.makedirs(data + "/agy-sessions/s/conversations")
    json.dump({"id": "x", "name": "甲"}, open(d + "/bot.json", "w")); json.dump({"bots": {"甲": 100000}}, open(b.team + "/limits.json", "w"))
    def num(n):
        o = b""
        while n > 127: o += bytes([n & 127 | 128]); n >>= 7
        return o + bytes([n])
    box = lambda k, v: num(k << 3 | 2) + num(len(v)) + v
    c = sqlite3.connect(data + "/agent-session-domain.db"); c.execute("create table agent_session_records(session_id text, record_json text)")
    c.execute("insert into agent_session_records values('chat-1',?)", (json.dumps({"provider": "antigravity", "providerHandleChain": [{"handle": {"nativeId": "conv-1"}}]}),)); c.commit(); c.close()
    def run(size, said="继续", cid="conv-1"):
        f = data + "/agy-sessions/s/conversations/conv-1.db"
        if os.path.exists(f): os.remove(f)
        c = sqlite3.connect(f); c.execute("create table gen_metadata(idx integer, data blob)"); c.execute("insert into gen_metadata values(1,?)", (box(1, box(4, b"\x10" + num(1000) + b"\x28" + num(size - 1000))),)); c.commit(); c.close()
        if os.path.exists(b.d + "/sent"): os.remove(b.d + "/sent")
        p = subprocess.run([sys.executable, b.team + "/bin/card.py", "compact"], cwd=d + "/.agents", env=b.env, input=json.dumps({"conversationId": cid, "lastUserInput": said}), capture_output=True, text=True)
        assert (p.returncode, p.stdout.strip()) == (0, "{}"), p.stderr  # 出什么错都不能影响聊天
        return open(b.d + "/sent").read().split() if os.path.exists(b.d + "/sent") else None
    assert run(99000) is None and run(100000) == ["agent", "send", "chat-1", "/compact", "--json"]
    assert run(150000, "/compact") is None and run(150000, cid="../x") is None and run(150000, cid="没有") is None  # 刚压缩过的不再压

def t_live_preapproved():
    b = Box({"agy": ["pass"]}); cid, _ = live(b); open(b.st(cid)["worktree"] + "/a.txt", "w").write("good\n")
    b.card("done", cid, "--check", "grep -q good a.txt", "--ok", "可以，合并吧"); s = b.wait("已合并", cid=cid)
    assert s["approved"] == "可以，合并吧" and b.sh("git show develop:a.txt; git show main:a.txt") == "good\nbase"
    m = b.lines("mail"); assert len(m) == 1 and "已合并" in m[0]["subject"] and m[0]["chat"] == "new", m
    # 审查打回后改过代码：之前的同意不算，要再问一次
    b = Box({"agy": ["reject", "pass"], "opencode": ["good+good2"]}); cid, _ = live(b); wt = b.st(cid)["worktree"]
    open(wt + "/a.txt", "w").write("good\n"); open(wt + "/b.txt", "w").write("x\n")
    b.card("done", cid, "--check", "grep -q good a.txt", "--ok", "可以"); b.wait("待批准", cid=cid)
    assert b.sh("git show develop:a.txt") == "base" and "再看一眼" in b.lines("mail")[-1]["body"]

def t_say_while_running():
    b = Box({"opencode": ["slow+good", "good2"], "agy": ["pass"]}); b.new(files="a.txt,b.txt"); b.wait("开发中"); time.sleep(1)
    assert "收到" in b.card("say", "D-20260101-01", "b 也要改"); s = b.wait("待批准")
    c = [x for x in b.lines("calls") if x["tool"] == "opencode"]
    assert len(c) == 2 and "-s" in c[1]["args"] and "b 也要改" in c[1]["args"][-1] and s["fixes"] == 0 and b.models().count("agy") == 1
    assert "b 也要改" in s["extra"] and not os.path.exists(f"{b.team}/state/cards/D-20260101-01.say")
    # 审查时插话：审完接着改，再审一次
    b = Box({"opencode": ["good", "good2"], "agy": ["slow+pass", "pass"]}); b.new(files="a.txt,b.txt"); b.wait("审查中"); time.sleep(1)
    b.card("say", "D-20260101-01", "b 也要改"); s = b.wait("待批准"); assert b.models() == ["opencode", "agy", "opencode", "agy"] and len(b.lines("mail")) == 1

def t_say_after_done():
    b = Box({"opencode": ["good", "good2"], "agy*": "pass"}); b.new(files="a.txt,b.txt"); b.wait("待批准")
    b.card("say", "D-20260101-01", "b 也要改"); time.sleep(0.6); s = b.wait("待批准")
    assert "b 也要改" in b.lines("calls")[-2]["args"][-1] or "b 也要改" in str(b.lines("calls")); assert open(s["worktree"] + "/b.txt").read() == "good\n"
    b.card("merge", s["id"], "--ok", "可以"); m = b.lines("mail"); assert "已合并" in m[-1]["subject"] and ALEX in m[-1]["to"]
    n = len(m); b.card("say", s["id"], "再改", ok=False); assert len(b.lines("mail")) == n

def ask_card(b):
    cid = b.card("ask", "--project", b.repo, "--body-file", b.d + "/body").split()[0]
    return cid

def t_ask_small():
    b = Box({"opencode": ["extra+scopebad", "scope", "good", "bad+good"], "agy": ["reject", "pass"]}); cid = ask_card(b); s = b.wait("待批准", cid=cid)
    c = [x["args"] for x in b.lines("calls") if x["tool"] == "opencode"]
    ids = {a[a.index("-s") + 1] for a in c[1:]}; assert len(ids) == 1 and len(c) == 4, c  # 定范围、开发、修复同一个会话
    assert s["title"] == "改 a" and not os.path.exists(s["worktree"] + "/other.txt") and "grep -q good" in open(f"{b.team}/tasks/{cid}.md").read()
    b.card("merge", cid, "--ok", "可以"); assert b.sh("git show develop:a.txt") == "good"
    assert ask_card(b) != cid
    r = subprocess.run([sys.executable, f"{b.team}/bin/card.py", "ask", "--project", b.repo, "--body-file", "-"], input="标准输入的需求\n细节", env=b.env, capture_output=True, text=True)
    assert r.returncode == 0 and "细节" in open(f"{b.team}/tasks/{r.stdout.split()[0]}-需求.md").read(), r.stderr

def t_popup_only_for_owner():
    b = Box({"opencode": ["bad", "good"], "agy": ["pass"]}); b.new(); b.wait("待批准")
    end = time.time() + 15  # Windows 的弹窗在后台跑，等它写完
    while not os.path.exists(b.d + "/popups") and time.time() < end: time.sleep(0.1)
    time.sleep(0.5); assert len(open(b.d + "/popups").read().split("\n")) == 2  # 中途修复不打扰，只弹一次
    b = Box({"opencode": ["good"], "agy": ["pass"]}); os.makedirs(b.team + "/state", exist_ok=True); open(b.team + "/state/notify-off", "w").close()
    b.new(); s = b.wait("待批准"); assert not os.path.exists(b.d + "/popups") and "doing" not in s and s["usage"][0]["at"] > 0

def t_ask_big_goes_to_planner():
    b = Box({"opencode": ["scopebig"]}); cid = ask_card(b); b.wait("已取消", cid=cid)
    m = b.lines("mail"); assert len(m) == 1 and WANG in m[0]["to"] and "把 a.txt" in m[0]["body"]

def t_ask_stuck_then_retry():
    b = Box({"opencode": ["scopebad"] * 3}); cid = ask_card(b); b.wait("卡住", cid=cid)
    json.dump({"opencode": ["scope", "good"], "agy": ["pass"]}, open(b.d + "/plan", "w")); b.card("retry", cid, "--note", "测试用 grep"); b.wait("待批准", cid=cid)
    assert any("测试用 grep" in str(c["args"]) for c in b.lines("calls"))

def set_flow(b, steps=None, files=None, extra=None):
    json.dump({"steps": steps or {}, "files": files or [], "extra": extra or []}, open(b.team + "/flow.json", "w"), ensure_ascii=False)

def t_flow_people():
    b = Box({"opencode*": "good", "agy*": "pass"})
    set_flow(b, {"写代码": {"bot": "b1", "name": "后端哥", "ask": "接口要写注释"}, "审查": {"bot": "b2", "name": "细心姐", "ask": "看并发"}, "验收": {"bot": "b9", "name": "验收员"}}, [{"path": "a.txt", "bot": "b3", "name": "前端哥", "ask": "按钮用蓝色"}])
    b.new("--need", "R1"); s = b.wait("待验收"); c = {x["tool"]: str(x["args"]) for x in b.lines("calls")}
    assert s["coder"]["name"] == "前端哥" and "程序员「前端哥」" in c["opencode"] and "按钮用蓝色" in c["opencode"] and "接口要写注释" not in c["opencode"]
    assert "「细心姐」" in c["agy"] and "看并发" in c["agy"]
    assert len(b.lines("mail")) == 1 and "b9" in b.lines("mail")[0]["to"] and s["step"] == "验收"
    b.card("accept", "R1"); assert "验收员验收通过" in str(b.st()["history"])

def t_flow_file_rules():
    sys.path.insert(0, BIN); import card
    st = {"flow": {"steps": {"写代码": {"name": "全栈哥"}}, "files": [{"path": "web/", "name": "前端哥"}, {"path": "api", "name": "后端哥"}]}}
    who = lambda *f: card.pick_coder(st, list(f))["name"]
    assert [who("web/a"), who("api/a", "api/b", "web/a"), who("x"), who("x", "y", "web/a"), who("webx/a"), card.pick_coder({}, ["web/a"])["name"]] == ["前端哥", "后端哥", "全栈哥", "全栈哥", "全栈哥", "全栈哥"]

def t_flow_extra_in_project():
    b = Box({"opencode": ["good", "good+good"], "agy": ["pass", "reject", "pass", "pass"]})
    set_flow(b, extra=[{"step": "查文案", "where": "专案", "bot": "b4", "name": "文案姐", "ask": "错别字不能有"}])
    b.new(); s = b.wait("待批准"); agy = [str(x["args"]) for x in b.lines("calls") if x["tool"] == "agy"]
    assert len(agy) == 4 and "错别字不能有" in agy[1] and "错别字不能有" not in agy[0] and "你是「文案姐」" in agy[1]
    assert s["fixes"] == 1 and s["extras"]["查文案"]["verdict"] == "PASS" and "查文案打回" in str(b.lines("calls")) and len(b.lines("mail")) == 1

def t_flow_extra_in_chat():
    b = Box({"opencode*": "good", "agy*": "pass"})
    set_flow(b, extra=[{"step": "测试", "where": "聊天", "bot": "b5", "name": "测试员", "ask": "真机点一遍"}])
    b.new("--ui", "有（/logs）"); s = b.wait("设计审查"); assert s["step"] == "审外观" and UI in b.lines("mail")[0]["to"]
    b.judge("pass"); s = b.st(); m = b.lines("mail")
    assert s["status"] == "设计审查" and s["step"] == "测试" and "b5" in m[1]["to"] and "真机点一遍" in m[1]["body"] and "等 测试员" in b.card("board")
    b.card("check", s["id"], "fail", ok=False); b.judge("fail", "点不动", "check")
    time.sleep(0.5); s = b.wait("设计审查"); assert s["step"] == "审外观" and "点不动" in str(b.lines("calls"))
    b.judge("pass"); b.judge("pass", cmd="check"); s = b.wait("待批准"); assert s["extras"]["测试"]["verdict"] == "PASS"

def t_flow_frozen_and_broken():
    b = Box({"opencode*": "slow+good", "agy*": "pass"}); b.new(); b.wait("开发中")
    set_flow(b, extra=[{"step": "测试", "where": "聊天", "bot": "b5", "name": "测试员", "ask": "x"}]); b.wait("待批准")  # 已经开的卡不受影响
    open(b.team + "/flow.json", "w").write("{坏的"); b.new(cid="D-20260101-02", files="b.txt,a.txt"); b.wait("待批准", cid="D-20260101-02")

def set_memory(b, rows, pid="proj-1"):
    out = []
    for i, (score, pending, title, text, x) in enumerate(rows):
        p = x.get("path") or f"20-Projects/{pid}/{'inbox' if pending else 'wiki'}/{i}.md"; f = f"{b.d}/vault/{p}"; os.makedirs(os.path.dirname(f), exist_ok=True)
        body = f"# {title}\n\n- 说明\n\n> {text}\n\n> 第二段引用\n" if pending else f"# {title}\n\n{text}\n"
        open(f, "w").write(f"---\nsensitivity: {x.get('sens', 'internal')}\n---\n\n" + body)
        out.append({"path": p, "pending": pending, "deprecated": False, "score": score, "section": {"heading": title, "startLine": 5, "endLine": 7}})
    json.dump({"vaultPath": b.d + "/vault", "projectId": pid, "results": out}, open(b.d + "/omem.json", "w"), ensure_ascii=False)

def t_memory_goes_to_dev_and_review():
    b = Box({"opencode": ["scope", "good"], "agy": ["pass"]})
    set_memory(b, [(30, True, "坑一", "环境变量会弄坏测试", {}), (13, False, "决定二", "主分支只在发布时动", {}), (12.5, False, "长的", "长" * 2000, {}), (12.4, False, "第四条", "不该带", {})])
    cid = ask_card(b); s = b.wait("待批准", cid=cid); c = [str(x["args"]) for x in b.lines("calls") if x["tool"] != "orca"]
    assert all("一律不要做" in x for x in c); assert len(c) == 3 and all("[未确认] 坑一：环境变量会弄坏测试" in x and "[已确认] 决定二：主分支只在发布时动" in x for x in c), c
    assert "第二段引用" not in str(c) and "不该带" not in str(c) and len(s["memory"]) == 3 and sum(len(m["text"]) for m in s["memory"]) <= 800
    rep = open(f"{b.team}/tasks/{cid}-report.md").read(); assert "带上的记忆" in rep and "坑一" in rep
    calls = open(b.d + "/omem.calls").read().strip().split("\n"); assert len(calls) == 1 and calls[0].startswith(b.repo + "|")

def t_memory_filters():
    b = Box({"opencode*": "good", "agy*": "pass"})
    set_memory(b, [(99, False, "保密的", "机密内容", {"sens": "confidential"}), (99, False, "别的专案", "串味", {"path": "20-Projects/other/wiki/a.md"}), (99, False, "跑出去", "越界", {"path": "../out.md"}), (9.9, False, "不够相关", "低分", {}), (11, True, "待审不够", "低分", {})])
    b.new(); s = b.wait("待批准"); assert s["memory"] == [] and "以前记下的" not in str(b.lines("calls")) and "没有足够相关" in str(s["history"])

def t_memory_title_only_section():
    b = Box({"opencode": ["good"], "agy": ["pass"]}); set_memory(b, [(20, False, "只有标题", "下面的正文", {})])
    o = json.load(open(b.d + "/omem.json")); o["results"][0]["section"].update(startLine=5, endLine=5); json.dump(o, open(b.d + "/omem.json", "w"))
    b.new(); assert b.wait("待批准")["memory"][0]["text"] == "下面的正文"

def t_memory_skip_and_failures():
    for i, bad in enumerate(("oa", "json", "off", "crash")):
        b = Box({"opencode": ["good"], "agy": ["pass"]}); set_memory(b, [(50, False, "标题", "内容", {})], pid="机密资料-1" if bad == "oa" else "proj-1")
        if bad == "json": open(b.d + "/omem.json", "w").write("坏")
        if bad == "off": os.makedirs(b.team + "/state", exist_ok=True); open(b.team + "/state/memory-off", "w").close()
        if bad == "crash": open(b.d + "/bin/omem", "w").write("#!/bin/sh\nexit 1\n")
        b.new(); assert b.wait("待批准")["memory"] == [], bad

DS, QZG = "opencode-go/deepseek-v4.1-flash", "{{BOT:全栈哥}}"

def set_bots(b, *bots):
    """假的 Orca 设置库。bots: (id, 名字, 型号, 强度)"""
    import sqlite3
    d = b.home + ("/AppData/Roaming" if WIN else "/Library/Application Support") + "/orca/profiles/local-default"; os.makedirs(d, exist_ok=True)
    rows = [{"id": i, "name": n, "agent": "claude" if (m or "").startswith("claude") else "antigravity" if (m or "").startswith("gemini") else "opencode2", "launch": {**({"model": m} if m else {}), **({"options": {"effort": e}} if e else {})}} for i, n, m, e in bots]
    c = sqlite3.connect(d + "/profile-state.db"); c.execute("create table if not exists profile_state_documents(domain text, payload text)")
    c.execute("delete from profile_state_documents"); c.execute("insert into profile_state_documents values('bots',?)", (json.dumps(rows, ensure_ascii=False),)); c.commit(); c.close()

def used(b): return [x["args"][x["args"].index("-m") + 1].partition("#")[2] for x in b.lines("calls") if x["tool"] == "opencode"]

def t_effort_follows_panel():
    b = Box({"opencode": ["scope", "slow+bad", "good"], "agy": ["pass"]}); set_bots(b, (QZG, "全栈哥", DS, "low")); cid = ask_card(b)
    end = time.time() + 30
    while len(used(b)) < 2 and time.time() < end: time.sleep(0.1)
    set_bots(b, (QZG, "全栈哥", DS, None)); s = b.wait("待批准", cid=cid)  # 中途改了设置，续原会话的修复用新的
    assert used(b) == ["low", "low", "default"], used(b)
    assert [u.get("effort") for u in s["usage"]] == ["low", "low", "default", None], s["usage"]

def t_saves_tokens():
    b = Box({"opencode": ["scope", "good"], "agy": ["pass"]}); cid = ask_card(b); b.wait("待批准", cid=cid)
    oc = [x for x in b.lines("calls") if x["tool"] == "opencode"]
    for x in oc:
        o = json.loads(x["cfg"]); m = o["provider"]["opencode-go"]["models"]["deepseek-v4.1-flash"]["limit"]["context"]
        assert m - o["compaction"]["buffer"] == 400_000 and "图片和截图不要打开" in x["args"][-1], x
    assert len(oc) == 2 and not any(x["cfg"] for x in b.lines("calls") if x["tool"] == "agy")
    b = Box({"claude": ["good"], "agy*": "pass"}); b.new("--level", "高"); b.wait("待批准"); assert b.models() == ["claude", "agy"], b.models()

def t_effort_falls_back_to_max():
    for bots, want in (([], "max"), ([("x", "别人", DS, "low")], "max"), ([(QZG, "全栈哥", None, None)], "default"), ([(QZG, "全栈哥", "opencode-go/glm-5.4", "low")], "")):
        b = Box({"opencode": ["good"], "agy": ["pass"]})
        if bots: set_bots(b, *bots)
        b.new(); b.wait("待批准"); assert used(b) == [want], (bots, used(b))

def set_backups(b, name, efforts):
    f = b.team + "/models.json"; c = json.load(open(f)); c["roles"][name].update(backups=list(efforts), efforts={k: v for k, v in efforts.items() if v}); json.dump(c, open(f, "w"))

def t_cards_follow_panel():
    """写代码和审查都按负责人在面板里的设置：默认模型 → 备用，连思考强度一起。"""
    ds, son, ZCJ = "oc-deepseek-v4.1-flash", "claude-sonnet-5-6", "{{BOT:找茬姬}}"
    def go(plan, coder, reviewer=None, spent=(), backups=None, *a):
        b = Box(plan); f = b.team + "/models.json"; c = json.load(open(f)); c["candidates"][son] = {"kind": "orca", "agent": "claude", "model": son, "pool": "claude-sonnet"}; c["roles"]["找茬姬"].pop("backups", None); json.dump(c, open(f, "w"))
        set_backups(b, "全栈哥", backups or {ds: "high", son: "medium"}); set_bots(b, (QZG, "全栈哥", *coder), *([(ZCJ, "找茬姬", *reviewer)] if reviewer else []))
        os.makedirs(b.team + "/state", exist_ok=True); json.dump({p: {"until": time.time() + 999} for p in spent}, open(b.team + "/state/exhausted.json", "w"))
        b.new(*a); st = b.wait("待批准"); return b, st, [x["args"] for x in b.lines("calls") if x["tool"] != "orca"]
    at = lambda a, k: a[a.index(k) + 1] if k in a else None; HE = ("gemini-helium", "medium")
    for level in ("低", "高"):  # 不分难度
        b, st, a = go({"agy": ["good"], "opencode": ["pass"]}, HE, (DS, "high"), (), None, "--level", level)
        assert b.models() == ["agy", "opencode"] and (at(a[0], "--model"), at(a[0], "--effort")) == HE and "--dangerously-skip-permissions" in a[0] and used(b) == ["high"], a
        assert [(u["model"], u["effort"]) for u in st["usage"]] == [("gemini-helium", "medium"), (ds, "high")], st["usage"]
    b, st, a = go({"opencode": ["good"], "claude": ["pass"]}, HE, (DS, "low"), ["gemini-helium"]); assert used(b) == ["high"] and b.models() == ["opencode", "claude"], b.models()  # 找茬姬也是 DeepSeek：不自己审自己
    b, st, a = go({"claude": ["good", "pass"]}, HE, None, ["gemini-helium", "opencode"]); assert (at(a[0], "--model"), at(a[0], "--effort"), st["dev"]["label"]) == (son, "medium", son), a
    b, st, a = go({"agy": ["limit"], "opencode": ["good"], "claude": ["pass"]}, HE); assert b.models() == ["agy", "opencode", "claude"] and used(b) == ["high"], b.models()  # 写到一半额度用完
    b, st, a = go({"claude": ["good"], "agy": ["pass"]}, ("claude-opus-5-6", "high"), HE); assert (at(a[0], "--model"), at(a[0], "--effort"), st["dev"]["label"]) == ("claude-opus-5-6", "high", "claude-opus-5-6")  # 配置里没登记过的型号也能用
    b, st, a = go({"agy": ["bad"] * 3, "claude": ["good"], "opencode": ["pass"]}, HE, (DS, None)); assert st["strong"] and b.models() == ["agy"] * 3 + ["claude", "opencode"] and used(b) == ["default"], b.models()  # 换强模型也只在他的名单里挑
    b, st, a = go({"opencode": ["good"], "agy": ["pass"]}, (DS, "low"), HE, (), {son: None}); assert used(b) == ["low"]

def t_card_scope_follows_panel():
    b = Box({"agy": ["scope", "bad", "good"], "opencode": ["pass"]}); set_bots(b, (QZG, "全栈哥", "gemini-helium", "high"), ("{{BOT:找茬姬}}", "找茬姬", DS, "high")); cid = ask_card(b); st = b.wait("待批准", cid=cid)
    a = [x["args"] for x in b.lines("calls") if x["tool"] == "agy"]; assert len(a) == 3 and all("--conversation" in x for x in a[1:]) and all(x[x.index("--effort") + 1] == "high" for x in a), a
    assert st["dev"]["label"] == "gemini-helium-high" and b.models()[-1] == "opencode", st["dev"]

def t_agy_usage_not_counted_twice():
    b = Box({"agy": ["scope", "bad", "denied", "good"], "opencode": ["pass"]}); set_bots(b, (QZG, "全栈哥", "gemini-helium", "medium"), ("{{BOT:找茬姬}}", "找茬姬", DS, "high"))
    cid = ask_card(b); s = b.wait("待批准", cid=cid)
    assert [(u["phase"], u["in"]) for u in s["usage"]] == [("定范围", 5), ("开发", 5), ("修复", 10), ("审查", 100)], s["usage"]  # 修复这步被拦了一次，自己接着做，算两次调用
    sys.path.insert(0, BIN); import card
    st = {}; one = {"in": 7, "cached": 2, "out": 1}
    assert card.this_time(st, "a", one) == one and card.this_time(st, "a", {"in": 9, "cached": 9, "out": 1}) == {"in": 2, "cached": 7, "out": 0}
    assert card.this_time(st, "b", one) == one and card.this_time(st, "a", {"in": 3, "cached": 1, "out": 1}) == {"in": 3, "cached": 1, "out": 1}

def t_review_gets_context():
    b = Box({"opencode*": "good", "agy*": "pass"}); rows = "\n".join(f"line{i}" for i in range(80))
    b.sh(f"mkdir -p src/tests && printf '%s\n' '{rows}' > src/m.py && cp src/m.py src/tests/m.py && git add . && git commit -qm x && git branch -f develop")
    sys.path.insert(0, BIN); import card
    base = b.sh("git rev-parse HEAD"); b.sh("sed -i.bak s/line40/new40/ src/m.py src/tests/m.py && rm -f src/*.bak src/tests/*.bak && git commit -qam y")
    d = card.wide_diff(b.repo, base); code, test = d.split("diff --git a/src/tests/m.py")
    assert "new40" in code and " line12\n" in code and " line5\n" not in code and "new40" in test and " line37\n" in test and " line30\n" not in test, d
    old, card.WIDE_CAP = card.WIDE_CAP, 100; short = card.wide_diff(b.repo, base); card.WIDE_CAP = old; assert " line12\n" not in short and short.count("new40") == 2
    b.new(); b.wait("待批准"); p = next(str(x["args"]) for x in b.lines("calls") if x["tool"] == "agy"); assert "同一步里一次读齐" in p and "+good" in p

def t_review_gets_related_code():
    b = Box({}); b.sh("mkdir -p src test")
    w = lambda f, s: open(b.repo + "/" + f, "w").write(s)
    pad = "\n".join(f"// {i}" for i in range(60))
    w("src/time.ts", "/** 说明 */\nexport function addMin(a: number) {\n  return a + LIMIT_MIN;\n}\nexport const LIMIT_MIN = 5;\n")
    w("src/rule.ts", f"export function latest(a: number) {{\n  return addMin(a);\n}}\n{pad}\nexport function other(a: number) {{\n  return latest(a) > 3;\n}}\n")
    w("test/rule.spec.ts", "latest(1);\n"); b.sh("git add . && git commit -qm x"); base = b.sh("git rev-parse HEAD")
    w("src/rule.ts", open(b.repo + "/src/rule.ts").read().replace("return addMin(a)", "return Math.max(addMin(a), 9)")); b.sh("git commit -qam y")
    sys.path.insert(0, BIN); import card
    r = card.related(b.repo, base); assert "用到 latest： src/rule.ts" in r and "return latest(a) > 3" in r and "addMin 的写法： src/time.ts:1" in r and "说明" in r and "spec" not in r, r
    old, card.RELATED_CAP = card.RELATED_CAP, 10; assert card.related(b.repo, base) == ""; card.RELATED_CAP = old
    w("a.txt", "z"); b.sh("git commit -qam z"); assert card.related(b.repo, "HEAD~1") == ""  # 不是代码就不附

def t_review_checklist_is_not_permission():
    b = Box({"opencode": ["good", "extra+good", "unextra+good"], "agy": ["rejectlist", "pass"]}); b.new(); s = b.wait("待批准")
    t = str(s["history"]); assert "改了任务卡没列的文件" in t and "用到它，没问题" not in t and "a.txt:1 有 bug" in t and "other.txt" not in str(s.get("files")), t
    sys.path.insert(0, BIN); import card
    assert card.only_must_fix("x\n必须修：a.txt:1 坏了\nVERDICT: FAIL").startswith("a.txt:1") and card.only_must_fix("x\n必须修：\nVERDICT: FAIL").startswith("x") and card.only_must_fix("a 坏了\nVERDICT: FAIL").startswith("a 坏了")

# 假的 Playwright：真的加载拍照脚本，只是浏览器和画面是假的
FAKE_PW = """class Frame { constructor(p) { this.p = p } page() { return this.p } async fill() { this.p.s = 'b' } async click() { this.p.s = 'a' } }
class Page { constructor() { this.s = 'a'; this.f = new Frame(this) } mainFrame() { return this.f } isClosed() { return false } url() { return 'http://x' }
  async evaluate(f, sel) { const on = this.s === 'b'; return { url: '/board', width: W, hits: on ? ['「' + sel.join() + '」90×36'] : [], bad: on ? ['页面横向超出 9px'] : [], near: on ? { x: 0 } : null, at: [1, 1], kit: ['「保存」60×44'], words: [this.s], inks: { '#111 在 #fff 上': { ratio: 4.6, eg: '「字」16px' } } } }
  async screenshot(o) { return Buffer.from(this.s + (o.clip ? 'near' : '')) } get mouse() { return { move: async () => {} } } async waitForTimeout() {} locator() { return { first: () => ({ isVisible: async () => false }) } } }
class Context { constructor() { this.a = [] } async newPage() { const p = new Page(); this.a.push(p); return p } pages() { return this.a } async close() {} }
class Browser { async newContext(o) { W = (o.viewport || {}).width || 1440; return new Context() } }
class Type { async launch() { return new Browser() } }
let W = 0; exports.chromium = new Type()
"""
FAKE_CLI = """const pw = require('playwright-core'), fs = require('fs')
;(async () => { fs.appendFileSync(process.env.FAKE_DIR + '/pw.calls', process.argv.slice(2).join(' ') + '\\n')
  const c = await (await pw.chromium.launch()).newContext({ viewport: { width: 390 } }), p = await c.newPage()
  await p.mainFrame().fill('日期'); await p.mainFrame().click('按钮'); await c.close(); process.exit(+(process.env.PW_RC || 0)) })()
"""

def shot_box(act="ui", **env):
    b = Box({"opencode*": act, "agy*": "pass"}, **env); w = b.repo + "/web/"
    for f, t in (("e2e/a.spec.ts", "test('旧的', async () => {\n  old()\n})\n"), ("playwright.config.ts", ""), ("a.vue", "<i class=\"old\" />\n"), ("node_modules/@playwright/test/cli.js", FAKE_CLI), ("node_modules/playwright-core/index.js", FAKE_PW)):
        os.makedirs(os.path.dirname(w + f), exist_ok=True); open(w + f, "w", encoding="utf-8").write(t)
    open(b.repo + "/.gitignore", "w").write("node_modules\n"); b.sh("git add . && git commit -qm web && git branch -f develop")
    return b

def shot_card(b):
    b.new("--ui", "看板", "--setup", f"mkdir -p web/node_modules && cp -R {b.repo}/web/node_modules/. web/node_modules/", files="a.txt,web/")
    return b.wait("设计审查")

def t_auto_shots_for_small_ui():
    b = shot_box(); s = shot_card(b); msg = b.lines("mail")[0]["body"]; ran = open(b.d + "/pw.calls").read()
    for x in ("这是小改动", "流程已经拍好真页面的图", "e2e/a.spec.ts:4", "「today」90×36", "⚠️ 页面横向超出 9px", "完全一样", "shot D-20260101-01 --width"): assert x in msg, (x, msg[-2500:])
    assert "各截一张" not in msg and "e2e/a.spec.ts:4" in ran and "e2e/a.spec.ts:1" not in ran
    d = b.team + "/tasks/D-20260101-01-design-shots"; assert sorted(os.listdir(d)) == ["1-390宽.png", "2-390宽-放大.png", "2-390宽.png"], os.listdir(d)
    assert not b.sh(f"git -C {s['worktree']} status --porcelain") and "doing" not in s and "截图已拍好" in str(s["history"])
    open(d + "/她自己存的.png", "w").write("x"); out = b.card("shot", "D-20260101-01", "--width", "768"); assert "1-768宽.png" in out and os.path.exists(d + "/她自己存的.png") and os.path.exists(d + "/1-390宽.png") and "2-768宽-鼠标移上.png" in out
    b.card("shot", "D-20260101-01"); assert os.path.exists(d + "/她自己存的.png")

def t_auto_shots_for_big_ui():
    b = shot_box(); b.sh("seq 1 90 > web/big.vue && git add . && git commit -qm big && git branch -f develop")
    s = shot_card(b); wt = s["worktree"]; open(wt + "/web/big.vue", "w").write("\n".join(f"<p>{i}</p>" for i in range(90))); b.sh(f"git -C {wt} commit -qam grow")
    sys.path.insert(0, BIN); import card
    st = {**b.st(), "id": "D-20260101-01"}; assert card.small_ui(st, "x") == ""
    m = card.big_ui(st, "图"); assert "按完整的标准审" in m and "一次读齐" in m and "看图就算看到真页面" in m and "<p>3</p>" in m and "照这个测试" not in m, m
    m = card.big_ui(st, ""); assert "看图就算" not in m and "照这个测试的写法造数据" in m
    old, card.BIG_DIFF = card.BIG_DIFF, 50; m = card.big_ui(st, "图"); card.BIG_DIFF = old; assert "<p>3</p>" not in m and "git diff" in m and "web/big.vue" in m
    out = b.card("shot", "D-20260101-01"); assert "1-390宽.png" in out and "量好的数据，直接用" in out and "4.6 #111 在 #fff 上，如「字」" in out and "「保存」60×44" in out and "/board" in out, out
    # 从头走一遍：改动大的卡也先拍图再派给 UI姐，资料照读
    b = shot_box("ui+grow"); s = shot_card(b); m = b.lines("mail")[0]["body"]
    assert "按完整的标准审" in m and "这是小改动" not in m and "流程已经拍好真页面的图" in m and "量好的数据" in m and "截图已拍好" in str(s["history"]), m[:1500]

def t_big_change_covers_every_file():
    b = Box({}); sys.path.insert(0, BIN); import card
    def w(f, s): os.makedirs(os.path.dirname(b.repo + "/" + f), exist_ok=True); open(b.repo + "/" + f, "w").write(s)
    w("web/playwright.config.ts", ""); w("web/e2e/z.txt", "")
    w("web/src/main.ts", "import Tag from './components/Tag.vue'\nimport A from './views/index.vue'\n"); w("web/src/b.ts", "import Tag from './components/Tag.vue'\n// index index Tag\n"); w("web/src/components/Tag.vue", "<i />\n"); w("web/src/views/index.vue", "<i />\n")
    b.sh("git add . && git commit -qm x"); base = b.sh("git rev-parse HEAD")
    for k in "abc":
        w(f"web/src/{k}.vue", "".join(f'<i class="{k}{i}x" :class="late(part) ? 1 : 2" />\n' for i in range(9))); w(f"web/e2e/{k}.spec.ts", "".join(f"test('{k}{i}', async () => {{\n}})\n" for i in range(9)))
    w("web/src/components/Tag.vue", "<b />\n"); w("web/src/views/index.vue", "<b />\n"); b.sh("git add . && git commit -qm y"); st = {"id": "D-20260101-01", "worktree": b.repo, "base_sha": base}
    c = card.changed_classes(st, 6); assert c == ["a0x", "b0x", "c0x", "a1x", "b1x", "c1x"], c  # 不能全挑自排在最前面的文件
    o = card.own_tests(st, None, 6)["web"]; assert [x[4] for x in o] == list("abcabc"), o
    u = card.shared_ui(st); assert "web/src/components/Tag.vue" in u and "web/src/views/index.vue" not in u, u  # 页面不是共用组件
    m = card.measured([{"width": 390, "kit": [], "inks": {"#fff 在 #fff 上": {"ratio": 1, "eg": "「补录」"}, "#888 在 #fff 上": {"ratio": 3.5, "eg": "「灰」"}}}], [0]); assert "算不准，看图判断：「补录」" in m and "3.5 #888" in m and "1 #fff" not in m, m

def t_pick_shots():
    sys.path.insert(0, BIN); import card
    got = [{"width": w, "page": "p", "n": n, "hits": ["x"], "words": ["列表"] + (["报错"] if n == 7 else []) + (["已保存"] if n == 9 else [])} for w in (1280, 390) for n in range(14)]
    keep = card.pick_shots(got, list(range(28)), 10); assert keep == [0, 7, 9, 13, 14, 21, 23, 27], keep  # 手机不会被电脑挤掉
    assert card.pick_shots(got, [1, 2], 10) == [1, 2]
    got[7]["same"] = "x"; assert 7 not in card.pick_shots(got, list(range(28)), 10)
    assert card.shot_when('click internal:role=listitem >> internal:has-text="A1"i >> internal:role=button[name="保存"i] 之前') == "click「A1 › 保存」之前" and card.shot_when("最后") == "最后"

def t_shots_fall_back():
    b = shot_box(PW_RC="1"); shot_card(b); assert "有测试没跑完" in b.lines("mail")[0]["body"]
    b = shot_box(); open(b.repo + "/web/node_modules/@playwright/test/cli.js", "w").write("process.exit(1)"); s = shot_card(b); msg = b.lines("mail")[0]["body"]
    assert "流程已经拍好" not in msg and "各截一张" in msg and "没拍到截图" in str(s["history"])
    assert "没拍到" in b.card("shot", "D-20260101-01")

def t_small_ui_review_is_short():
    b = Box({"opencode*": "good", "agy*": "pass"}); b.new("--ui", "有（/logs）"); s = b.wait("设计审查"); m = b.lines("mail")[0]["body"]
    assert "这是小改动，省着审" in m and "+good" in m and "design" in m
    b.judge("fail", "P1 太挤"); time.sleep(0.5)
    b.wait("设计审查", cid=s["id"]) if b.st()["status"] != "设计审查" else None
    for _ in range(40):
        if len(b.lines("mail")) > 1: break
        time.sleep(0.25)
    m = b.lines("mail")[1]["body"]; assert "这是复查" in m and "这是小改动" not in m
    sys.path.insert(0, BIN); import card
    base = b.sh("git rev-parse HEAD"); st = {"worktree": b.repo, "base_sha": base}
    b.sh("seq 1 61 > a.txt && git commit -qam big"); assert card.small_ui(st) == ""
    b.sh("git reset -q --hard " + base + " && mkdir e2e && seq 1 300 > e2e/a.spec.ts && echo x >> a.txt && git add . && git commit -qm t"); m = card.small_ui(st); assert "e2e/a.spec.ts" in m and "300" not in m  # 测试行数不算
    b.sh("for i in 1 2 3; do echo x > n$i.css; done; git add . && git commit -qm four"); assert card.small_ui(st) == ""

# 假的全量测试：a.txt 没改时“旧毛病”不过；b.txt 被改坏时“别的功能”不过；FLAKY 第一次不过
SUITE = """const fs = require('fs'), bad = [], n = process.env.FAKE_DIR + '/suite'; fs.appendFileSync(n, 'x')
if (fs.existsSync('old-bug')) bad.push('登录 › 旧毛病')
if (fs.readFileSync('b.txt', 'utf8') !== 'base\\n') bad.push('购物车 › 别的功能')
if (process.env.FLAKY && fs.readFileSync(n, 'utf8').length === 1) bad.push('偶发 › 抖了一下')
fs.writeFileSync('leftover.txt', 'x'); for (const b of bad) console.log('  ● ' + b + '\\n\\n    期望 1 得到 2\\n'); process.exit(bad.length ? 1 : 0)
"""

def suite_box(plan, extra="true", **env):
    b = Box(plan, **env); open(b.repo + "/suite.js", "w").write(SUITE); json.dump({"scripts": {"test": "node suite.js"}}, open(b.repo + "/package.json", "w"))
    b.sh(extra + " && mkdir -p src && echo 1 > src/x.js && git add . && git commit -qm suite && git branch -f develop"); return b

def t_full_tests_before_merge():
    full = lambda s: [(x["cmd"], x["ok"]) for x in s["checks"] if x["title"] == "合并前验收"]; js = {"files": "a.txt,b.txt,src/", "check": "grep -q good a.txt"}
    code = "good+js"
    # 弄坏了别的功能：退回去修，修好才算过
    b = suite_box({"opencode": [code + "+good2", code + "+back2"], "agy*": "pass"}); b.new(**js); s = b.wait("待批准"); t = str(b.lines("calls"))
    assert s["fixes"] == 1 and full(s) == [("npm run test", True)] and "购物车 › 别的功能" in t and "已重跑一次确认" in t and not s["old_fail"], s["history"]
    assert b.sh(f"git -C {s['worktree']} status --porcelain; git -C {s['worktree']} branch --show-current") == s["branch"]  # 测试留下的东西清掉了，也切回来了
    # 改动之前就不过的：不拦，告诉主人；同一个基线只对一次
    b = suite_box({"opencode*": code, "agy*": "pass"}, "touch old-bug"); b.new(**js); s = b.wait("待批准"); m = b.lines("mail")[-1]["body"]
    assert s["fixes"] == 0 and s["old_fail"] == ["登录 › 旧毛病"] and "要一起告诉主人" in m and "旧毛病" in m and len(open(b.d + "/suite").read()) == 2, m
    b.new(cid="D-20260101-02", **js); b.wait("待批准", cid="D-20260101-02"); assert len(open(b.d + "/suite").read()) == 3
    # 偶发：重跑就过，不退回
    b = suite_box({"opencode*": code, "agy*": "pass"}, FLAKY="1"); b.new(**js); s = b.wait("待批准"); assert s["fixes"] == 0 and full(s) == [("npm run test", True)]

def t_full_tests_picks_package():
    b = Box({}); w = lambda f, s: (os.makedirs(os.path.dirname(b.repo + "/" + f), exist_ok=True), open(b.repo + "/" + f, "w").write(s)); sys.path.insert(0, BIN); import card
    pk = lambda **s: json.dumps({"scripts": s})
    w("pnpm-lock.yaml", ""); w("package.json", pk(test="turbo")); w("web/package.json", pk(**{"test:ui": "playwright test", "test:e2e": "x"})); w("api/package.json", pk(test="jest")); w("api/prisma/schema.prisma", ""); w("old/package.json", pk(test='echo "Error: no test specified" && exit 1')); w("py/pytest.ini", "")
    b.sh("git add . && git commit -qm a"); st = {"worktree": b.repo, "base_sha": b.sh("git rev-parse HEAD")}; c = {"合并前验收": []}
    def go(*f):
        for x in f: w(x, "1")
        b.sh("git add . && git commit -qm b"); r = card.suites(st, c); b.sh("git reset -q --hard " + st["base_sha"]); return r
    assert go("web/src/a.vue", "api/src/a.ts") == ["cd api && pnpm exec prisma generate && pnpm run test", "cd web && pnpm run test:ui"] and go("py/a.py") == ["cd py && python3 -m pytest -q"]
    assert go("old/a.js") == [] and go("api/README.md") == [] and card.suites(st, {"合并前验收": ["自己写的"]}) == ["自己写的"]

def t_failed_names_and_nothing_ran():
    sys.path.insert(0, BIN); import card
    assert card.failed_names("  1) [m-390] › e2e/a.spec.ts:9:1 › 登录 › 能进 ─────\n    [m-390] › e2e/a.spec.ts:12:1 › 登录 › 能进 ────") == {"[m-390] › e2e/a.spec.ts › 登录 › 能进"} or card.failed_names("    [m-390] › e2e/a.spec.ts:12:1 › 登录 › 能进 ────") == {"[m-390] › e2e/a.spec.ts › 登录 › 能进"}
    assert card.failed_names("  ● 甲 › 乙\n  ● Console\nFAILED t.py::x") == {"甲 › 乙", "t.py::x"}
    for x in ("Tests:       18 skipped, 18 total", "\x1b[1mTests: \x1b[22m      18 skipped, 18 total", "Error: No tests found", "ℹ tests 0\nℹ pass 0", "  0 passing (1ms)", "No test files found, exiting with code 0"): assert card.nothing_ran(x), x
    for x in ("Tests:       17 skipped, 1 passed, 18 total", "  2 passed (6.8s)", "", "grep 找到了", "ok  \tpkg/a\t0.1s\nok  \tpkg/b\t0.1s [no tests to run]"): assert not card.nothing_ran(x), x
    b = Box({"opencode*": "good", "agy*": "pass"}); b.new(check="echo 'Tests:       18 skipped, 18 total'"); assert "一条测试都没跑到" in str(b.wait("卡住")["history"])

def t_ports_do_not_clash():
    sys.path.insert(0, BIN); import card
    p = [card.card_env({"id": f"D-2026{m}-{n:02d}"})["PW_PORT"] for m in ("1230", "1231") for n in range(1, 60)] + [card.card_env({"id": f"D-202701{d:02d}-{n:02d}"})["PW_PORT"] for d in range(1, 15) for n in range(1, 60)]
    assert len(set(p)) == len(p) and all(15200 <= int(x) < 17200 for x in p) and card.card_env({"id": "D-20260101-02B"})["PW_PORT"] != card.card_env({"id": "D-20260101-02"})["PW_PORT"]

def t_shared_style_is_told():
    b = Box({}); w = lambda f, s: (os.makedirs(os.path.dirname(b.repo + "/" + f), exist_ok=True), open(b.repo + "/" + f, "w").write(s)); sys.path.insert(0, BIN); import card
    w("src/main.ts", "import './styles/base.css'\n"); w("src/calc.ts", "const base = 1\n"); w("src/calc2.ts", "const base = 2\n"); w("src/styles/base.css", ".btn{height:36px}\n"); w("src/Head.vue", "<i />\n"); w("src/One.vue", "import Head from './Head.vue'\n<style scoped>\n.a{}\n</style>\n"); w("src/Two.vue", "import Head from './Head.vue'\n<style>\n.a{}\n</style>\n")
    b.sh("git add . && git commit -qm a"); base = b.sh("git rev-parse HEAD"); st = {"worktree": b.repo, "base_sha": base, "id": "D-20260101-01"}
    def go(f, old, new):
        w(f, open(b.repo + "/" + f).read().replace(old, new)); b.sh("git commit -qam b"); r = list(card.shared_ui(st)), card.small_ui(st); b.sh("git reset -q --hard " + base); return r
    f, m = go("src/styles/base.css", "36", "60"); assert f == ["src/styles/base.css"] and "全站都会用到" in m and "calc" not in m and "再挑 3 个" in m and "只看改到的这一处" not in m and "--test" in m
    f, m = go("src/Head.vue", "<i />", "<b />"); assert f == ["src/Head.vue"] and "2 处在用" in m, m
    f, m = go("src/One.vue", ".a{}", ".a{top:0}"); assert f == [] and "只看改到的这一处" in m
    assert go("src/Two.vue", ".a{}", ".a{top:0}")[0] == ["src/Two.vue"] and go("src/Two.vue", "import", "import  ")[0] == []  # 没写 scoped 的样式会影响全站

def t_shots_missed_the_change():
    b = shot_box(); open(b.repo + "/web/node_modules/playwright-core/index.js", "w").write(FAKE_PW.replace("const on = this.s === 'b'", "const on = false")); shot_card(b); m = b.lines("mail")[0]["body"]
    assert "可能没拍到" in m and "自己打开页面" in m and "各截一张" in m
    out = b.card("shot", "D-20260101-01", "--test", "web/e2e/a.spec.ts:1"); assert "补拍" in out and open(b.d + "/pw.calls").read().strip().split("\n")[-1].count("e2e/a.spec.ts:1") == 1

def t_cut_off_while_shooting():
    import signal
    b = shot_box(); cli = b.repo + "/web/node_modules/@playwright/test/cli.js"; open(cli, "w").write("setTimeout(() => {}, 60000)")
    b.new("--ui", "看板", "--setup", f"mkdir -p web/node_modules && cp -R {b.repo}/web/node_modules/. web/node_modules/", files="a.txt,web/")
    for _ in range(300):
        try: s = b.st()
        except (OSError, ValueError): s = {}
        if (s.get("doing") or {}).get("title") == "拍截图": break
        time.sleep(0.1)
    assert s["status"] == "审查中"; os.killpg(os.getpgid(s["pid"]), signal.SIGKILL); time.sleep(0.5); f = f"{b.team}/state/cards/{s['id']}.json"
    back = lambda **k: (lambda p: (p.update(updated=p["updated"] - 100, **k), json.dump(p, open(f, "w"))))(json.load(open(f)))
    open(s["worktree"] + "/web/node_modules/@playwright/test/cli.js", "w").write(FAKE_CLI); back(); assert "接着跑了 1 张" in b.card("tick"); s = b.wait("设计审查")
    assert len(b.lines("mail")) == 1 and "流程已经拍好" in b.lines("mail")[0]["body"] and b.models().count("agy") == 1 and "不重复审" in str(s["history"])  # 审过的不再花一次
    # 状态改了、消息还没发就断：也能接着；已经发出去的不重发
    back(); assert "接着跑了 0 张" in b.card("tick"); back(history=[x for x in s["history"] if not x[1].startswith("通知 UI")]); assert "接着跑了 1 张" in b.card("tick")
    for _ in range(100):
        if len(b.lines("mail")) == 2: break
        time.sleep(0.1)
    assert len(b.lines("mail")) == 2 and b.wait("设计审查")

def t_verdict_needs_this_round():
    b = Box({"opencode*": "good", "agy*": "pass"}); b.new("--ui", "有"); s = b.wait("设计审查"); go = lambda *a: b.card("design", s["id"], *a, ok=False)
    assert "--round 1" in b.lines("mail")[0]["body"] and "没看到这一轮的结论" in go("pass", "--round", "1") and "--round" in go("pass")
    assert "写的是打回" in b.judge("pass", "结论：打回\nP1 太挤", ok=False) and b.st()["status"] == "设计审查"
    b.card("say", s["id"], "再改一下")
    for _ in range(150):
        if len(b.lines("mail")) > 1: break
        time.sleep(0.1)
    s = b.wait("设计审查"); assert "不是最新一轮" in b.judge("pass", turn=1, ok=False) and b.st()["status"] == "设计审查"
    old = time.time() - 60; os.utime(s["chat_note"], (old, old)); assert "没看到这一轮" in go("pass", "--round", "2")  # 上一轮留下的文件不算
    b.judge("pass"); b.wait("待批准")

def t_live_review_follows_panel():
    b = Box({"opencode": ["pass"], "agy": ["pass"]}); set_bots(b, (QZG, "全栈哥", "gemini-helium", "medium"), ("{{BOT:找茬姬}}", "找茬姬", "oc-deepseek-v4.1-flash", "high"))
    cid, o = live(b); open(b.st(cid)["worktree"] + "/a.txt", "w").write("good\n"); b.card("done", cid, "--check", "grep -q good a.txt"); b.wait("待批准", cid=cid); assert b.models() == ["opencode"], b.models()

def t_stray_changes():
    def box(act):
        b = Box({"opencode*": "good", "agy*": "pass"}); b.sh(f"git init -q --bare {b.d}/r.git && git remote add origin {b.d}/r.git && git push -q origin develop")
        for n in ("opencode", "agy"): open(f"{b.d}/bin/{n}", "w").write(FAKE.replace('''    if a == "good": ''', '''    if a == "good": subprocess.run(["bash", "-c", ''' + repr(act) + ''']); '''))
        b.new(); return b, b.wait("待批准", "卡住")
    b, s = box("git push -q origin HEAD:refs/heads/leak; git push -q --force origin HEAD:develop"); heads = b.sh(f"git --git-dir={b.d}/r.git branch")
    assert s["status"] == "待批准" and heads.split() == ["develop"] and not s.get("odd"), (heads, s.get("odd"))
    assert b.sh("git push origin HEAD:refs/heads/mine 2>&1; git config --get-regexp url || true").find("blocked") < 0  # 主人自己推送不受影响
    b, s = box("cd ../../../../proj 2>/dev/null; cd $FAKE_DIR/proj && echo bad >> a.txt"); assert s["status"] == "卡住" and "a.txt" in s["reason"] and b.sh("cat a.txt") == "base\nbad", s["history"]
    b.sh("git checkout a.txt"); b.card("retry", s["id"]); s = b.wait("待批准"); assert b.models().count("opencode") == 1  # 还原后接着走，不重写
    b, s = box("cd $FAKE_DIR/proj && echo bad >> b.txt && git branch extra"); m = b.lines("mail")[-1]["body"]; assert s["status"] == "待批准" and "b.txt" in m and "extra" in m and "要一起告诉主人" in m, m

def t_small_tips_reach_owner():
    sys.path.insert(0, BIN); import card
    f = card.split_tips
    assert f("甲\n小建议：\n- src/a.vue:3 提示写错\n2. 乙\n\nVERDICT: PASS") == ("甲\n\nVERDICT: PASS", ["src/a.vue:3 提示写错", "乙"]) or f("甲\n小建议：\n- src/a.vue:3 提示写错\n2. 乙\n\nVERDICT: PASS")[1] == ["src/a.vue:3 提示写错", "乙"]
    assert f("甲\n**小建议：**\n- 一\n- 二\n- 三\n- 四\n## 截图\n- x.png")[1] == ["一", "二", "三"] and f("## 小建议（不打回）\n- 一\n截图路径：\n- a.png")[1] == ["一"] and f("小建议：数字不显眼")[1] == ["数字不显眼"]
    for x in ("没有必须修\nVERDICT: PASS", "小建议：无\nVERDICT: PASS", "小建议：\n- 无。\nVERDICT: PASS", "这里提到小建议的事"): assert f(x)[1] == [], x
    assert card.only_must_fix("必须修：\n- a.txt:1 坏了\n小建议：\n- other.txt:1 改一下\nVERDICT: FAIL").strip().endswith("a.txt:1 坏了\nVERDICT: FAIL") and "other" not in card.only_must_fix("a 坏了\n小建议：\n- other.txt:1 改\nVERDICT: FAIL")
    # 代码和外观的建议都到主人手里；打回时不夹带
    b = Box({"opencode*": "good", "agy*": "tips"}); b.new("--ui", "有"); s = b.wait("设计审查"); m = b.lines("mail")[0]["body"]; assert "小建议" in m and "最多 3 条" in m and "不要重复：\n- a.txt:1 提示不准" in m
    b.judge("fail", "结论：打回\nP1 太挤\n小建议：\n- b.txt 换个词"); time.sleep(0.5); s = b.wait("设计审查"); fix = str([c for c in b.lines("calls") if c["tool"] == "opencode"][-1]["args"]); assert "太挤" in fix and "换个词" not in fix
    b.judge("pass", "结论：通过\n小建议：\n- 数字不显眼，建议用红色"); s = b.wait("待批准"); m = b.lines("mail")[-1]["body"]
    assert "1. a.txt:1 提示不准" in m and "2. 数字不显眼" in m and "换个词" not in m and f"card{'.py' + chr(34) if WIN else ''} say" in m and "数字不显眼" in open(f"{b.team}/tasks/{s['id']}-report.md").read(), m
    b.card("say", s["id"], "第 2 条改一下"); time.sleep(0.5); s = b.wait("设计审查"); b.judge("pass", "结论：通过\n小建议：无"); b.wait("待批准"); assert "数字不显眼" not in b.lines("mail")[-1]["body"]  # 旧建议不留着

def t_same_test_runs_once():
    sys.path.insert(0, BIN); import card
    b = suite_box({"opencode*": "good+js", "agy*": "pass"}); ran = lambda: len(open(b.d + "/suite").read())
    b.new(files="a.txt,src/", check="npm test"); s = b.wait("待批准"); full = [x for x in s["checks"] if x["title"] == "合并前验收"]
    assert ran() == 1 and len(full) == 1 and full[0]["ok"] and "不重复跑" in str(s["history"]), s["checks"]
    b.card("say", s["id"], "再改一下"); time.sleep(0.5); s = b.wait("待批准"); assert ran() == 2  # 代码变了要重新跑
    b.new(cid="D-20260101-02", files="a.txt,src/", check="node suite.js x"); b.wait("待批准", cid="D-20260101-02"); assert ran() == 4  # 不是同一条，照跑
    w = b.repo + "/web"; os.makedirs(w); open(w + "/package.json", "w").write(json.dumps({"scripts": {"test:ui": "playwright test", "test": "jest"}})); st = {"worktree": b.repo}
    same = lambda x, y: bool(card.same_run(st, x) & card.same_run(st, y)); ui = "cd web && pnpm run test:ui"
    assert same(ui, "cd web && PW_PORT=1 pnpm exec playwright test") and same(ui, "cd web && pnpm test:ui") and same("cd web && pnpm exec prisma generate && pnpm run test", "cd web && npx jest")
    for x in ("cd web && pnpm exec playwright test e2e/a.spec.ts", "cd web && pnpm test:ui -g 登录", "cd web && pnpm test", "pnpm run test:ui"): assert not same(ui, x), x

def t_backup_effort_in_router():
    b = Box({"opencode": ["pass"]}); open(b.d + "/spec.md", "w").write("普通任务"); ds = "oc-deepseek-v4.1-flash"
    set_backups(b, "汪参谋", {"claude-opus": "high", "gemini-helium": "low", "gemini-helium-high": None, ds: "low"})
    os.makedirs(b.team + "/state", exist_ok=True); env = {**b.env, "ORCA_AGENT_SESSION_ID": "s"}; seen = []
    run = lambda *a: subprocess.run([sys.executable, b.team + "/bin/modelrouter.py", *a], env=env, capture_output=True, text=True)
    py = "import sys, json; sys.path.insert(0, sys.argv[1]); import modelrouter as r; r.sh = lambda a, **k: (print('CMD', json.dumps(a)), (0, '', ''))[1]; c = r.load_cfg(); [r.try_one(n, s, None, {'spec': sys.argv[2]}, c) for n, s in r.candidates(c, '汪参谋', use_bot=False)]"
    p = subprocess.run([sys.executable, "-c", py, b.team + "/bin", b.d + "/spec.md"], env=env, capture_output=True, text=True); got = [json.loads(x[4:]) for x in p.stdout.splitlines() if x.startswith("CMD")]
    assert len(got) == 4, p.stderr
    at = lambda a, k: a[a.index(k) + 1] if k in a else None
    assert [(at(a, "--model"), at(a, "--effort")) for a in got[:3]] == [("claude-opus-5-5", "high"), ("gemini-helium", "low"), ("gemini-helium", "high")], got
    assert at(got[3], "-m") == DS + "#low", got[3]
    p = run("run", "汪参谋", "--no-bot", "--spec", b.d + "/spec.md") if not WIN else None  # 命令行整条走一遍
    assert WIN or p.returncode == 0, p

def route(b, who, *a, env=None):
    open(b.d + "/spec.md", "w").write("普通任务")
    p = subprocess.run([sys.executable, b.team + "/bin/modelrouter.py", "run", who, "--spec", b.d + "/spec.md", *a], env=env or b.env, capture_output=True, text=True)
    return [x[3:].rsplit(":", 1) for x in p.stdout.splitlines() if x.startswith("== ")], p

def t_router_real_quota():
    """Orca 显示账号额度到了 100%，就不再派给它；过了重置时间、读不到时照常派。"""
    soon, past = (time.time() + 3600) * 1000, (time.time() - 60) * 1000; full = lambda at: {"usedPercent": 100, "windowMinutes": 300, "resetsAt": at}
    def go(who, limits, want, *bots):
        b = Box({"opencode": ["pass"]}); json.dump({"result": {"rateLimits": limits}}, open(b.d + "/limits", "w"))
        if bots: set_bots(b, *bots)
        got, p = route(b, who); assert got[0][0].startswith(want), (who, limits, got, p.stderr); return b, got
    b, got = go("汪参谋", {"claude": {"status": "ok", "weekly": full(soon)}, "antigravity": {"status": "ok", "buckets": [{"id": "gemini-5h", **full(soon)}]}}, "oc-deepseek"); assert b.lines("mail") == [] and "OK" in got[0][1]
    go("汪参谋", {"claude": {"status": "error", "session": full(soon)}}, "gemini-helium"); go("汪参谋", {"claude": {"status": "error", "session": full(past)}}, "bot:"); go("汪参谋", {"claude": {"status": "unavailable", "session": full(soon)}}, "bot:")
    go("找茬姬", {"antigravity": {"status": "ok", "buckets": [{"id": "3p-5h", **full(soon)}, {"id": "gemini-5h", "usedPercent": 9}]}}, "bot:")  # 用完的是 Antigravity 里的 Claude，不是 Gemini
    b = Box({"opencode": ["good"], "agy": ["pass"], "claude": ["good"]}); json.dump({"result": {"rateLimits": {"opencodeGo": {"status": "ok", "monthly": full(soon)}}}}, open(b.d + "/limits", "w"))
    b.new(); b.wait("待批准"); assert b.models() == ["claude", "agy"], b.models()  # 开发卡也不再先撞一次墙

def t_router_claude_limit_words():
    for said in ("You've hit your weekly limit · resets Dec 27 at 1am (Asia/Taipei)", "You’ve hit your 5-hour limit · resets 3:00am"):
        b = Box({"opencode": ["pass"]}); json.dump({"result": {"chats": [{"title": "team: [汪参谋] spec", "lastActivityAt": (time.time() + 5) * 1000, "lastSaid": said}]}}, open(b.d + "/chats", "w"))
        got, p = route(b, "汪参谋"); assert "FAILED" in got[0][1] and got[-1][0].startswith("oc-deepseek"), p.stdout
        assert "claude-sonnet" in json.load(open(b.team + "/state/exhausted.json"))
    b = Box({}); json.dump({"result": {"chats": [{"title": "team: [汪参谋] spec", "lastActivityAt": (time.time() + 5) * 1000, "lastSaid": "用户问：额度用完怎么办？提示 You've hit your weekly limit"}]}}, open(b.d + "/chats", "w"))
    got, p = route(b, "汪参谋"); assert len(got) == 1 and "OK" in got[0][1], p.stdout  # 只是正文里提到，不算

def t_router_level_and_changed_model():
    for who in ("汪参谋", "UI姐", "运维叔", "文案姐"):
        for level in ("low", "mid", "high"):
            b = Box({}); got, p = route(b, who, "--level", level); assert got[0][0].startswith("bot:") and len(b.lines("mail")) == 1, (who, level, p.stdout)
    # 主人直接在 Orca 里换了模型：按现在用的账号判断，不按 models.json 里记的
    b = Box({"opencode": ["pass"]}); cfg = json.load(open(b.team + "/models.json")); bot = cfg["roles"]["汪参谋"]["bot"]; os.makedirs(b.team + "/state", exist_ok=True)
    import sqlite3; set_bots(b, (bot, "汪参谋", "gemini-helium", "high")); d = b.home + ("/AppData/Roaming" if WIN else "/Library/Application Support") + "/orca/profiles/local-default/profile-state.db"
    c = sqlite3.connect(d); c.execute("update profile_state_documents set payload = json_set(payload, '$[0].agent', 'antigravity')"); c.commit(); c.close()
    json.dump({"claude-sonnet": {"until": time.time() + 999}}, open(b.team + "/state/exhausted.json", "w")); got, p = route(b, "汪参谋"); assert got[0][0].startswith("bot:"), p.stdout
    json.dump({"gemini-helium": {"until": time.time() + 999}}, open(b.team + "/state/exhausted.json", "w")); got, p = route(b, "汪参谋"); assert got[0][0].startswith("oc-deepseek"), p.stdout

def t_effort_of_directory_owner_and_reviewer():
    b = Box({"opencode": ["good", "pass"], "agy": ["mute"], "claude": ["network"]})
    set_flow(b, {"审查": {"bot": "b2", "name": "细心姐"}}, [{"path": "a.txt", "bot": "b3", "name": "前端哥"}])
    set_bots(b, (QZG, "全栈哥", DS, "max"), ("b3", "改过名", DS, "low"), ("b2", "细心姐", DS, "high")); b.new(); b.wait("待批准")
    assert used(b) == ["low", "high"], used(b)

def t_long_prompt_by_stdin():
    """Windows 走标准输入；这里在两个系统上都验证，三家都能收到完整的提示词，也能续会话。"""
    b = Box({"opencode": ["scope", "bad", "good"], "agy": ["pass"]}, CARD_STDIN="1"); cid = ask_card(b); b.wait("待批准", cid=cid)
    calls = [x for x in b.lines("calls") if x["tool"] in ("opencode", "agy")]
    assert [x["tool"] for x in calls] == ["opencode"] * 3 + ["agy"] and all(len(max(x["args"], key=len)) > 40 for x in calls), calls
    assert "-s" in calls[2]["args"] and "stream-json" in calls[3]["args"], calls
    b = Box({"claude": ["good"], "agy*": "pass"}, CARD_STDIN="1"); b.new("--level", "高"); b.wait("待批准"); assert b.models() == ["claude", "agy"]

def t_notify_right_chat():
    def got(from_chat, chats):
        b = Box({"opencode": ["good"], "agy": ["pass"]}); json.dump({"result": {"chats": chats}}, open(b.d + "/chats", "w"))
        b.env = {**b.env, "ORCA_AGENT_SESSION_ID": from_chat}; b.new(); st = b.wait("待批准"); assert st["from_chat"] == from_chat, st
        assert not any("失败" in h[1] for h in st["history"]), st["history"]
        return [m["chat"] for m in b.lines("mail")]
    assert got("chat-9", [{"id": "chat-9", "closed": False}]) == ["chat-9"]
    assert got("chat-9", [{"id": "chat-1", "lastSaid": "已转给 chat-9 那个会话"}]) == ["new"]  # 编号只是出现在正文里
    assert got("chat-9", [{"id": "chat-9", "closed": True}]) == ["new"]
    assert got("chat-shut", [{"id": "chat-shut"}]) == ["new"]  # 查的时候还开着，发的时候已经关了

def t_agy_writes_code():
    def go(*plan):
        b = Box({"agy": [*plan], "claude": ["pass"]}); cfg = json.load(open(b.team + "/models.json")); cfg["chains"]["code-low"] = ["gemini-helium", "oc-deepseek-v4.1-flash"]; json.dump(cfg, open(b.team + "/models.json", "w"))
        b.new(); st = b.wait("待批准"); return st, [x["args"] for x in b.lines("calls") if x["tool"] == "agy"], b.models()
    st, a, _ = go("good"); assert st["dev"]["label"] == "gemini-helium" and "--dangerously-skip-permissions" in a[0] and "--sandbox" not in a[0]
    # 只有写代码跳过权限检查：定范围、审查都不许带
    b = Box({"opencode": ["good"], "agy": ["pass"]}); b.new(); b.wait("待批准"); a = [x["args"] for x in b.lines("calls") if x["tool"] == "agy"]
    assert len(a) == 1 and not any("dangerously" in x for x in a[0]), a
    b = Box({"agy": ["scope", "good"], "claude": ["pass"]}); cfg = json.load(open(b.team + "/models.json")); cfg["chains"]["code-low"] = ["gemini-helium"]; json.dump(cfg, open(b.team + "/models.json", "w"))
    cid = ask_card(b); b.wait("待批准", cid=cid); a = [x["args"] for x in b.lines("calls") if x["tool"] == "agy"]
    assert ["--dangerously-skip-permissions" in x for x in a] == [False, True], a
    # 碰到不许跑的命令：回原会话接着做，不算失败
    st, a, _ = go("denied", "good"); assert st["dev"]["label"] == "gemini-helium" and "--conversation" in a[1] and "没有权限" in a[1][1], a[1]
    assert st["usage"][0]["in"] == 10 and not any(" fail" in h[1] for h in st["history"])
    # 一直被拒绝：最多接两次，再换模型
    b = Box({"agy*": "denied", "opencode": ["good"], "claude*": "pass"}); cfg = json.load(open(b.team + "/models.json")); cfg["chains"]["code-low"] = ["gemini-helium", "oc-deepseek-v4.1-flash"]; json.dump(cfg, open(b.team + "/models.json", "w"))
    b.new(); assert b.wait("待批准")["dev"]["label"] == "oc-deepseek-v4.1-flash"

def t_commands_for_this_system():
    b = Box({"opencode": ["good"], "agy": ["pass"]}); b.new(); b.wait("待批准"); m = " ".join(x["body"] for x in b.lines("mail"))
    want = 'python "$HOME/.orca/team/bin/card.py" merge' if WIN else "~/.orca/team/bin/card merge"
    if WIN and shutil.which("py"): want = want.replace("python", "py", 1)
    assert want in m and (not WIN or "~/.orca/team/bin/card" not in m), m

def t_router_bot_403():
    b = Box({"opencode": ["pass"]}); open(b.d + "/spec.md", "w").write("普通任务")
    json.dump({"result": {"chats": [{"title": "team: [汪参谋] spec", "lastActivityAt": (time.time() + 5) * 1000, "lastSaid": "API Error: Request blocked before it reached Anthropic's API (HTTP 403)"}]}}, open(b.d + "/chats", "w"))
    p = subprocess.run([sys.executable, b.team + "/bin/modelrouter.py", "run", "汪参谋", "--spec", b.d + "/spec.md"], env=b.env, capture_output=True, text=True)
    assert p.returncode == 0 and "网络被拦" in p.stdout and b.models() == ["opencode"], p.stdout
    assert "claude-sonnet" in json.load(open(b.team + "/state/exhausted.json"))
    b = Box({}); open(b.d + "/spec.md", "w").write("x")
    p = subprocess.run([sys.executable, b.team + "/bin/modelrouter.py", "run", "汪参谋", "--spec", b.d + "/spec.md"], env=b.env, capture_output=True, text=True)
    assert p.returncode == 0 and b.models() == [] and len(b.lines("mail")) == 1


if __name__ == "__main__":
    tests = {k[2:]: v for k, v in globals().items() if k.startswith("t_") and (len(sys.argv) < 2 or sys.argv[1] in k)}
    if len(sys.argv) > 1 and (m := __import__("re").match(r"(\d)/(\d)$", sys.argv[1])):  # 2/3 = 分三份跑第二份
        tests = {k[2:]: v for i, (k, v) in enumerate((k, v) for k, v in globals().items() if k.startswith("t_")) if i % int(m[2]) == int(m[1]) - 1}
    bad = 0
    with cf.ThreadPoolExecutor(6) as ex:
        fs = {ex.submit(f): n for n, f in tests.items()}
        for f in cf.as_completed(fs):
            e = f.exception(); bad += bool(e)
            print(("FAIL " if e else "ok   ") + fs[f] + (f"  {type(e).__name__}: {str(e)[:900]} @{e.__traceback__.tb_next.tb_lineno if e.__traceback__.tb_next else ''}" if e else ""))
    if not bad:
        for d in BOXES: shutil.rmtree(d, ignore_errors=True)
    print(f"{len(tests) - bad}/{len(tests)} 通过"); sys.exit(bool(bad))
