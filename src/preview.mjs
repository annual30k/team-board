// 启动某张卡自己的页面。每张卡一个端口，关卡或 2 小时后自动停。
import { spawn } from 'node:child_process'
import { existsSync, openSync } from 'node:fs'
import { mkdir, readFile, readdir, rm, writeFile } from 'node:fs/promises'
import net from 'node:net'
import { basename, join } from 'node:path'
import { ID, TEAM, run, userEnv } from './sh.mjs'

const DIR = join(TEAM, 'state/preview')
const file = (id) => join(DIR, `${id}.json`)
const alive = (pid) => { try { process.kill(pid, 0); return true } catch { return false } }
const listening = (port) => new Promise((r) => { const s = net.connect({ port, host: 'localhost' }); s.on('connect', () => { s.destroy(); r(true) }); s.on('error', () => r(false)) })
const bad = (m, code = 'action_failed') => Object.assign(new Error(m), { code })
const starting = new Set()

export async function config(s) {
  try { return JSON.parse(await readFile(join(TEAM, 'projects', basename(s.project), 'preview.json'), 'utf8')) } catch { return null }
}
export function choose(cfg, files, md = '') {
  const t = cfg?.targets.find((x) => files.some((f) => f.file.startsWith(x.match)))
  if (!t) return null
  const route = t.route ? (md.match(/^界面改动:.*?(\/[\w/-]+)/m)?.[1] ?? '/') : '/'
  return { ...t, path: route, note: cfg.backend && files.some((f) => f.file.startsWith(cfg.backend)) ? '这张卡也改了后端，但预览用的是主目录正在运行的后端，后端的改动看不到。' : '' }
}

async function free() {
  for (let p = 5181; p < 5199; p++) if (!(await listening(p))) return p
  throw bad('没有空闲端口了，先停掉几个预览')
}
export async function current(id) {
  try {
    const v = JSON.parse(await readFile(file(id), 'utf8'))
    if (alive(v.pid)) return v
    await rm(file(id), { force: true })
  } catch { /* 没有预览 */ }
  return null
}

export async function start(s, files, md) {
  const old = await current(s.id)
  if (old) return old
  if (starting.has(s.id)) throw bad('正在启动，稍等', 'conflict')
  starting.add(s.id)
  try {
    const cfg = await config(s), t = choose(cfg, files, md)
    if (!t) throw bad('这张卡没有可以预览的页面')
    const cwd = join(s.worktree, t.cwd)
    if (!existsSync(cwd)) throw bad('这张卡的工作目录已经不在了')
    if (cfg.needs && !(await listening(cfg.needs.port))) throw bad(`${cfg.needs.name}没有运行（端口 ${cfg.needs.port}），先启动 dev 环境`)
    await mkdir(DIR, { recursive: true })
    const port = await free(), log = openSync(join(DIR, `${s.id}.log`), 'w')
    const [bin, ...args] = t.cmd.map((x) => x.replace('{port}', port))
    const p = spawn(bin, args, { cwd, env: await userEnv(), detached: true, stdio: ['ignore', log, log] })
    let failed = null
    p.on('error', (e) => { failed = e.message }); p.on('exit', (c) => { failed ??= `启动后退出了（${c}）` })
    p.unref()
    for (let i = 0; i < 100 && !failed; i++) {
      if (await listening(port)) {
        const v = { id: s.id, pid: p.pid, port, name: t.name, url: `http://localhost:${port}${t.path}`, note: t.note, at: Date.now() }
        await writeFile(file(s.id), JSON.stringify(v))
        return v
      }
      await new Promise((r) => setTimeout(r, 250))
    }
    if (!failed) kill(p.pid)
    throw bad(`页面没启动起来：${failed ?? '25 秒内没有响应'}`)
  } finally { starting.delete(s.id) }
}

// 只停自己启动的那一组进程；进程号可能被系统复用，先核对端口参数。
function kill(pid) { try { process.kill(-pid, 'SIGTERM') } catch { /* 已经停了 */ } }
export async function stop(id) {
  const v = await current(id)
  if (v) {
    const r = await run('/bin/ps', ['-o', 'command=', '-p', String(v.pid)])
    if (r.out.includes(String(v.port))) kill(v.pid)
    await rm(file(id), { force: true })
  }
  return { stopped: true }
}
export async function sweep(raw) {
  for (const f of await readdir(DIR).catch(() => [])) {
    if (!f.endsWith('.json')) continue
    const id = f.slice(0, -5), v = ID.test(id) && (await current(id)), s = raw.find((x) => x.id === id)
    if (v && (Date.now() - v.at > 72e5 || !s || ['已合并', '已取消'].includes(s.status))) await stop(id)
  }
}
export async function show(url) {
  if (!/^http:\/\/localhost:\d+\//.test(url)) throw bad('只能打开本机预览', 'invalid_params')
  const r = await run('/usr/bin/open', [url])
  if (!r.ok) throw bad(`打不开：${r.err}`)
  return { ok: true }
}
