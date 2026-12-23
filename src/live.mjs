// 专案会话此刻在做什么：DeepSeek 读 OpenCode 的会话记录，Claude 读它的会话文件，都是只读。
import { existsSync } from 'node:fs'
import { open, readdir, stat } from 'node:fs/promises'
import { homedir } from 'node:os'
import { basename, join } from 'node:path'
import { cached, cut, run } from './sh.mjs'

const ACCOUNTS = join(homedir(), 'Library/Application Support/orca/managed-data-accounts/opencode')
const dbs = () => cached('dbs', 6e5, async () => (await readdir(ACCOUNTS).catch(() => [])).map((d) => join(ACCOUNTS, d, 'data/opencode/opencode.db')).filter(existsSync))

/** 一次工具调用整理成一句人话。 */
export function say(tool, i = {}) {
  const name = String(tool ?? '').toLowerCase()
  const file = i.path ?? i.filePath ?? i.file_path
  const cmd = String(i.command ?? '')
  if (/^(edit|write|multiedit|patch|apply_patch|str_replace)/.test(name)) return { kind: 'edit', text: file ? `改 ${basename(file)}` : '改文件' }
  if (name === 'read') return { kind: 'read', text: `看 ${basename(file ?? '文件')}` }
  if (/^(grep|glob|list|search)/.test(name)) return { kind: 'search', text: `搜索 ${cut(i.pattern ?? i.query ?? file ?? '', 40)}` }
  if (/^(shell|bash)/.test(name)) {
    const c = cmd.replace(/^cd\s+\S+\s*(&&|;)\s*/, '')
    if (/playwright test|vitest|jest|test:/.test(c)) return { kind: 'test', text: '跑测试', detail: cut(c, 120) }
    if (/vue-tsc|tsc\b/.test(c)) return { kind: 'test', text: '检查类型', detail: cut(c, 120) }
    if (/^(rg|grep|ls|find)\b/.test(c)) return { kind: 'search', text: `搜索 ${cut(c.match(/["']([^"']+)["']/)?.[1] ?? c.replace(/^\w+\s*/, ''), 40)}` }
    if (/^(cat|sed|head|tail|nl)\b/.test(c)) return { kind: 'read', text: `看 ${basename(c.match(/[\w./-]+\.\w+/)?.[0] ?? '文件')}` }
    if (/^git (diff|status|log|show)/.test(c)) return { kind: 'read', text: '核对自己的改动' }
    return { kind: 'run', text: '运行命令', detail: cut(c, 120) }
  }
  return { kind: 'run', text: `使用 ${tool}` }
}

async function opencode(worktree) {
  const dir = worktree.replaceAll("'", "''")
  const sql = `select p.time_created, p.time_updated, json_extract(p.data,'$.tool'), json_extract(p.data,'$.name'), json_extract(p.data,'$.state.status'), substr(json_extract(p.data,'$.state.input'),1,2000)
    from session_part p join session_v2 s on s.id=p.session_id where s.directory='${dir}' and p.type='tool' order by p.time_created desc limit 60`
  const all = await Promise.all((await dbs()).map(async (db) => {
    const r = await run('/usr/bin/sqlite3', ['-readonly', '-json', '-cmd', '.timeout 800', db, sql])
    try { return JSON.parse(r.out || '[]') } catch { return [] }
  }))
  return all.flat().map((x) => {
    const [at, , t1, t2, status, input] = Object.values(x)
    let i = {}
    try { i = JSON.parse(input) } catch { /* 太长被截断 */ }
    return { at, ...say(t1 ?? t2, i), running: status === 'running' || status === 'pending', by: 'DeepSeek' }
  })
}

async function claude(worktree) {
  const dir = join(homedir(), '.claude/projects', worktree.replace(/[^A-Za-z0-9]/g, '-'))
  const files = await Promise.all((await readdir(dir).catch(() => [])).filter((f) => f.endsWith('.jsonl')).map(async (f) => ({ f: join(dir, f), t: (await stat(join(dir, f))).mtimeMs })))
  const last = files.sort((a, b) => b.t - a.t)[0]
  if (!last) return []
  const h = await open(last.f)
  try {
    const { size } = await h.stat(), n = Math.min(size, 4e5), buf = Buffer.alloc(n)
    await h.read(buf, 0, n, size - n)
    const out = [], ended = new Set()
    for (const line of buf.toString('utf8').split('\n')) {
      let o
      try { o = JSON.parse(line) } catch { continue }
      for (const p of Array.isArray(o.message?.content) ? o.message.content : []) {
        if (p.type === 'tool_use') out.push({ id: p.id, at: Date.parse(o.timestamp), ...say(p.name, p.input), by: 'Claude' })
        if (p.type === 'tool_result') ended.add(p.tool_use_id)
      }
    }
    return out.map(({ id, ...x }) => ({ ...x, running: !ended.has(id) }))
  } finally { await h.close() }
}

/** 最近的动作，新的在前；连着看同一个文件只留一条。 */
export async function actions(s, live) {
  if (!s.worktree) return []
  const all = (await Promise.all([opencode(s.worktree), claude(s.worktree)].map((p) => p.catch(() => [])))).flat().filter((x) => x.at)
  if (live && s.doing) all.push({ at: s.doing.at * 1000, kind: 'test', text: `脚本在跑${s.doing.title}`, detail: cut(s.doing.cmd, 160), running: true, by: '脚本' })
  all.sort((a, b) => b.at - a.at)
  return all.filter((x, i) => !all[i - 1] || all[i - 1].text !== x.text || all[i - 1].detail !== x.detail).slice(0, 40).map((x) => ({ ...x, running: live && x.running }))
}
