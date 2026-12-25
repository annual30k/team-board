// 把卡片状态和 bot 状态整理成面板要的数据。只读，不改任何文件，不调用模型。
import { existsSync } from 'node:fs'
import { readFile, readdir } from 'node:fs/promises'
import { homedir } from 'node:os'
import { basename, join } from 'node:path'
import { jobView, notifyOn } from './actions.mjs'
import { addFiles } from './files.mjs'
import { crew, duties, readFlow } from './flow.mjs'
import { actions } from './live.mjs'
import { readBots, readModels, withLive } from './models.mjs'
import { choose, config, current, sweep } from './preview.mjs'
import { ID, TEAM, cached, cut, orca, picture, whole } from './sh.mjs'

export const BOTS = [
  { id: null, name: 'Alex管家', role: '接需求、找你批准', img: 'alex' },
  { id: null, name: '汪参谋', role: '拆大需求、验收', img: 'pm' },
  { id: null, name: 'UI姐', role: '审页面外观', img: 'design' },
  { id: null, name: '运维叔', role: '发布上线', img: 'ops' },
  { id: null, name: '文案姐', role: '宣传文案', img: 'copy' },
  { id: null, name: '摄影师', role: '图片和视频素材', img: 'photo' },
  { id: null, name: '全栈哥', role: '写代码、排查问题', img: 'builder' },
  { id: null, name: '找茬姬', role: '审查代码', img: 'reviewer' }
]
const RUNNING = ['开卡中', '开发中', '审查中']
const CLOSED = ['已合并', '已取消']
const ORDER = ['卡住', '待批准', '待验收', '设计审查', '审查中', '开发中', '开卡中', '待做']
/** 这几种状态时，卡在某个 bot 手上。在专案里做的步骤，按“流程分工”算在负责的 bot 头上。 */
const HELD = ['开卡中', '开发中', '审查中', '设计审查', '待验收']
const holds = (c) => (HELD.includes(c.status) ? c.people[c.now]?.who : null)

/** 历史记录里的话整理成人能看懂的一句。 */
export function plain(text) {
  const t = String(text ?? '')
  if (t.startsWith('没通过：')) return cut(t.replace(/^没通过：/, '没通过：').split(/命令：|输出末尾：/)[0], 70)
  if (/^[^：]{1,6}：(oc-|gemini-|claude-)/.test(t)) return cut(t.replace(/oc-deepseek[\w.-]*/, 'DeepSeek').replace(/gemini-helium[\w.-]*/, 'Gemini').replace(/claude-sonnet[\w.-]*/, 'Claude'), 70)
  return cut(t.replace(/worktree 已建，基线 (\S+).*/, '已建好独立工作区（从 $1 开始）'), 90)
}

/** 卡走过的步骤和当前位置。百分比按步骤算，不是按时间估的。 */
export function progress(s, ui) {
  const more = (where) => (s.flow?.extra ?? []).filter((x) => x.where === where).map((x) => x.step)
  const steps = [...(s.ask ? ['定范围'] : []), '写代码', '审查', ...more('专案'), ...(ui ? ['审外观'] : []), ...more('聊天'), ...(s.need || s.status === '待验收' ? ['验收'] : []), '你批准']
  const hist = (s.history ?? []).map((h) => h[1])
  const at = { 开卡中: '定范围', 开发中: '写代码', 审查中: '审查', 设计审查: '审外观', 待验收: '验收', 待批准: '你批准' }[s.status]
  let now
  if (s.status === '已合并') now = steps.length
  else if (s.status === '待做') now = s.ask && s.scoped ? 1 : 0
  else if (steps.includes(s.step)) now = steps.indexOf(s.step)
  else if (at) now = Math.max(0, steps.indexOf(at))
  else {
    // 卡住或取消：停在最后走到的那一步。
    const last = [...hist].reverse().find((t) => /审设计|UI姐|^审查：|^(开发|修复|强模型修复)：|^定范围：|待验收|全部通过/.test(t)) ?? ''
    const name = /全部通过/.test(last) ? '你批准' : /待验收/.test(last) ? '验收' : /审设计|UI姐/.test(last) ? '审外观' : /^审查：/.test(last) ? '审查' : /^定范围/.test(last) ? '定范围' : '写代码'
    now = Math.max(0, steps.indexOf(name))
  }
  const half = now < steps.length && s.status !== '待做' ? 0.5 : 0
  return { steps, now, percent: Math.round(((now + half) / steps.length) * 100) }
}

const MODELS = [[/deepseek/i, 'DeepSeek'], [/gemini/i, 'Gemini'], [/claude|sonnet|opus/i, 'Claude']]
export const modelName = (label) => MODELS.find(([re]) => re.test(label ?? ''))?.[1] ?? label ?? null
const PHASE = { 定范围: ['定范围'], 写代码: ['开发', '修复', '强模型修复'], 审查: ['审查'] }
const phasesOf = (s, step) => PHASE[step] ?? (s.flow?.extra?.some((x) => x.step === step && x.where === '专案') ? [step] : null)

const imgOf = (name) => BOTS.find((b) => b.name === name)?.img ?? null
/** 每一步谁负责。写代码和审查是专案里的一次性会话，另外带上实际用的模型。 */
export function people(s, p) {
  return p.steps.map((step, i) => {
    const state = i < p.now ? 'done' : i > p.now || s.status === '待做' ? 'todo' : 'now'
    const phases = phasesOf(s, step), who = crew(s.flow, step, s.coder).name
    if (!phases) {
      return { step, who, img: imgOf(who), session: false, state, secs: 0, tokens: 0 }
    }
    const used = (s.usage ?? []).filter((u) => phases.includes(u.phase))
    // 正在跑的那次还没有用量，从记录里找。
    const started = (s.history ?? []).map((h) => h[1].match(/^([^：]{1,6})：([\w.-]+)/)).filter((m) => m && phases.includes(m[1])).map((m) => m[2])
    const names = [...new Set([...used.map((u) => u.model), ...started].map(modelName))]
    return {
      step, who, model: names.join('、') || null, img: imgOf(who), session: true, state,
      secs: used.reduce((n, u) => n + (u.secs ?? 0), 0), tokens: used.reduce((n, u) => n + (u.in ?? 0) + (u.cached ?? 0) + (u.out ?? 0), 0)
    }
  })
}

/** 取消的原因。没写的、面板自动填的，都算没写。 */
export function reasonOf(s) {
  const t = [...(s.history ?? [])].reverse().find((h) => h[1].startsWith('取消：'))?.[1].slice(3).trim()
  return !t || /^(未写原因|主人在进度面板(取消|丢弃))$/.test(t) ? null : cut(t, 80)
}

const alive = (pid) => { try { process.kill(pid, 0); return true } catch (e) { return e.code === 'EPERM' } }

export function cardView(s, md, now = Date.now()) {
  const ui = /^界面改动:\s*有/m.test(md ?? '') || (!s.flow && (s.history ?? []).some((h) => /UI姐/.test(h[1])))
  const stopped = RUNNING.includes(s.status) && !!s.pid && !alive(s.pid)
  const problem = s.status === '卡住' ? cut(([...(s.history ?? [])].reverse().find((h) => h[1].startsWith('卡住：'))?.[1] ?? s.last_problem ?? '').replace(/^卡住：/, ''), 160) : ''
  const last = s.history?.at(-1)?.[1]
  const why = s.status === '已取消' ? reasonOf(s) : null
  const p = progress(s, ui)
  return {
    id: s.id, title: s.title, status: s.status, need: s.need ?? null, after: s.after ?? null,
    project: String(s.project ?? '').split(/[\\/]/).pop(), since: (s.since ?? 0) * 1000, updated: (s.updated ?? s.since ?? 0) * 1000,
    live: RUNNING.includes(s.status) && !stopped, stopped, fixes: s.fixes ?? 0, problem, why, talk: !!s.live,
    tokens: (s.usage ?? []).reduce((n, u) => n + (u.in ?? 0) + (u.cached ?? 0) + (u.out ?? 0), 0),
    ...p, people: people(s, p),
    last: plain(last), history: (s.history ?? []).map(([t, x]) => ({ t: t.slice(6, 11), day: t.slice(0, 5), at: whenOf(t, (s.updated ?? s.since ?? Date.now() / 1000) * 1000), x: plain(x) }))
  }
}

/** 记录里只有月日和时间，年份按卡最后更新的时间补；跨年的往前退一年。 */
export function whenOf(t, ref) {
  const [, m, d, h, i, s] = t.match(/^(\d+)-(\d+) (\d+):(\d+)(?::(\d+))?/) ?? []
  if (!m) return ref
  const at = (y) => new Date(y, m - 1, +d, +h, +i, +(s ?? 0)).getTime(), y = new Date(ref).getFullYear()
  return at(y) > ref + 864e5 ? at(y - 1) : at(y)
}
const textOf = (f) => readFile(f, 'utf8').then((t) => t.replaceAll('\r\n', '\n')).catch(() => '')
const mdOf = (team, id) => textOf(join(team, 'tasks', `${id}.md`))

/** 所有卡的原始状态。正在写入的半个文件跳过，下次刷新再读。 */
export async function readRaw(team = TEAM) {
  const dir = join(team, 'state/cards')
  const files = (await readdir(dir).catch(() => [])).filter((f) => ID.test(f.slice(0, -5)) && f.endsWith('.json'))
  const all = await Promise.all(files.map(async (f) => { try { return JSON.parse(await readFile(join(dir, f), 'utf8')) } catch { return null } }))
  return all.filter(Boolean)
}
export async function readCards(team = TEAM, raw) {
  return Promise.all((raw ?? (await readRaw(team))).map(async (s) => cardView(s, await mdOf(team, s.id))))
}

/** 正在聊的那件事：转交消息取主题，普通聊天取第一句。 */
export function topic(asked) {
  const t = String(asked ?? '')
  const m = t.match(/Subject:\s*(.+?)(?:\n|$)/)
  return cut((m ? m[1] : t).replace(/^D-\d{8}-\d+\s*/, ''), 46)
}

/** 面板认识的 8 个在前，后来新建的 bot 自动排在后面。 */
export const roster = (found) => [...BOTS.map((b) => ({ ...b, id: found.find((x) => x.name === b.name)?.id ?? b.id })), ...found.filter((b) => !BOTS.some((x) => x.id === b.id || x.name === b.name)).map((b) => ({ id: b.id, name: b.name, role: b.duty ?? '还没加入团队', img: null, face: true, extra: true, joined: !!b.duty }))]

export function botViews(agents, asked, cards, bots = BOTS, duty = {}) {
  return bots.map((b) => {
    const mine = agents.filter((a) => a.workspace === b.name).sort((x, y) => (y.updatedAt ?? 0) - (x.updatedAt ?? 0))
    const busy = mine.filter((a) => a.state && a.state !== 'done' && a.state !== 'idle')
    const waits = busy.find((a) => /block|wait|permission|input/i.test(a.state))
    const own = cards.filter((c) => holds(c) === b.name && !c.stopped), card = own[0], inFlow = own.some((c) => c.live)
    const approve = b.name === 'Alex管家' ? cards.filter((c) => c.status === '待批准').length : 0
    const state = waits ? 'waiting' : busy.length || inFlow ? 'working' : card || approve ? 'queued' : 'idle'
    const doing = inFlow && !waits ? `${card.title}${own.length > 1 ? `，共 ${own.length} 张` : ''}` : busy.length ? asked[b.name] || cut(busy[0].lastAssistantMessage, 46) || '正在处理' : card ? card.title : approve ? `${approve} 张卡做完了` : ''
    return { id: b.id, name: b.name, role: b.role, duty: duty[b.name] ?? [], img: b.img, face: !!b.face, extra: !!b.extra, joined: !!b.joined, state, where: state !== 'working' ? null : inFlow ? '专案' : '聊天', doing, card: card?.id ?? null, percent: card?.percent ?? null, approve, last: mine[0]?.updatedAt ?? null, said: cut(String(mine[0]?.lastAssistantMessage ?? '').replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/[*`#]/g, ''), 180) }
  })
}

/** 没有开发卡、但正在跑的：bot 自己的聊天，还有做过卡的专案里别的会话。已经算在某张卡上的不重复列。 */
export function workNow(agents, chats, raw, bots = BOTS) {
  const open = raw.filter((s) => !CLOSED.includes(s.status)), projects = new Set(raw.map((s) => String(s.project ?? '').split(/[\\/]/).pop()).filter(Boolean))
  const onCard = (a) => open.some((s) => (s.live && s.from_chat === a.orcaSessionId) || String(chats[a.orcaSessionId]?.lastAsked ?? a.title ?? '').includes(s.id))
  return agents.filter((a) => a.state && a.state !== 'done' && a.state !== 'idle').flatMap((a) => {
    const b = bots.find((x) => x.name === a.workspace)
    if ((!b && !projects.has(a.repo)) || onCard(a)) return []
    const said = cut(String(a.lastAssistantMessage ?? '').replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/[*`#]/g, ''), 90)
    return [{ id: a.orcaSessionId ?? a.paneKey, who: b?.name ?? null, agent: a.agent, project: b ? null : a.repo, title: (b ? topic(chats[a.orcaSessionId]?.lastAsked) : cut(a.title, 60)) || '正在处理', said, waiting: /block|wait|permission|input/i.test(a.state), at: a.updatedAt ?? null }]
  }).sort((x, y) => y.waiting - x.waiting || (y.at ?? 0) - (x.at ?? 0))
}

const sortOpen = (cards) => cards.filter((c) => !CLOSED.includes(c.status)).sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || a.since - b.since)
const sortRecent = (cards) => cards.filter((c) => CLOSED.includes(c.status) && Date.now() - c.updated < 7 * 864e5).sort((a, b) => b.updated - a.updated).slice(0, 8)
const goneOf = (flow) => ({ custom: flow.custom, gone: [...Object.values(flow.steps), ...flow.files, ...flow.extra].filter((x) => x.gone).map((x) => x.name) })

/** 只读本地文件的那部分，不问 Orca、不跑 git。partial 表示 bot 状态和额度还没读到。 */
export async function readFast(team = TEAM) {
  const [cards, all] = await Promise.all([readCards(team), readBots().then(roster)])
  const open = sortOpen(cards), flow = await readFlow(all, team)
  return { at: Date.now(), partial: true, error: null, notify: notifyOn(), jobs: jobView(), working: [], bots: botViews([], {}, open, all, duties(flow)), flow: goneOf(flow), models: { bots: {}, chains: [], pools: {}, options: [] }, cards: open, recent: sortRecent(cards) }
}

export async function readBoard(team = TEAM) {
  const raw = await readRaw(team)
  const [cards, all, models] = await Promise.all([readCards(team, raw), readBots().then(roster), readModels().catch(() => ({ bots: {}, chains: [], pools: {} }))])
  let agents = [], error = null
  const asked = {}, talks = {}
  const bots = (async () => {
    agents = (await orca('agent', 'list')).agents
    const names = [...new Set(agents.filter((a) => a.state !== 'done' && a.state !== 'idle').map((a) => a.workspace))].filter((n) => all.some((b) => b.name === n))
    await Promise.all(names.map(async (n) => {
      const { chats } = await cached(`chats:${n}`, 15000, () => orca('bot', 'chats', '--bot', n))
      for (const c of chats) talks[c.id] = c
      asked[n] = topic([...chats].sort((a, b) => b.lastActivityAt - a.lastActivityAt)[0]?.lastAsked)
    })).catch(() => {})
  })().catch((e) => { error = `读不到 bot 状态：${e.message}` })
  const open = sortOpen(cards)
  // 正在跑的卡，列表上直接显示最新一个动作。
  const now = Promise.all(open.filter((c) => c.live).map(async (c) => {
    const a = (await cached(`act:${c.id}`, 2500, () => actions(raw.find((s) => s.id === c.id), true)))[0]
    if (a && a.at >= c.since - 5000) c.doing = { text: a.text, running: a.running, at: a.at }
  }))
  await Promise.all([bots, addFiles(open, raw), now, sweep(raw)])
  for (const c of open) c.preview = await current(c.id)
  const flow = await readFlow(all, team)
  return { at: Date.now(), error, notify: notifyOn(), jobs: jobView(), working: workNow(agents, talks, raw, all), bots: botViews(agents, asked, open, all, duties(flow)), flow: goneOf(flow), models: await withLive(models, agents).catch(() => models), cards: open, recent: sortRecent(cards) }
}

const tidy = (t) => String(t ?? '').replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/VERDICT:.*$/m, '').replace(/[*`]/g, '').trim()

/** 一张卡的全部细节，点开时才读。 */
export async function readDetail(id, team = TEAM) {
  if (!ID.test(id ?? '')) throw Object.assign(new Error('卡号不对'), { code: 'invalid_params' })
  const raw = await readRaw(team), s = raw.find((x) => x.id === id)
  if (!s) throw Object.assign(new Error('找不到这张卡'), { code: 'not_found' })
  const md = await mdOf(team, id), c = cardView(s, md)
  const others = await readCards(team, raw)
  const open = others.filter((x) => !CLOSED.includes(x.status) && x.id !== id)
  await addFiles([c, ...open], raw)
  const design = await textOf(join(team, 'tasks', `${id}-design.md`))
  const shots = (await readdir(join(team, 'tasks', `${id}-design-shots`)).catch(() => [])).filter((f) => /\.(png|jpe?g|webp)$/i.test(f)).sort().slice(0, 8)
  const cfg = await config(s), can = choose(cfg, c.files, md)
  return {
    ...c, base: s.base, branch: s.branch, worktree: (existsSync(s.worktree ?? '') ? s.worktree : '').replace(homedir(), '~'), actions: await actions(s, c.live),
    ask: whole(md.replace(/^---[\s\S]*?\n---\n/, ''), 20000) || whole(await readFile(s.ask ?? '', 'utf8').catch(() => ''), 20000),
    checks: (s.checks ?? []).map((x) => ({ title: x.title, cmd: x.cmd, ok: x.ok, tail: x.ok ? cut(x.tail.split('\n').filter(Boolean).at(-1), 100) : x.tail })),
    review: s.review ? { by: modelName(s.review.model), pass: s.review.verdict === 'PASS', text: tidy(s.review.text) } : null,
    design: design ? { text: cut(tidy(design.split('\n')[0]).replace(/^结论：/, ''), 300) } : null, shots,
    outside: Object.entries(s.extras ?? {}).map(([step, x]) => ({ step, who: x.who, by: x.model ? modelName(x.model) : null, pass: x.verdict === 'PASS', text: cut(tidy(x.text), 1500) })),
    preview: await current(id), canPreview: can && { name: can.name, note: can.note },
    links: others.filter((x) => x.id !== id && ((s.need && x.need === s.need) || x.after === id || s.after === x.id)).map((x) => ({ id: x.id, title: x.title, status: x.status, percent: x.percent, rel: x.after === id ? '等这张做完' : s.after === x.id ? '这张要等它' : '同一个需求' }))
  }
}

/** UI姐 的截图，缩小后给面板显示。 */
export async function readShot(id, name, team = TEAM) {
  if (!ID.test(id ?? '') || basename(name ?? '') !== name || !/^[^.].*\.(png|jpe?g|webp)$/i.test(name)) throw Object.assign(new Error('图片名不对'), { code: 'invalid_params' })
  return cached(`shot:${id}:${name}`, 6e5, async () => {
    const src = await picture(join(team, 'tasks', `${id}-design-shots`, name), `team-board-${id}-${name.replace(/[^\w-]/g, '_')}`, 1000, true)
    if (!src) throw new Error('图片读不出来')
    return { src }
  })
}
