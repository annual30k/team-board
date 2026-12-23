import { execFile } from 'node:child_process'
import { existsSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

export const TEAM = process.env.TEAM_BOARD_TEAM ?? join(homedir(), '.orca/team')
const ORCA = [process.env.TEAM_BOARD_ORCA, '/usr/local/bin/orca', '/Applications/Orca.app/Contents/Resources/bin/orca']

/** 跑一条命令，不抛错：{ ok, out, err }。参数按数组传，不经过 shell。 */
export const run = (bin, args, opts = {}) => new Promise((resolve) => {
  execFile(bin, args, { timeout: 10000, maxBuffer: 32e6, ...opts }, (e, out, err) => resolve({ ok: !e, out: String(out ?? ''), err: String(err || e?.message || '') }))
})
export const git = (dir, ...args) => run('git', ['--no-optional-locks', '-c', 'core.quotepath=false', '-C', dir, ...args])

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
  path ??= run(process.env.SHELL || '/bin/zsh', ['-lic', 'printf "\\n@@%s@@" "$PATH"'], { timeout: 8000 }).then((r) => r.out.match(/@@(.+)@@/)?.[1] ?? `${process.env.PATH}:/usr/local/bin:/opt/homebrew/bin`)
  const env = { ...process.env, PATH: await path }
  for (const k of Object.keys(env)) if (/^(ORCA_|ELECTRON_|NODE_OPTIONS)/.test(k)) delete env[k]
  return env
}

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
