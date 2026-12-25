import { execFile } from 'node:child_process'
import { existsSync } from 'node:fs'
import { readFile, rename } from 'node:fs/promises'
import { homedir, tmpdir } from 'node:os'
import { dirname, join } from 'node:path'

/** Windows 和 Mac 的差别都收在这个文件里。测试用 TEAM_BOARD_OS 模拟。 */
export const WIN = (process.env.TEAM_BOARD_OS ?? process.platform) === 'win32'
/** Orca 自己存设置和账号的文件夹。 */
export const DATA = process.env.TEAM_BOARD_DATA ?? (WIN ? process.env.ORCA_USER_DATA_PATH ?? join(process.env.APPDATA ?? join(homedir(), 'AppData/Roaming'), 'orca') : join(homedir(), 'Library/Application Support/orca'))

export const TEAM = process.env.TEAM_BOARD_TEAM ?? join(homedir(), '.orca/team')
/** 面板由 Orca 自己启动，所以从它的程序位置往上找，装在别的盘也找得到。 */
const above = (p) => { const out = []; for (let d = dirname(p); d !== dirname(d); d = dirname(d)) out.push(join(d, 'resources/bin/orca.exe'), join(d, 'bin/orca.exe')); return out }
const ORCA = [process.env.TEAM_BOARD_ORCA, ...(WIN ? [...above(process.execPath), join(process.env.LOCALAPPDATA ?? '', 'Programs/Orca/resources/bin/orca.exe'), 'C:/Program Files/Orca/resources/bin/orca.exe'] : ['/usr/local/bin/orca', '/Applications/Orca.app/Contents/Resources/bin/orca'])]

/** 跑一条命令，不抛错：{ ok, out, err }。参数按数组传，不经过 shell。 */
export const run = (bin, args, opts = {}) => new Promise((resolve) => {
  execFile(bin, args, { timeout: 10000, maxBuffer: 32e6, windowsHide: true, ...opts }, (e, out, err) => resolve({ ok: !e, out: String(out ?? ''), err: String(err || e?.message || '') }))
})
export const git = (dir, ...args) => run('git', ['--no-optional-locks', '-c', 'core.quotepath=false', ...(WIN ? ['-c', 'core.longpaths=true'] : []), '-C', dir, ...args])

export async function orca(...args) {
  const bin = ORCA.find((f) => f && existsSync(f))
  if (!bin) throw new Error('找不到 orca 命令')
  const r = await run(bin, [...args, '--json'])
  let d
  try { d = JSON.parse(r.out) } catch { throw new Error(r.err.slice(0, 200) || 'orca 返回的内容读不懂') }
  if (!d.ok) throw new Error(d.error?.message ?? 'orca 出错')
  return d.result
}

/** 从桌面启动的程序 PATH 很短，流程要用到 pnpm、node、claude 等，取登录终端的 PATH。 */
let path
export async function userEnv() {
  if (WIN) return winEnv()
  path ??= run(process.env.SHELL || '/bin/zsh', ['-lic', 'printf "\\n@@%s@@" "$PATH"'], { timeout: 8000 }).then((r) => r.out.match(/@@(.+)@@/)?.[1] ?? `${process.env.PATH}:/usr/local/bin:/opt/homebrew/bin`)
  const env = { ...process.env, PATH: await path }
  for (const k of Object.keys(env)) if (/^(ORCA_|ELECTRON_|NODE_OPTIONS)/.test(k)) delete env[k]
  return env
}

/** 跑一段 PowerShell。要带的内容放进环境变量，不拼进脚本。 */
const ps = (script, vars = {}, opts = {}) => run('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', `[Console]::OutputEncoding = [Text.Encoding]::UTF8; ${script}`], { env: { ...process.env, ...vars }, ...opts })
/** Windows 没有登录终端：从系统设置里读最新的 PATH，刚装的工具不用重启 Orca 就能找到。 */
async function winEnv() {
  const fresh = await cached('path', 60000, () => ps("[Environment]::GetEnvironmentVariable('Path','User') + ';' + [Environment]::GetEnvironmentVariable('Path','Machine')").then((r) => r.out.trim()))
  const env = {}
  let old = ''
  for (const [k, v] of Object.entries(process.env)) if (/^path$/i.test(k)) old = v; else if (!/^(ORCA_|ELECTRON_|NODE_OPTIONS)/i.test(k)) env[k] = v
  const seen = new Set(), sep = process.platform === 'win32' ? ';' : ':'
  env.PATH = [...old.split(sep), ...fresh.split(';'), join(process.env.APPDATA ?? '', 'npm'), join(homedir(), '.local/bin')].filter((d) => d && !seen.has(d.toLowerCase()) && seen.add(d.toLowerCase())).join(sep)
  env.PYTHONUTF8 = '1'
  return env
}

/** Python 怎么叫：[命令, ...固定参数]。Windows 上没装时，python 会是打开应用商店的假命令，所以要真的跑一下。 */
export async function python() {
  if (!WIN) return ['python3']
  const found = await cached('python', 60000, async () => {
    const env = await userEnv()
    for (const c of [['py', '-3'], ['python'], ['python3']]) if ((await run(c[0], [...c.slice(1), '-c', 'print(6*7)'], { env })).out.trim() === '42') return c
    return null
  })
  if (!found) { memo.delete('python'); memo.delete('path'); throw new Error(NO_PYTHON) }
  return found
}
export const NO_PYTHON = WIN ? '这台电脑还没有 Python。在终端运行 winget install --id Python.Python.3.13 -e，装好再来。' : '这台电脑还没有 Python。在终端运行 xcode-select --install，装好再来。'
export async function py(args, opts = {}) {
  const [bin, ...pre] = await python()
  return run(bin, [...pre, ...args], { env: await userEnv(), ...opts })
}

/** 只读查询。Orca 开着库时，最新的改动在旁边的 -wal 文件里，要用 ro 读；它收起 -wal 后 ro 打不开，这时主文件就是全的。 */
const QUERY = "import json,pathlib,sqlite3,sys; c=sqlite3.connect(pathlib.Path(sys.argv[1]).as_uri()+'?'+sys.argv[2],uri=True,timeout=1); c.row_factory=sqlite3.Row; print(json.dumps([dict(r) for r in c.execute(sys.argv[3])]))"
export const sql = async (file, q) => {
  for (const flags of ['mode=ro', 'mode=ro&immutable=1']) {
    const r = WIN ? await py(['-c', QUERY, file, flags, q]) : await run('/usr/bin/sqlite3', ['-json', '-cmd', '.timeout 1000', `file:${encodeURI(file)}?${flags}`, q])
    if (r.ok) try { return JSON.parse(r.out || '[]') } catch { /* 换一种再读 */ }
  }
  return []
}

/** 换上写好的新文件。Windows 上别的程序正好在读它时会被拒绝，等一下再换。 */
export async function swap(from, to) {
  for (let i = 0; ; i++) try { return await rename(from, to) } catch (e) {
    if (!WIN || i > 40 || !['EPERM', 'EACCES', 'EBUSY'].includes(e.code)) throw e
    await new Promise((r) => setTimeout(r, 50))
  }
}

const SHRINK = "Add-Type -AssemblyName System.Drawing; $a = [Drawing.Image]::FromFile($env:PIC_IN); $k = [Math]::Min(1, [int]$env:PIC_MAX / [Math]::Max($a.Width, $a.Height)); $b = New-Object Drawing.Bitmap $a, ([int]($a.Width * $k)), ([int]($a.Height * $k)); $f = if ($env:PIC_OUT.EndsWith('.jpg')) { [Drawing.Imaging.ImageFormat]::Jpeg } else { [Drawing.Imaging.ImageFormat]::Png }; $b.Save($env:PIC_OUT, $f)"
/** 把图片缩小成 data: 地址。jpeg 为真时转成 jpg。缩不了就用原图，原图太大就返回 null。 */
export async function picture(file, name, max, jpeg) {
  const out = join(tmpdir(), `${name}.${jpeg ? 'jpg' : 'png'}`)
  const r = WIN ? await ps(SHRINK, { PIC_IN: file, PIC_OUT: out, PIC_MAX: String(max) }, { timeout: 20000 }) : await run('/usr/bin/sips', [...(jpeg ? ['-s', 'format', 'jpeg', '-s', 'formatOptions', '70'] : []), '-Z', String(max), file, '--out', out])
  if (r.ok && existsSync(out)) return `data:image/${jpeg ? 'jpeg' : 'png'};base64,${(await readFile(out)).toString('base64')}`
  const raw = WIN ? await readFile(file).catch(() => null) : null
  return raw && raw.length < 4e6 ? `data:image/${/\.jpe?g$/i.test(file) ? 'jpeg' : /\.webp$/i.test(file) ? 'webp' : 'png'};base64,${raw.toString('base64')}` : null
}

/** 用默认浏览器打开。 */
export const openUrl = (url) => (WIN ? run('rundll32.exe', ['url.dll,FileProtocolHandler', url]) : run('/usr/bin/open', [url]))
/** 在访达或资源管理器里选中一个文件。 */
export const reveal = (file) => (WIN ? run('explorer.exe', [`/select,"${file.replaceAll('/', '\\')}"`], { windowsVerbatimArguments: true }) : run('/usr/bin/open', ['-R', file]))
/** 停掉自己启动的一组进程。 */
export async function killTree(pid) { if (WIN) await run('taskkill.exe', ['/T', '/F', '/PID', String(pid)]); else try { process.kill(-pid, 'SIGTERM') } catch { /* 已经停了 */ } }
/** 一个进程的完整命令行。 */
export const commandOf = async (pid) => (WIN ? await ps(`(Get-CimInstance Win32_Process -Filter 'ProcessId=${Number(pid)}').CommandLine`) : await run('/bin/ps', ['-o', 'command=', '-p', String(pid)])).out

/** 同一个 key 在 ms 内只真正算一次。 */
const memo = new Map()
export function cached(key, ms, fn) {
  const hit = memo.get(key)
  if (hit && Date.now() - hit.at < ms) return hit.value
  const value = fn()
  memo.set(key, { at: Date.now(), value })
  if (memo.size > 400) for (const [k, v] of memo) if (Date.now() - v.at > 6e5) memo.delete(k)
  Promise.resolve(value).catch(() => memo.delete(key))
  return value
}
export const forget = (key) => memo.delete(key)
export const cut = (s, n) => { s = String(s ?? '').replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n) + '…' : s }
/** 和 cut 一样限长，但换行和缩进都留着，给 Markdown 用。 */
export const whole = (s, n) => { s = String(s ?? '').trim(); return s.length > n ? s.slice(0, n) + '…' : s }
export const ID = /^D-\d{8}-\d{2,3}$/
