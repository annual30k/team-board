"""Windows 和 Mac 的差别，导出、导入、安装、自检四个脚本共用。"""
import hashlib, os, re, shutil, subprocess, sys

WIN = os.name == "nt"; H = os.path.expanduser("~")
if WIN:
    import winreg
    os.environ["PYTHONUTF8"] = "1"  # Windows 默认不是 UTF-8，中文会乱码
    for s in (sys.stdin, sys.stdout, sys.stderr):
        if s: s.reconfigure(encoding="utf-8")
    class _Popen(subprocess.Popen):
        """不弹黑窗口；命令按 PATH 找，.exe 和 .cmd 都认。"""
        def __init__(self, args, *a, **k):
            k["creationflags"] = k.get("creationflags", 0) | 0x08000000
            if k.get("text"): k.setdefault("encoding", "utf-8"); k.setdefault("errors", "replace")
            if isinstance(args, (list, tuple)): args = [shutil.which(args[0], path=(k.get("env") or os.environ).get("PATH")) or args[0], *args[1:]]
            super().__init__(args, *a, **k)
    subprocess.Popen = _Popen
    DATA = os.environ.get("ORCA_USER_DATA_PATH") or os.path.join(os.environ.get("APPDATA") or f"{H}/AppData/Roaming", "orca")
    os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", ""), *[os.path.join(os.environ[k], d) for k, d in (("LOCALAPPDATA", "Programs/Orca/resources/bin"), ("APPDATA", "npm")) if os.environ.get(k)]])
else:
    DATA = f"{H}/Library/Application Support/orca"

def _reg(root, key, name):
    try:
        with winreg.OpenKey(root, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k: return winreg.QueryValueEx(k, name)[0]
    except OSError: return None

def machine():
    """这台电脑的编号，只留摘要，用来认出“就是导出的那台”。"""
    if WIN: x = _reg(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", "MachineGuid")
    else:
        m = re.search(r'IOPlatformUUID" = "([^"]+)', subprocess.run(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, text=True).stdout); x = m and m[1]
    return hashlib.sha256(x.encode()).hexdigest() if x else None

def downloads():
    """“下载”文件夹。Windows 上可以改到别的盘，以系统记的为准。"""
    x = WIN and _reg(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders", "{374DE290-123F-4565-9164-39C4925E467B}")
    return os.path.expandvars(x) if x else os.path.join(H, "Downloads")

# bot 设定里的命令：Windows 没有 card 这个快捷方式，换成在 Git Bash 和 PowerShell 里都能跑的写法；导出时再换回来
NOTE = "\n\n这台电脑是 Windows：命令优先在 Git Bash 里运行。`<<'EOF'` 这种写法在 PowerShell 里不能用，要先把内容存成 UTF-8 文件，再用 `--body-file 文件`。\n"
JOIN = "~/.orca/team/bin/join-team.mjs"; JOIN_WIN = '"$HOME/.orca/team/bin/join-team.mjs"'  # PowerShell 不替 node 展开 ~
def here(t, note=True):
    if not WIN: return t
    py = "py" if shutil.which("py") else "python"
    n = re.sub(r"~/\.orca/team/bin/(card|modelrouter)(?![\w.-])", lambda m: f'{py} "$HOME/.orca/team/bin/{m[1]}.py"', t).replace(JOIN, JOIN_WIN)
    return n.rstrip("\n") + NOTE if note and n != t else n
def common(t):
    return re.sub(r'\b(?:py|python) "\$HOME/\.orca/team/bin/(card|modelrouter)\.py"', r"~/.orca/team/bin/\1", t.replace(NOTE, "\n").replace(JOIN_WIN, JOIN))
