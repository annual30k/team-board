// bot 自己聊天花的 token，最近 7 天。Orca 不汇总这些，所以去读各家工具留在本机的会话记录，都是只读。
import { readFile, readdir, stat } from 'node:fs/promises'
import { homedir } from 'node:os'
import { basename, dirname, join } from 'node:path'
import { DATA, TEAM, cached, sql } from './sh.mjs'

const WEEK = 7 * 864e5, SAFE = /^[\w-]+$/
const json = (t) => { try { return JSON.parse(t) } catch { return null } }

/* ---------- Antigravity：每次调用存成一段 protobuf ---------- */
function* fields(b) {
  let i = 0
  const int = () => { let v = 0, m = 1, c; do { c = b[i++]; v += (c & 127) * m; m *= 128 } while (c > 127 && i < b.length); return v }
  while (i < b.length) {
    const k = int(), n = Math.floor(k / 8), t = k % 8
    if (t === 0) yield [n, int()]
    else if (t === 2) { const len = int(); yield [n, b.subarray(i, i + len)]; i += len }
    else if (t === 1 || t === 5) i += t === 1 ? 8 : 4
    else return
  }
}
const first = (b, n) => { for (const [k, v] of fields(b)) if (k === n) return v }
/** 一次调用：1.4 是用量（2 新读、5 缓存、3 输出），1.19 是型号，2 是它对应的步骤。 */
export function agyCall(hex) {
  const b = Buffer.from(hex, 'hex'), main = first(b, 1), steps = first(b, 2)
  if (!Buffer.isBuffer(main)) return null
  const u = first(main, 4), model = first(main, 19)
  if (!Buffer.isBuffer(u)) return null
  const get = (n) => { const v = first(u, n); return typeof v === 'number' ? v : 0 }
  return { step: steps?.length ? [...fields(Buffer.concat([Buffer.from([8]), steps]))][0]?.[1] : null, model: Buffer.isBuffer(model) ? model.toString() : 'gemini', tokens: get(2) + get(5) + get(3) }
}
async function agy(id, dirs) {
  const out = []
  for (const d of dirs) {
    const f = join(d, `${id}.db`), s = await stat(f).catch(() => null)
    if (!s || s.mtimeMs < Date.now() - WEEK) continue
    out.push(...await once(f, `${s.mtimeMs}:${s.size}`, async () => {
      const times = new Map((await sql(f, 'select idx, hex(substr(metadata,1,24)) h from steps')).map((r) => { const t = first(Buffer.from(r.h ?? '', 'hex'), 1); return [r.idx, Buffer.isBuffer(t) ? first(t, 1) * 1000 : null] }))
      const calls = []
      for (let n = 0; ; n += 40) { // 分批读：一段最大有 1 MB 多
        const rows = await sql(f, `select idx, hex(data) h from gen_metadata where idx>=${n} and idx<${n + 40} order by idx`)
        for (const r of rows) { const c = agyCall(r.h); if (c) calls.push({ ...c, at: times.get(c.step) ?? calls.at(-1)?.at ?? s.mtimeMs }) }
        if (rows.length < 40) return calls
      }
    }))
  }
  return out
}

/* ---------- Claude：一行一条，同一条回答会记好几行，只算一次 ---------- */
async function claude(id, dir) {
  const side = join(dir, id, 'subagents'), files = [join(dir, `${id}.jsonl`), ...(await readdir(side).catch(() => [])).filter((f) => f.endsWith('.jsonl')).map((f) => join(side, f))]
  return (await Promise.all(files.map(async (f) => {
    const s = await stat(f).catch(() => null)
    if (!s || s.mtimeMs < Date.now() - WEEK) return []
    return once(f, `${s.mtimeMs}:${s.size}`, async () => {
      const seen = new Map()
      for (const line of (await readFile(f, 'utf8')).split('\n')) {
        const o = line.includes('"usage"') ? json(line) : null, u = o?.message?.usage
        if (o?.type === 'assistant' && u) seen.set(o.message.id, { at: Date.parse(o.timestamp), model: o.message.model, tokens: (u.input_tokens ?? 0) + (u.cache_creation_input_tokens ?? 0) + (u.cache_read_input_tokens ?? 0) + (u.output_tokens ?? 0) })
      }
      return [...seen.values()]
    })
  }))).flat()
}

/* ---------- OpenCode：会话开的子会话也算 ---------- */
async function opencode(ids, since) {
  const root = join(DATA, 'managed-data-accounts/opencode'), list = ids.map((x) => `'${x}'`).join(',')
  const q = `with recursive s(id,root) as (select id,id from session_v2 where id in (${list}) union select c.id,s.root from session_v2 c join s on c.parent_id=s.id)
    select s.root root, m.time_created at, json_extract(m.data,'$.model.id') model, coalesce(json_extract(m.data,'$.tokens.input'),0)+coalesce(json_extract(m.data,'$.tokens.output'),0)+coalesce(json_extract(m.data,'$.tokens.reasoning'),0)+coalesce(json_extract(m.data,'$.tokens.cache.read'),0)+coalesce(json_extract(m.data,'$.tokens.cache.write'),0) tokens
    from session_message m join s on s.id=m.session_id where m.type='assistant' and m.time_created>${since}`
  return (await Promise.all((await readdir(root).catch(() => [])).map((d) => sql(join(root, d, 'data/opencode/opencode.db'), q)))).flat()
}

/** 文件没变就不重读。 */
const kept = new Map()
async function once(file, mark, fn) {
  if (kept.get(file)?.mark !== mark) kept.set(file, { mark, value: await fn() })
  return kept.get(file).value
}

/** 每次调用一条：{ bot, model, tokens, at }。读不到 Orca 的会话库时返回 null。 */
export async function readBots() {
  const home = join(dirname(TEAM), 'bots'), since = Date.now() - WEEK, key = (p) => String(p ?? '').replaceAll('\\', '/').toLowerCase()
  const names = new Map((await Promise.all((await readdir(home).catch(() => [])).map(async (d) => [key(join(home, d)), json(await readFile(join(home, d, 'bot.json'), 'utf8').catch(() => ''))?.name]))).filter(([, n]) => n))
  if (!await stat(join(DATA, 'agent-session-domain.db')).catch(() => null)) return null
  const rows = await sql(join(DATA, 'agent-session-domain.db'), `select json_extract(record_json,'$.provider') provider, json_extract(record_json,'$.launchDirectory') dir, json_extract(record_json,'$.accountHome.path') home, json_extract(record_json,'$.providerHandleChain') chain
    from agent_session_records where json_extract(record_json,'$.updatedAt')>${since} and json_extract(record_json,'$.launchDirectory') is not null`)
  const own = new Map() // 会话号 -> 是谁的
  for (const r of rows) for (const h of json(r.chain) ?? []) {
    const id = h.handle?.nativeId ?? h.handle?.sessionId, bot = names.get(key(r.dir))
    if (bot && SAFE.test(id ?? '')) own.set(id, { ...r, bot })
  }
  const pick = (p) => [...own].filter(([, r]) => r.provider.startsWith(p)), out = []
  const add = (bot, calls) => { for (const c of calls) if (c.at >= since && c.tokens > 0) out.push({ bot, model: c.model, tokens: c.tokens, at: c.at }) }
  const sessions = join(DATA, 'agy-sessions'), dirs = (await readdir(sessions).catch(() => [])).map((d) => join(sessions, d, 'conversations'))
  const where = new Map() // 先列一遍文件，不逐个去试
  for (const d of dirs) for (const f of await readdir(d).catch(() => [])) if (f.endsWith('.db')) { const id = basename(f, '.db'); where.set(id, [...(where.get(id) ?? []), d]) }
  for (const [id, r] of pick('antigravity')) add(r.bot, await agy(id, where.get(id) ?? []))
  for (const [id, r] of pick('claude')) add(r.bot, await claude(id, join(r.home ?? join(homedir(), '.claude'), 'projects', r.dir.replace(/[^A-Za-z0-9]/g, '-'))))
  const oc = pick('opencode').map(([id]) => id)
  if (oc.length) for (const c of await opencode(oc, since)) add(own.get(c.root).bot, [c])
  return out
}
export const botCalls = () => cached('botcalls', 30000, readBots)
