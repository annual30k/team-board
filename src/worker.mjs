import { act, setNotify, undo } from './actions.mjs'
import { readBoard, readDetail, readFast, readRaw, readShot, roster } from './board.mjs'
import { changed, patch } from './files.mjs'
import { folders, readFlow, saveFlow, limits } from './flow.mjs'
import { joinTeam, leaveTeam, linkCommand, tidy } from './join.mjs'
import { readMemo, saveMemo } from './memo.mjs'
import { choices, pickModel, readBots, readFace, readModels, saveBackups, switchBot } from './models.mjs'
import { arrange, saveOrder } from './order.mjs'
import * as preview from './preview.mjs'
import { ID, TEAM, py } from './sh.mjs'
import { setupBots, setupExport, setupFind, setupImport, setupRun, setupState, setupStatus } from './setup.mjs'
import { readStats } from './stats.mjs'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'

const bad = (m) => Object.assign(new Error(m), { code: 'invalid_params' })
async function card(id) {
  if (!ID.test(id ?? '')) throw bad('卡号不对')
  const s = (await readRaw()).find((x) => x.id === id)
  if (!s) throw bad('找不到这张卡')
  return s
}

export default function activate(orcaApi) {
  // Orca 只收标准 JSON，混进一个 undefined 整份都会被退回、面板打不开，所以出去前统一整理一遍
  const on = (name, fn) => orcaApi.panels.handle(name, async (input) => JSON.parse(JSON.stringify((await fn(input ?? {})) ?? null)))
  linkCommand()
  let reading = null // 几个面板同时开着，也只读一次
  // 顺序最后才套上：刚拖完就读，不会拿到旧顺序
  on('board.get', async () => { await linkCommand(); await tidy(); const b = await (reading ??= readBoard().finally(() => (reading = null))); return { ...b, bots: await arrange(b.bots), setup: await setupState() } })
  // 刚打开时先给卡片，几毫秒就有；bot 状态和额度要问 Orca，随后由 board.get 补上
  on('board.fast', async () => { const b = await readFast(); return { ...b, bots: await arrange(b.bots), setup: await setupState() } })
  on('memo.get', () => readMemo())
  on('memo.save', (input) => saveMemo(input))
  on('setup.status', setupStatus)
  on('setup.bots', setupBots)
  on('setup.run', setupRun)
  on('setup.export', setupExport)
  on('setup.find', setupFind)
  on('setup.import', setupImport)
  on('bots.order', (input) => saveOrder(input))
  on('card.detail', ({ id }) => readDetail(id))
  on('card.patch', async ({ id, file }) => patch(await card(id), String(file)))
  on('card.shot', ({ id, name }) => readShot(id, name))
  on('card.act', act)
  on('card.undo', undo)
  on('stats.get', async () => readStats(TEAM, await readRaw()))
  on('notify.set', setNotify)
  on('bot.face', ({ name }) => readFace(String(name)))
  // 换了模型，窗口可能不一样大，压缩的设置跟着重算。算不成不影响换模型，下次打开“流程分工”会再算。
  const caps = async (input) => limits(input, (await readModels()).bots), then = (fn) => async (input) => { const r = await fn(input); await caps().catch(() => null); return r }
  on('bot.model', then(switchBot))
  on('bot.choices', choices)
  on('bot.pick', then(pickModel))
  on('bot.backups', saveBackups)
  const people = async () => roster(await readBots())
  on('bot.join', joinTeam)
  on('bot.leave', leaveTeam)
  on('flow.get', async () => { const bots = await people(); return { ...(await readFlow(bots)), limits: await caps(), bots: bots.map(({ id, name }) => ({ id, name })), folders: await folders(await readRaw()) } })
  on('limits.save', caps)
  on('flow.save', async (input) => saveFlow(input, await people()))
  on('pool.clear', async ({ pool }) => {
    if (!['opencode', 'gemini-helium', 'claude-sonnet'].includes(pool)) throw bad('不认识的模型')
    const r = await py([join(TEAM, 'bin/modelrouter.py'), 'clear', pool])
    if (!r.ok) throw new Error(r.err.slice(0, 200))
    return { ok: true }
  })
  on('preview.start', async ({ id }) => {
    const s = await card(id)
    return preview.start(s, await changed(s), await readFile(join(TEAM, 'tasks', `${s.id}.md`), 'utf8').catch(() => ''))
  })
  on('preview.stop', async ({ id }) => preview.stop((await card(id)).id))
  on('preview.show', ({ url }) => preview.show(String(url)))
}
