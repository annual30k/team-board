// 流程分工：哪一步由哪个 bot 负责、多加哪些检查。存在 flow.json，流程脚本开卡时读。
import { readFile, rename, rm, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { TEAM, cached, run } from './sh.mjs'

export const CREW = { 写代码: '全栈哥', 审查: '找茬姬', 审外观: 'UI姐', 验收: '汪参谋' }
const TAKEN = [...Object.keys(CREW), '定范围', '开发', '修复', '强模型修复', '你批准', '代码审查', '设计', '没通过', '卡住', '取消', '通知']
const FILE = (team) => join(team, 'flow.json')
const bad = (text) => { throw Object.assign(new Error(text), { code: 'invalid_params' }) }

/** 某张卡或当前设置里，这一步是谁。没记分工的旧卡用默认。 */
export function crew(flow, step, coder) {
  if ((step === '定范围' || step === '写代码') && coder) return coder
  const key = step === '定范围' ? '写代码' : step
  return flow?.steps?.[key] ?? flow?.extra?.find((x) => x.step === step) ?? { name: CREW[key] ?? (step === '你批准' ? '你' : null) }
}

/** 当前设置。bot 改过名就用新名字；已经删掉的标出来，让主人重选。 */
export async function readFlow(bots, team = TEAM) {
  let o = null
  try { o = JSON.parse(await readFile(FILE(team), 'utf8')) } catch { /* 没设过 */ }
  const fix = (x) => { const b = bots.find((y) => (x.bot ? y.id === x.bot : y.name === x.name)); return { ...x, bot: b?.id ?? x.bot ?? null, name: b?.name ?? x.name, ask: x.ask ?? '', gone: !b } }
  return {
    custom: !!o, steps: Object.fromEntries(Object.entries(CREW).map(([k, name]) => [k, fix(o?.steps?.[k] ?? { name })])),
    files: (o?.files ?? []).map(fix), extra: (o?.extra ?? []).map(fix)
  }
}

/** 每个 bot 在流程里管什么，显示在头像下面。 */
export function duties(flow) {
  const out = {}, add = (x, text) => (out[x.name] ??= []).push(text)
  for (const [k, x] of Object.entries(flow.steps)) add(x, k)
  for (const x of flow.files) add(x, `写 ${x.path} 的代码`)
  for (const x of flow.extra) add(x, x.step)
  return out
}

/** 按目录分人时给点选的目录：做过的专案里最外层的文件夹。 */
export const folders = (raw) => cached('folders', 6e5, async () => {
  const all = await Promise.all([...new Set(raw.map((s) => s.project).filter(Boolean))].map(async (p) => (await run('git', ['-c', 'core.quotepath=false', '-C', p, 'ls-tree', '-d', '--name-only', 'HEAD'])).out.split('\n')))
  return [...new Set(all.flat().map((x) => x.trim()).filter((x) => x && !x.startsWith('.')))].sort()
})

/** 主人在面板上保存。flow 为 null 时恢复默认。 */
export async function saveFlow({ flow } = {}, bots, team = TEAM) {
  if (flow === null) { await rm(FILE(team), { force: true }); return { custom: false } }
  const who = (x) => { const b = bots.find((y) => y.id === x?.bot); return b ? { bot: b.id, name: b.name, ask: String(x.ask ?? '').trim().slice(0, 500) } : bad(`${x?.name ?? '有一步'}已经不在了，请重新选人`) }
  const steps = Object.fromEntries(Object.keys(CREW).map((k) => [k, who(flow?.steps?.[k])]))
  const files = (flow.files ?? []).map((x) => {
    const path = String(x.path ?? '').trim().replace(/^\.?\/+|\/+$/g, '')
    if (!path || path.split('/').includes('..') || /[*?\n]/.test(path)) bad('目录要写成 admin-web 或 backend/src 这样')
    return { path, ...who(x) }
  })
  if (new Set(files.map((x) => x.path)).size !== files.length) bad('这个目录已经分过人了')
  const extra = (flow.extra ?? []).map((x) => {
    const step = String(x.step ?? '').trim()
    if (!/^[\p{L}\p{N}]{1,6}$/u.test(step)) bad('步骤名字用 1 到 6 个字，不带标点')
    if (TAKEN.includes(step)) bad(`“${step}”是流程自带的，换个名字`)
    const y = who(x)
    if (!y.ask) bad('写一句要检查什么')
    return { step, where: x.where === '聊天' ? '聊天' : '专案', ...y }
  })
  if (new Set(extra.map((x) => x.step)).size !== extra.length) bad('已经有同名的步骤了')
  if (files.length > 10 || extra.length > 5) bad('太多了：目录最多 10 条，步骤最多加 5 步')
  await writeFile(`${FILE(team)}.new`, JSON.stringify({ steps, files, extra }, null, 1) + '\n'); await rename(`${FILE(team)}.new`, FILE(team))
  return { custom: true }
}
