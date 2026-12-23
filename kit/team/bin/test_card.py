#!/usr/bin/env python3
"""card / modelrouter 的自动测试：假模型、假 orca、临时 HOME，不碰真实团队数据，不花额度。
运行：python3 ~/.orca/team/bin/test_card.py"""
import concurrent.futures as cf, json, os, shutil, subprocess, sys, tempfile, time

BIN = os.path.dirname(os.path.realpath(__file__))
BOXES = []
FAKE = r'''#!/usr/bin/env python3
import json, os, sys, time, subprocess, fcntl
d = os.environ["FAKE_DIR"]; name = os.path.basename(sys.argv[0]); args = sys.argv[1:]
lock = open(d + "/lock", "w"); fcntl.flock(lock, fcntl.LOCK_EX)
leak = [k for k in os.environ if k.startswith("ORCA_")]
open(d + "/calls", "a").write(json.dumps({"tool": name, "args": args, "cwd": os.getcwd(), "leak": leak, "t": time.time()}) + "\n")
if name == "orca":
    if "chats" in args:
        try: print(open(d + "/chats").read())
        except FileNotFoundError: print('{"result":{"chats":[]}}')
    else:
        b = args[args.index("--body-file") + 1]
        open(d + "/mail", "a").write(json.dumps({"to": args[args.index("--to") + 1], "chat": args[args.index("--chat") + 1] if "--chat" in args else "home", "subject": args[args.index("--subject") + 1], "body": open(b).read()}) + "\n")
        print('{"ok":true}')
    sys.exit(0)
plan = json.load(open(d + "/plan")); q = plan.get(name) or []
act = q.pop(0) if q else plan.get(name + "*", "fail-tool")
json.dump(plan, open(d + "/plan", "w")); lock.close()
sid = next((args[args.index(f) + 1] for f in ("-s", "--conversation", "--resume") if f in args), f"ses-{name}-{time.time()}")
def out(text, err=None):
    if name == "opencode":
        if err: print(json.dumps({"type": "error", "sessionID": sid, "error": {"message": err}})); sys.exit(1)
        print(json.dumps({"type": "text", "sessionID": sid, "part": {"text": text}}))
        print(json.dumps({"type": "step_finish", "sessionID": sid, "part": {"tokens": {"input": 100, "output": 10, "reasoning": 0, "cache": {"read": 1000}}}}))
    elif name == "claude":
        print(json.dumps({"result": err or text, "is_error": bool(err), "session_id": sid, "usage": {"input_tokens": 5}})); sys.exit(1 if err else 0)
    else:
        print(json.dumps({"response": err or text, "status": "ERROR" if err else "SUCCESS", "conversation_id": sid, "usage": {"input_tokens": 5}})); sys.exit(1 if err else 0)
for a in act.split("+"):
    if a == "good": open("a.txt", "w").write("good\n")
    elif a == "good2": open("b.txt", "w").write("good\n")
    elif a == "bad": open("a.txt", "a").write("bad\n")
    elif a == "extra": open("other.txt", "w").write("x\n")
    elif a == "unextra": os.remove("other.txt")
    elif a == "sleep": time.sleep(60)
    elif a == "slow": time.sleep(3)
    elif a == "pass": out("额度字样不该误标\nVERDICT: PASS"); sys.exit()
    elif a == "reject": out("a.txt:1 有 bug\nVERDICT: FAIL"); sys.exit()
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
        shutil.copy(os.path.join(BIN, "..", "models.json"), self.team)
        for n in ("opencode", "agy", "claude", "orca"):
            open(f"{self.d}/bin/{n}", "w").write(FAKE); os.chmod(f"{self.d}/bin/{n}", 0o755)
        # 假的搜索：测试绝不读真的知识库
        open(f"{self.d}/bin/omem", "w").write('#!/bin/sh\necho "$PWD|$*" >> "$FAKE_DIR/omem.calls"\ncat "$FAKE_DIR/omem.json" 2>/dev/null || echo "{}"\n'); os.chmod(f"{self.d}/bin/omem", 0o755)
        open(f"{self.d}/bin/osascript", "w").write('#!/bin/sh\nfor x; do :; done\necho "$x" >> "$FAKE_DIR/popups"\n'); os.chmod(f"{self.d}/bin/osascript", 0o755)
        json.dump(plan, open(self.d + "/plan", "w"))
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("ORCA_")}, "HOME": self.home, "FAKE_DIR": self.d,
                    "PATH": self.d + "/bin:" + os.environ["PATH"], "CARD_OPENCODE": self.d + "/bin/opencode", "ROUTER_BOT_WAIT": "1",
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

def t_escalate_then_consult_then_owner():
    b = Box({"opencode": ["bad"] * 3, "agy": ["bad"], "claude*": "pass"}); b.new(); s = b.wait("卡住")
    assert b.models() == ["opencode"] * 3 + ["agy"]
    assert [WANG in m["to"] for m in b.lines("mail")] == [True]
    json.dump({"opencode": ["bad"] * 3, "agy": ["bad"], "claude": ["bad"]}, open(b.d + "/plan", "w"))
    b.card("retry", s["id"], "--note", "换个写法"); time.sleep(1); b.wait("卡住")
    m = b.lines("mail"); assert len(m) == 2 and ALEX in m[1]["to"], m
    assert "换个写法" in b.lines("calls")[-1]["args"][1] or any("换个写法" in str(c["args"]) for c in b.lines("calls"))

def t_strong_success_reviewed_by_other_model():
    b = Box({"opencode": ["bad"] * 3, "agy": ["good"], "claude": ["pass"]}); b.new(); s = b.wait("待批准")
    assert s["strong"] and s["review"]["model"] == "claude-sonnet"

def t_network_and_limit_failover():
    b = Box({"opencode": ["limit"], "agy": ["good"], "claude": ["network"], "opencode*": "pass"}); b.new(); s = b.wait("待批准", "卡住")
    ex = json.load(open(b.team + "/state/exhausted.json"))
    assert "opencode" in ex and "claude-sonnet" in ex and s["fixes"] == 0, (ex, s)
    assert ex["claude-sonnet"]["until"] - time.time() < 1900 < ex["opencode"]["until"] - time.time()

def t_nothing_available_goes_to_owner():
    b = Box({"opencode*": "network", "agy*": "network", "claude*": "network"}); b.new(); s = b.wait("卡住")
    assert s["stuck_kind"] == "infra" and ALEX in b.lines("mail")[0]["to"]
    os.remove(b.team + "/state/exhausted.json"); json.dump({"opencode": ["good"], "agy": ["pass"]}, open(b.d + "/plan", "w"))
    b.card("retry", s["id"]); b.wait("待批准")

def t_timeout():
    b = Box({"opencode": ["sleep", "good"], "agy": ["pass"]}, CARD_MODEL_TIMEOUT="2"); b.new(); assert b.wait("待批准")["fixes"] == 0
    b = Box({"opencode": ["sleep", "sleep"]}, CARD_MODEL_TIMEOUT="2"); b.new(); b.wait("卡住")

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
    open(b.d + "/n", "w").write("P1 太挤"); b.card("design", s["id"], "fail", "--note-file", b.d + "/n"); time.sleep(0.5); b.wait("设计审查")
    assert any("P1 太挤" in str(c["args"]) for c in b.lines("calls")); b.card("design", s["id"], "pass"); b.wait("待批准")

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

def t_live_preapproved():
    b = Box({"agy": ["pass"]}); cid, _ = live(b); open(b.st(cid)["worktree"] + "/a.txt", "w").write("good\n")
    b.card("done", cid, "--check", "grep -q good a.txt", "--ok", "可以，合并吧"); s = b.wait("已合并", cid=cid)
    assert s["approved"] == "可以，合并吧" and b.sh("git show develop:a.txt; git show main:a.txt") == "good\nbase"
    m = b.lines("mail"); assert len(m) == 1 and "已合并" in m[0]["subject"] and m[0]["chat"] == "home", m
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
    assert len(open(b.d + "/popups").read().split("\n")) == 2  # 中途修复不打扰，只弹一次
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
    b.card("design", s["id"], "pass"); s = b.st(); m = b.lines("mail")
    assert s["status"] == "设计审查" and s["step"] == "测试" and "b5" in m[1]["to"] and "真机点一遍" in m[1]["body"] and "等 测试员" in b.card("board")
    b.card("check", s["id"], "fail", ok=False); open(b.d + "/n", "w").write("点不动"); b.card("check", s["id"], "fail", "--note-file", b.d + "/n")
    time.sleep(0.5); s = b.wait("设计审查"); assert s["step"] == "审外观" and "点不动" in str(b.lines("calls"))
    b.card("design", s["id"], "pass"); b.card("check", s["id"], "pass"); s = b.wait("待批准"); assert s["extras"]["测试"]["verdict"] == "PASS"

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
