// 面板自己要记住的两件事：上次看到每张卡是什么状态、还没发出去的意见。
import { readFile, rename, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { ID, TEAM } from './sh.mjs'

const FILE = (team) => join(team, 'state/panel-memo.json')
const bad = () => { throw Object.assign(new Error('内容不对，没有保存'), { code: 'invalid_params' }) }
const isMap = (x) => !!x && typeof x === 'object' && !Array.isArray(x)
let last = Promise.resolve()

export async function readMemo(team = TEAM) {
  let m = null
  try { m = JSON.parse(await readFile(FILE(team), 'utf8')) } catch { /* 没存过 */ }
  return { seen: isMap(m?.seen) && isMap(m.seen.cards) ? m.seen : null, notes: isMap(m?.notes) ? m.notes : {} }
}

/** seen 整份换；notes 按卡换，空的就删掉。排队写，不会互相盖掉。 */
export function saveMemo({ seen, notes } = {}, team = TEAM) {
  if (seen !== undefined && !(isMap(seen) && isMap(seen.cards) && Number.isFinite(seen.at))) bad()
  if (notes !== undefined && !(isMap(notes) && Object.entries(notes).every(([id, l]) => ID.test(id) && Array.isArray(l) && l.length <= 50 && l.every((x) => typeof x?.text === 'string')))) bad()
  if (JSON.stringify({ seen, notes }).length > 2e5) bad()
  const job = last.then(async () => {
    const m = await readMemo(team)
    if (seen) m.seen = { at: seen.at, cards: seen.cards }
    for (const [id, l] of Object.entries(notes ?? {})) l.length ? (m.notes[id] = l) : delete m.notes[id]
    await writeFile(`${FILE(team)}.new`, JSON.stringify(m) + '\n'); await rename(`${FILE(team)}.new`, FILE(team))
    return { ok: true }
  })
  last = job.catch(() => {})
  return job
}
