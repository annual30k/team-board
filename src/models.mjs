// 谁在用哪个 CLI、哪家公司的哪个模型、额度还剩多少、用完换谁。
import { existsSync } from 'node:fs'
import { mkdir, readFile, readdir, rename, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { TEAM, cached, forget, orca, run } from './sh.mjs'

const BOT_DIR = join(TEAM, '../bots')
const DATA = process.env.TEAM_BOARD_DATA ?? join(homedir(), 'Library/Application Support/orca')
const json = async (f) => { try { return JSON.parse(await readFile(f, 'utf8')) } catch { return {} } }

const MAKERS = [[/deepseek/, 'deepseek', '深度求索'], [/gemini/, 'gemini', 'Google'], [/claude/, 'claude', 'Anthropic'], [/gpt|codex/, 'openai', 'OpenAI'], [/grok/, 'grok', 'xAI'], [/qwen/, null, '阿里'], [/glm/, null, '智谱'], [/kimi/, null, '月之暗面'], [/minimax/, null, 'MiniMax'], [/doubao/, null, '字节跳动'], [/^hy\d/, null, '腾讯']]
const CLIS = { opencode2: ['opencode', 'OpenCode'], opencode: ['opencode', 'OpenCode'], antigravity: ['antigravity', 'Antigravity'], claude: ['claude-code', 'Claude Code'], codex: ['openai', 'Codex'], hermes: [null, 'Hermes'] }
const WORDS = { deepseek: 'DeepSeek', glm: 'GLM', gpt: 'GPT', hy: 'HY', minimax: 'MiniMax' }

/** opencode-go/deepseek-v4.1-flash → DeepSeek V4.1 Flash */
export function nice(id) {
  const s = String(id).split('/').pop().replace(/-(low|medium|high)$/, '').replace(/-20\d{6}$/, '').replace(/(\d)-(?=\d(?:-|$))/g, '$1.')
  return s.split('-').map((w) => WORDS[w.toLowerCase()] ?? w[0].toUpperCase() + w.slice(1)).join(' ')
}
export function describe(agent, id) {
  const cli = CLIS[agent] ?? [null, agent ?? '未知']
  const m = id && MAKERS.find(([re]) => re.test(String(id).split('/').pop().toLowerCase()))
  return { agent, id: id ?? null, name: id ? nice(id) : '默认型号', maker: m?.[2] ?? null, icon: m?.[1] ?? null, cli: cli[1], cliIcon: cli[0] }
}
const AGENT = { opencode: 'opencode2', hermes: 'hermes' }
const agentOf = (c) => c.agent ?? AGENT[c.kind] ?? null
const poolOf = (agent, id) => (agent === 'claude' ? 'claude-sonnet' : agent === 'antigravity' ? (/claude/.test(id ?? '') ? 'antigravity-claude' : 'gemini-helium') : /^opencode/.test(agent ?? '') ? 'opencode' : agent === 'codex' ? 'codex' : null)

/** 能给 bot 当备用的 CLI。Hydrogen、Neon 已经被 Helium 换掉，不再给选。 */
const USABLE = ['opencode2', 'antigravity', 'claude', 'codex'], RETIRED = /neon|hydrogen/
const ALIAS = { 'claude-opus': 'claude-sonnet', 'gemini-neon': 'gemini-helium', 'gemini-hydrogen': 'gemini-helium' }

/* ---------- 额度 ---------- */
const WINDOW = (m) => (m <= 300 ? '5 小时' : m <= 10080 ? '本周' : '本月')
const win = (w) => (w && Number.isFinite(w.usedPercent) ? { name: WINDOW(w.windowMinutes), used: Math.round(w.usedPercent), resets: w.resetsAt ?? null } : null)
/** Orca 自己读到的账号额度。只取百分比和时间，账号名、邮箱一律不带出来。 */
export function quotas(limits = {}) {
  const ok = (p) => (limits[p]?.status === 'ok' ? limits[p] : null), out = {}
  const plain = (p) => { const l = ok(p); return l ? [win(l.session), win(l.weekly), win(l.monthly)].filter(Boolean) : null }
  out.opencode = plain('opencodeGo'); out['claude-sonnet'] = plain('claude'); out.codex = plain('codex')
  const b = ok('antigravity')?.buckets
  const pick = (re) => b?.filter((x) => re.test(x.id ?? '')).map(win).filter(Boolean).sort((x, y) => x.name.localeCompare(y.name)) ?? null
  out['gemini-helium'] = b ? pick(/^gemini-/) : plain('antigravity'); out['antigravity-claude'] = pick(/^3p-/)
  return out
}
const limits = () => cached('limits', 20000, async () => quotas((await orca('account', 'list')).rateLimits)).catch(() => ({}))

/** 一个额度池现在能不能用：流程记下用完了，或者真实额度到了 100%。 */
export function poolState(pool, exhausted, quota, now = Date.now()) {
  const windows = quota[pool] ?? quota[ALIAS[pool]] ?? null, e = exhausted[pool], until = (e?.until ?? 0) * 1000, full = windows?.find((w) => w.used >= 100)
  return { pool, windows, marked: until > now, off: until > now || !!full, until: until > now ? until : full?.resets ?? null, reason: until > now && /network/.test(e.reason ?? '') ? '网络连不上' : '额度用完' }
}

/* ---------- bot ---------- */
/** 现有的 bot，新建的会自动出现。 */
export const readBots = () => cached('bots', 15000, async () => {
  const dirs = await readdir(BOT_DIR).catch(() => [])
  const all = await Promise.all(dirs.map(async (dir) => ({ ...(await json(join(BOT_DIR, dir, 'bot.json'))), dir })))
  return all.filter((b) => b.id && b.name).map(({ id, name, agent, dir }) => ({ id, name, agent, dir }))
})
export async function readFace(name) {
  const b = (await readBots()).find((x) => x.name === name), f = b && join(BOT_DIR, b.dir, 'avatar.png')
  if (!f || !existsSync(f)) return { src: null }
  return cached(`face:${b.id}`, 6e5, async () => {
    const out = join(process.env.TMPDIR ?? '/tmp', `team-board-face-${b.id.replace(/[^\w-]/g, '')}.png`)
    const r = await run('/usr/bin/sips', ['-Z', '176', f, '--out', out])
    return { src: r.ok ? `data:image/png;base64,${(await readFile(out)).toString('base64')}` : null }
  })
}
/** 只读查询。Orca 开着库时，最新的改动在旁边的 -wal 文件里，要用 ro 读；它收起 -wal 后 ro 打不开，这时主文件就是全的。 */
export const sql = async (file, q) => {
  for (const flags of ['mode=ro', 'immutable=1']) {
    const r = await run('/usr/bin/sqlite3', ['-json', '-cmd', '.timeout 1000', `file:${encodeURI(file)}?${flags}`, q])
    if (r.ok) try { return JSON.parse(r.out || '[]') } catch { /* 换一种再读 */ }
  }
  return []
}
/** Orca 里每个 bot 的正式设置（用什么 CLI、什么型号）。只读，只取这几项。 */
const saved = () => cached('saved', 5000, async () => {
  const rows = await sql(join(DATA, 'profiles/local-default/profile-state.db'), `select json_extract(b.value,'$.id') id, json_extract(b.value,'$.agent') agent, json_extract(b.value,'$.launch.model') model, json_extract(b.value,'$.launch.options.effort') effort from (select payload from profile_state_documents where domain in ('bots','botsNewerAgents')) d, json_each(d.payload) b`)
  return Object.fromEntries(rows.map((r) => [r.id, r]))
})
/** 没指定型号的 OpenCode bot，看它最近一次回复实际用了哪个。 */
const fallback = () => cached('fallback', 6e5, async () => {
  const root = join(DATA, 'managed-data-accounts/opencode')
  for (const d of await readdir(root).catch(() => [])) {
    const f = join(root, d, 'data/opencode/opencode.db')
    if (!existsSync(f)) continue
    const [r] = await sql(f, `select json_extract(m.data,'$.model.id') id from session_v2 s join session_message m on m.session_id = s.id where s.model is null and m.type = 'assistant' and json_extract(m.data,'$.model.id') is not null order by m.time_created desc limit 1`)
    if (r?.id) return r.id
  }
  return null
})
/** 刚在面板上换的。Orca 过一会才写进设置文件，这段时间以这里为准。 */
export const justSet = new Map()
const settingOf = (id, set) => { const j = justSet.get(id); return j && Date.now() - j.at < 20000 ? j : set[id] }
const TITLES = { 'code-low': '写代码，小改动和一般改动', 'code-high': '写代码，难的改动', review: '审查代码' }
export async function readModels() {
  const [cfg, exhausted, quota, bots, set, byDefault] = await Promise.all([json(join(TEAM, 'models.json')), json(join(TEAM, 'state/exhausted.json')), limits(), readBots(), saved(), fallback()])
  const pools = {}, state = (p) => (p ? (pools[p] ??= poolState(p, exhausted, quota)) : null)
  const option = (label) => { const c = cfg.candidates?.[label]; return c && !c.deprecated ? { label, pool: c.pool, acct: poolOf(agentOf(c), c.model), strong: /-high$/.test(c.model ?? ''), ...describe(agentOf(c), c.model) } : null }
  // 每个连得上的账号能选哪些型号。
  const options = Object.keys(cfg.candidates ?? {}).map(option).filter((o) => o && USABLE.includes(o.agent) && o.id && !RETIRED.test(o.id) && quota[o.acct]?.length)
  const byBot = {}
  for (const b of bots) {
    const conf = settingOf(b.id, set), agent = conf?.agent ?? b.agent, id = conf?.model ?? (/^opencode/.test(agent) ? byDefault : null)
    const now = { ...describe(agent, id), effort: conf?.effort ?? null, unset: !conf?.model, known: !!conf }, pool = poolOf(agent, id)
    state(pool)
    const own = cfg.roles?.[b.name]?.backups, chain = (own ?? cfg.chains?.[cfg.roles?.[b.name]?.chain] ?? []).map(option).filter((o) => o && (o.acct ?? o.pool) !== pool)
    chain.forEach((o) => state(o.pool))
    byBot[b.name] = { ...now, pool, backups: chain, custom: !!own }
  }
  const chains = Object.entries(TITLES).map(([k, title]) => ({ title, list: (cfg.chains?.[k] ?? []).map(option).filter(Boolean) })).filter((c) => c.list.length)
  for (const c of chains) { c.list.forEach((o) => state(o.pool)); c.now = c.list.find((o) => !state(o.pool).off)?.label ?? null }
  return { bots: byBot, chains, pools, options }
}

/** 聊天里可以临时换模型，只影响那一个聊天。这里找每个 bot 最近一个聊天实际用的，和默认不同才记在 live 里。 */
export async function withLive(models, agents) {
  const latest = {}
  for (const a of agents) if (a.kind === 'chat' && models.bots[a.workspace] && /^[\w-]+$/.test(a.orcaSessionId ?? '') && !(latest[a.workspace]?.updatedAt >= (a.updatedAt ?? 0))) latest[a.workspace] = a
  const ids = Object.values(latest).map((a) => a.orcaSessionId).sort()
  if (!ids.length) return models
  const [rows, exhausted, quota] = await Promise.all([
    cached(`live:${ids}`, 2500, () => sql(join(DATA, 'agent-session-domain.db'), `select session_id id, json_extract(record_json,'$.provider') agent, json_extract(record_json,'$.options.model') model, json_extract(record_json,'$.options.effort') effort from agent_session_records where session_id in (${ids.map((i) => `'${i}'`)})`)),
    json(join(TEAM, 'state/exhausted.json')), limits()])
  const bots = { ...models.bots }, pools = { ...models.pools }
  for (const [name, a] of Object.entries(latest)) {
    const r = rows.find((x) => x.id === a.orcaSessionId), was = bots[name]
    if (!r?.model) continue
    const o = { ...describe(r.agent, r.model), effort: r.effort ?? null, pool: poolOf(r.agent, r.model) }
    if (o.name === was.name && o.cli === was.cli) continue
    if (o.pool) pools[o.pool] ??= poolState(o.pool, exhausted, quota)
    bots[name] = { ...was, live: o }
  }
  return { ...models, bots, pools }
}

async function editConfig(change) {
  const f = join(TEAM, 'models.json'), text = await readFile(f, 'utf8'), cfg = JSON.parse(text)
  if (change(cfg) === false) return
  await writeFile(`${f}.new`, JSON.stringify(cfg, null, 1) + (text.endsWith('\n') ? '\n' : '')); await rename(`${f}.new`, f)
}
const bad = (text) => { throw Object.assign(new Error(text), { code: 'invalid_params' }) }

/** 主人在面板上定这个 bot 的备用顺序。labels 为 null 时恢复成岗位默认的顺序。 */
export async function saveBackups({ name, labels } = {}) {
  const bot = (await readBots()).find((b) => b.name === name), m = await readModels(), now = m.bots[name]
  if (!bot || !now) bad('没有这个 bot')
  if (labels !== null) {
    if (!Array.isArray(labels)) bad('备用名单不对')
    const list = labels.map((l) => m.options.find((o) => o.label === l) ?? now.backups.find((o) => o.label === l) ?? bad('这个模型现在不能用'))
    const accts = [now.pool, ...list.map((o) => o.acct)]
    if (new Set(accts).size !== accts.length) bad('同一个账号的额度是一起用完的，只能放一个')
  }
  await editConfig((cfg) => {
    cfg.roles ??= {}
    const r = cfg.roles[name] ??= { bot: bot.id, pool: now.pool, chain: 'dispatch' }
    if (labels === null) delete r.backups; else r.backups = labels
  })
  return { name, count: labels?.length ?? null, soul: await syncSoul(bot) }
}

/** 换默认模型时能选的：Orca 列得出的用 Orca 的，OpenCode 列不出，用团队配置里的。只给有额度信息的账号。 */
export async function choices() {
  const { options } = await readModels(), accts = new Set(options.map((o) => o.acct))
  const lists = await Promise.all(['claude', 'antigravity', 'codex'].map(async (agent) => {
    const r = await cached(`can:${agent}`, 6e5, () => orca('agent', 'models', '--agent', agent)).catch(() => null)
    return (r?.models ?? []).filter((m) => !RETIRED.test(m.id) && !/orchestrator/.test(m.id) && (agent !== 'claude' || /^claude-/.test(m.id))).map((m) => ({ ...describe(agent, m.id), acct: poolOf(agent, m.id), efforts: (m.efforts ?? []).map((e) => e.value) }))
  }))
  const team = options.filter((o) => o.agent === 'opencode2').map((o) => ({ ...describe(o.agent, o.id), acct: o.acct, efforts: [] }))
  return [...lists.flat(), ...team].filter((o) => accts.has(o.acct))
}

/** 主人在面板上给 bot 换成备用顺序里的一个。 */
export async function switchBot({ name, label } = {}) {
  const bot = (await readBots()).find((b) => b.name === name), m = await readModels(), o = m.bots[name]?.backups.find((x) => x.label === label)
  if (!bot || !o) bad('这个 bot 没有这个备用模型')
  if (!USABLE.includes(o.agent)) bad(`${o.cli} 不能直接给 bot 用`)
  const [, id, effort] = o.agent === 'antigravity' ? o.id.match(/^(.*?)(?:-(low|medium|high))?$/) : [null, o.id]
  return setDefault(bot, m, { ...o, id, effort: effort ?? null, acct: o.acct ?? o.pool })
}
/** 主人在面板上换成任意一个能选的模型。 */
export async function pickModel({ name, agent, id, effort } = {}) {
  const bot = (await readBots()).find((b) => b.name === name), m = await readModels(), o = (await choices()).find((x) => x.agent === agent && x.id === id)
  if (!bot || !m.bots[name]) bad('没有这个 bot')
  if (!o) bad('这个模型现在不能选')
  if (effort && !o.efforts.includes(effort)) bad('这个模型没有这个思考强度')
  return setDefault(bot, m, { ...o, pool: o.acct, effort: effort || null })
}
async function setDefault(bot, m, o) {
  const { name } = bot, was = m.bots[name]
  await orca('bot', 'set', '--bot', name, '--agent', o.agent, '--model', o.id, '--effort', o.effort ?? 'default')
  forget('saved'); justSet.set(bot.id, { agent: o.agent, model: o.id, effort: o.effort, at: Date.now() })
  // 派活脚本按这里判断 bot 的额度，要跟着改。换下来的模型顶到备用里的空位，之后还能换回来。
  const same = m.options.filter((x) => x.acct === was.pool && x.name === was.name), old = (same.find((x) => x.strong === (was.effort === 'high')) ?? same[0])?.label
  const spot = was.pool === o.acct ? null : was.backups.find((x) => (x.acct ?? x.pool) === o.acct)
  await editConfig((cfg) => {
    const r = cfg.roles?.[name]
    if (!r) return false
    r.pool = o.pool
    const back = (cfg.chains?.[r.chain] ?? []).some((l) => cfg.candidates[l]?.pool === was.pool)
    if (spot && (r.backups || (old && !back))) r.backups = was.backups.map((x) => (x === spot ? old : x.label)).filter(Boolean)
  })
  return { name, model: o.name, soul: await syncSoul(bot) }
}

/* ---------- SOUL.md ---------- */
/** SOUL.md 里“运行在：…；备用链：…”这一句，换成现在的设置。后面接着写的规矩原样保留。 */
export function soulText(text, m) {
  const line = `运行在：${m.agent} · ${m.name}${m.effort ? `（${m.effort}）` : ''}；备用链：${m.backups.map((o) => `${o.name}${o.strong ? '（high）' : ''}（\`${o.label}\`）`).join(' → ') || '没有'}`
  return text.replace(/^运行在[:：].*?(?:；备用链[:：].*?)?(?=[。；]|$)/m, () => line)
}
/** 同步 bot 自己的 SOUL.md 和团队里给顶替模型看的那份。只动那一句，改之前留一份原样的。 */
export async function syncSoul(bot) {
  try {
    const m = (await readModels()).bots[bot.name]
    if (!m?.known) return 'failed' // 没读到设置就不写，免得写错
    const souls = join(TEAM, 'souls'), kept = join(TEAM, 'backups/panel-soul')
    const team = (await readdir(souls).catch(() => [])).filter((f) => f.endsWith(`-${bot.name}.md`)).map((f) => [join(souls, f), `souls-${f}`])
    let found = false
    for (const [f, copy] of [[join(BOT_DIR, bot.dir, 'SOUL.md'), `${bot.dir}-SOUL.md`], ...team]) {
      const text = await readFile(f, 'utf8').catch(() => null)
      if (text === null || !/^运行在[:：]/m.test(text)) continue
      found = true
      const next = soulText(text, m)
      if (next === text) continue
      await mkdir(kept, { recursive: true }); await writeFile(join(kept, copy), text)
      await writeFile(`${f}.new`, next); await rename(`${f}.new`, f)
    }
    return found ? 'ok' : 'none'
  } catch { return 'failed' }
}
