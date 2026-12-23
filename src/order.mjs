// 头像的排列顺序：主人在面板上拖出来的，按 bot 的 id 记，改名也不会乱。
import { readFile, rename, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { TEAM } from './sh.mjs'

const FILE = (team) => join(team, 'state/bot-order.json')

/** 排过的按排的来，没排过的（比如新建的 bot）按原来的顺序跟在后面。 */
export async function arrange(bots, team = TEAM) {
  let ids = []
  try { ids = JSON.parse(await readFile(FILE(team), 'utf8')) } catch { /* 没排过 */ }
  if (!Array.isArray(ids)) return bots
  const at = (b) => { const i = ids.indexOf(b.id); return i < 0 ? ids.length : i }
  return [...bots].sort((a, b) => at(a) - at(b))
}

export async function saveOrder({ ids } = {}, team = TEAM) {
  if (!Array.isArray(ids) || !ids.length || ids.length > 200 || ids.some((x) => typeof x !== 'string' || !x) || new Set(ids).size !== ids.length) throw Object.assign(new Error('顺序不对，没有保存'), { code: 'invalid_params' })
  await writeFile(`${FILE(team)}.new`, JSON.stringify(ids) + '\n'); await rename(`${FILE(team)}.new`, FILE(team))
  return { ids }
}
