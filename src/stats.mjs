// 用量和质量统计。质量只看专案会话（卡片记录里有的）；最近 7 天的用量另外加上 bot 自己的聊天。
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { modelName, reasonOf } from './board.mjs'
import { botCalls } from './botuse.mjs'

const POOL = { opencode: 'DeepSeek', 'gemini-helium': 'Gemini', 'claude-sonnet': 'Claude' }
const sum = (u) => (u.in ?? 0) + (u.cached ?? 0) + (u.out ?? 0)
const key = (d) => `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

export function stats(raw, exhausted, now = Date.now()) {
  const days = Array.from({ length: 7 }, (_, i) => ({ day: key(new Date(now - (6 - i) * 864e5)), tokens: 0, cards: 0 }))
  const by = {}
  const m = (n) => (by[n] ??= { name: n, tokens: 0, dev: 0, first: 0, reviews: 0, rejects: 0 })
  let cards = 0, tokens = 0, fixed = 0
  for (const s of raw) {
    const start = s.history?.[0]?.[0]?.slice(0, 5)
    for (const u of s.usage ?? []) {
      m(modelName(u.model)).tokens += sum(u); tokens += sum(u)
      const d = days.find((x) => x.day === (u.at ? key(new Date(u.at * 1000)) : start)); if (d) d.tokens += sum(u)
    }
    if (!s.usage?.length) continue
    cards++
    const d = days.find((x) => x.day === start); if (d) d.cards++
    const texts = (s.history ?? []).map((h) => h[1])
    const dev = s.usage.find((u) => u.phase === '开发')
    const finished = texts.some((t) => t.startsWith('没通过：') || t === '全部通过' || t.startsWith('脚本验收通过'))
    if (dev && finished) {
      const x = m(modelName(dev.model)); x.dev++
      if (texts.some((t) => t.startsWith('没通过：'))) fixed++; else x.first++
    }
    let who = null
    for (const t of texts) {
      const r = t.match(/^审查：([\w.-]+)$/)
      if (r) { who = modelName(r[1]); m(who).reviews++ }
      if (who && /^没通过：代码审查打回/.test(t)) m(who).rejects++
    }
  }
  // 最近 30 天取消的卡，按原因归类。
  const drops = {}
  for (const s of raw) if (s.status === '已取消' && now - (s.updated ?? 0) * 1000 < 30 * 864e5) { const w = reasonOf(s)?.split('，')[0] ?? '没写原因'; drops[w] = (drops[w] ?? 0) + 1 }
  const pools = Object.entries(POOL).map(([pool, name]) => {
    const e = exhausted[pool], until = (e?.until ?? 0) * 1000
    return { pool, name, off: until > now, until, reason: /network/.test(e?.reason ?? '') ? '网络连不上' : '额度用完' }
  })
  return { drops: Object.entries(drops).map(([why, n]) => ({ why, n })).sort((a, b) => b.n - a.n), days, tokens, cards, fixed, models: Object.values(by).sort((a, b) => b.tokens - a.tokens), pools }
}

/** 最近 7 天：专案和 bot 聊天合在一起，按天、按模型、按 bot 各算一遍。calls 是 null 表示 bot 那部分读不到。 */
export function week(raw, calls, days, now = Date.now()) {
  const inside = new Map(days.map((d) => [d.day, { ...d, card: d.tokens, bot: 0 }])), models = {}, bots = {}
  const m = (n) => (models[n] ??= { name: n, tokens: 0, card: 0, bot: 0 })
  for (const s of raw) for (const u of s.usage ?? []) {
    if (!inside.has(u.at ? key(new Date(u.at * 1000)) : s.history?.[0]?.[0]?.slice(0, 5))) continue
    const x = m(modelName(u.model)); x.card += sum(u); x.tokens += sum(u)
  }
  for (const c of calls ?? []) {
    const d = inside.get(key(new Date(c.at))), name = modelName(c.model)
    if (!d || c.at > now) continue
    d.bot += c.tokens; d.tokens += c.tokens
    const x = m(name); x.bot += c.tokens; x.tokens += c.tokens
    const b = (bots[c.bot] ??= { name: c.bot, tokens: 0, calls: 0, models: [] }); b.tokens += c.tokens; b.calls++; if (!b.models.includes(name)) b.models.push(name)
  }
  const top = (o) => Object.values(o).filter((x) => x.tokens > 0).sort((a, b) => b.tokens - a.tokens), list = [...inside.values()]
  return { days: list, card: list.reduce((n, d) => n + d.card, 0), bot: list.reduce((n, d) => n + d.bot, 0), models: top(models), bots: top(bots), missing: calls === null }
}

export async function readStats(team, raw) {
  const read = async (f) => { try { return JSON.parse(await readFile(join(team, f), 'utf8')) } catch { return {} } }
  const s = stats(raw, await read('state/exhausted.json'))
  return { ...s, week: week(raw, await botCalls().catch(() => null), s.days) }
}
