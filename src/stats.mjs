// 用量和质量统计，只算专案会话（卡片记录里有的）。
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { modelName, reasonOf } from './board.mjs'

const POOL = { opencode: 'DeepSeek', 'gemini-helium': 'Gemini', 'claude-sonnet': 'Claude' }
const sum = (u) => (u.in ?? 0) + (u.cached ?? 0) + (u.out ?? 0)
const key = (d) => `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

export function stats(raw, exhausted, models, now = Date.now()) {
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
  const pick = (chain) => (models.chains?.[chain] ?? []).map((l) => ({ l, p: models.candidates?.[l]?.pool })).find(({ p }) => (exhausted[p]?.until ?? 0) * 1000 <= now)
  const nice = (x) => (x ? modelName(x.l) : null)
  return { drops: Object.entries(drops).map(([why, n]) => ({ why, n })).sort((a, b) => b.n - a.n), days, tokens, cards, fixed, models: Object.values(by).sort((a, b) => b.tokens - a.tokens), pools, next: [['小改动和一般改动', nice(pick('code-low'))], ['难的改动', nice(pick('code-high'))]] }
}

export async function readStats(team, raw) {
  const read = async (f) => { try { return JSON.parse(await readFile(join(team, f), 'utf8')) } catch { return {} } }
  return stats(raw, await read('state/exhausted.json'), await read('models.json'))
}
