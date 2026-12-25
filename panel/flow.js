/* 流程分工：每一步谁负责，点一行就能改，保存后新开的卡按新的来。 */
const PART = { 写代码: '写代码、自己测试', 审查: '审查代码', 审外观: '审页面外观', 验收: '验收大需求' }
const WHEN = { 审外观: '页面有变化时才做', 验收: '大需求才做' }

async function openFlow() {
  const wait = ui.flow = { loading: true }
  ui.scroll = scrollY; draw(true); scrollTo(0, 0); document.querySelector('#flow .back')?.focus({ preventScroll: true })
  // 没读完就点了返回，读到了也不再打开
  try { const f = await ask('flow.get'); if (ui.flow === wait) { ui.flow = f; draw(true) } } catch (e) { if (ui.flow === wait) closeFlow(); toast(e.message, true) }
}
function closeFlow() { ui.flow = null; draw(true); scrollTo(0, ui.scroll); $('toflow').focus({ preventScroll: true }) }
/** 每次改动立刻保存整份分工，存好再重新读。 */
async function putFlow(change, said) {
  const { steps, files, extra } = structuredClone(ui.flow), next = { steps, files, extra }
  change(next)
  await ask('flow.save', { flow: next })
  ui.flow = await ask('flow.get'); toast(said); draw(true); refresh()
}

/** 选人：点头像。 */
function picker(chosen) {
  const box = h('div', 'pick'), it = { box, bot: ui.flow.bots.find((b) => b.id === chosen) ?? null }
  const paint = () => patch(box, ui.flow.bots.map((b) => btn(b === it.bot ? 'sel' : '', [badge(ui.board.bots.find((x) => x.name === b.name) ?? b, 'face'), h('span', '', b.name)], () => { it.bot = b; paint() }, b.id, { 'aria-pressed': String(b === it.bot) })))
  paint(); return it
}
const label = (text, node) => h('label', 'field', h('span', '', text), node)
const line = (value, hint) => Object.assign(h('input'), { type: 'text', value, placeholder: hint, spellcheck: false })
const area = (value, hint) => Object.assign(h('textarea'), { value, placeholder: hint, rows: 3 })
const chosen = (who) => { if (!who.bot) throw new Error('先选一个人'); return { bot: who.bot.id, name: who.bot.name } }
const remove = (text, change, said) => btn('text t-red', text, async () => { try { await putFlow(change, said); $('sheet').close() } catch (e) { toast(e.message, true) } })

function editStep(step) {
  const now = ui.flow.steps[step], who = picker(now.gone ? null : now.bot), note = area(now.ask, '比如：接口都要写注释。可以不填')
  sheet({ title: `${PART[step]}，谁来做？`, action: '保存', keep: true, body: [who.box, label('要他特别注意的', note), ['写代码', '审查'].includes(step) && h('p', 'soft', '在专案里做，用的是他的默认模型和备用，要换就回首页点他的头像。')],
    run: () => putFlow((f) => { f.steps[step] = { ...chosen(who), ask: note.value } }, '已保存，新开的卡按这个来') })
}
function editFolder(i) {
  const now = ui.flow.files[i] ?? { path: '', ask: '' }, who = picker(now.gone ? null : now.bot), path = line(now.path, 'admin-web'), note = area(now.ask, '可以不填')
  const used = ui.flow.files.map((x) => x.path), free = ui.flow.folders.filter((x) => x === now.path || !used.includes(x))
  sheet({ title: '这个目录的代码谁来写？', action: '保存', keep: true, body: [label('目录', path), free.length > 0 && h('div', 'adds', free.map((x) => btn('small', x, () => { path.value = x }))), who.box, label('要他特别注意的', note),
    h('p', 'soft', '一张卡改了好几个目录时，哪边改得多就归谁。'), ui.flow.files[i] && remove('不再单独分', (f) => f.files.splice(i, 1), '已移除')],
    run: () => putFlow((f) => { f.files[i ?? f.files.length] = { path: path.value, ...chosen(who), ask: note.value } }, '已保存，新开的卡按这个来') })
}
function editExtra(i) {
  const now = ui.flow.extra[i] ?? { step: '', where: '专案', ask: '' }, who = picker(now.gone ? null : now.bot), name = line(now.step, '比如：测试'), what = area(now.ask, '比如：按钮和提示里不能有错别字')
  name.maxLength = 6
  let where = now.where
  const say = h('p', 'soft'), seg = h('div', 'seg')
  const paint = () => {
    patch(seg, ['专案', '聊天'].map((w) => btn(w === where ? 'sel' : '', w === '专案' ? '在专案里' : '在他的聊天里', () => { where = w; paint() }, w, { 'aria-pressed': String(w === where) })))
    say.textContent = where === '专案' ? '只看代码，省额度，做得快。不能打开页面操作。' : '用他自己的模型和技能，能打开页面操作，花的额度多一些。'
  }
  paint()
  sheet({ title: ui.flow.extra[i] ? '改这一步' : '加一步检查', action: '保存', keep: true, body: [label('叫什么', name), h('div', 'field', h('span', '', '谁来做'), who.box), label('检查什么', what), h('div', 'field', h('span', '', '在哪做'), seg, say),
    h('p', 'soft', '没通过会自动退回去改，改好再查。'), ui.flow.extra[i] && remove('去掉这一步', (f) => f.extra.splice(i, 1), '已去掉')],
    run: () => putFlow((f) => { f.extra[i ?? f.extra.length] = { step: name.value, where, ...chosen(who), ask: what.value } }, '已保存，新开的卡按这个来') })
}
const resetFlow = () => sheet({ title: '恢复默认分工？', action: '恢复默认', body: h('p', 'soft', '写代码归全栈哥，审查归找茬姬，审外观归 UI姐，验收归汪参谋。你加的步骤和按目录分的人会去掉。'),
  run: async () => { await ask('flow.save', { flow: null }); ui.flow = await ask('flow.get'); toast('已恢复默认'); draw(true) } })

/* 上下文压缩：每次调用都会把前文重读一遍，前文越长越费。 */
const SIZES = [10, 20, 30, 40, 50, 60, 80, 100]
async function setCap(input, text) {
  try { const r = await ask('limits.save', input); ui.flow.limits = r; toast(r.failed.length ? `已保存，但有 ${r.failed.length} 个设置文件读不懂，没改` : text, r.failed.length > 0) } catch (e) { toast(e.message, true) }
  draw(true)
}
/** 一个下拉框，选了就存。all 是统一的值，有它才有“统一”这一项。 */
function capPick(label, now, all, top, save) {
  const sizes = SIZES.filter((n) => n * 1e4 <= top)
  if (now && !sizes.includes(now / 1e4)) sizes.push(now / 1e4)
  const sel = h('select', now ? 'own' : '', [...(all ? [0] : []), ...sizes.sort((x, y) => x - y)].map((n) => { const o = h('option', '', n ? `${n} 万` : `统一 ${Math.min(all, top) / 1e4} 万`); o.value = n; o.selected = n === (now ?? 0) / 1e4; return o }))
  sel.dataset.saved = ''; sel.setAttribute('aria-label', label)
  sel.onchange = (e) => save(Number(e.currentTarget.value) * 1e4)
  return sel
}
/** 一行一个 bot，两列：自己的聊天，和做开发卡时。在专案里没有活的 bot 不用设开发卡。 */
function capRow(b, l, inCards) {
  const top = b.max ?? b.window, later = `${b.name}新开的聊天按这个来`
  return h('li', '', logo(b.icon, b.maker), h('div', '', h('b', '', b.name), h('span', 'soft', b.model ?? '默认型号')),
    top ? capPick(`${b.name}的聊天`, b.own && Math.min(b.own, top), l.chat, top, (n) => setCap({ bot: b.name, chat: n }, b.cli === 'Antigravity' ? `${b.name}做完下一轮就按这个来` : later)) : h('span', 'soft', '改不了'),
    inCards ? capPick(`${b.name}做开发卡`, b.card, l.card, 1e6, (n) => setCap({ bot: b.name, card: n }, `${b.name}下一次做开发卡按这个来`)) : h('span', 'soft', '不做卡'))
}
function capBox(f) {
  const l = f.limits, inCards = new Set([f.steps.写代码, f.steps.审查, ...f.files, ...f.extra.filter((x) => x.where === '专案')].map((x) => x.name))
  return h('div', 'try', h('b', '', '聊多长就自动压缩'), h('p', 'soft', '每次都要把前文重读一遍，越长越费。到这个数就压成摘要接着做，设得太小会丢细节。'),
    h('ul', 'caps', h('li', 'caps-head', h('span'), h('span'), h('span', 'soft', '聊天'), h('span', 'soft', '开发卡')),
      h('li', 'caps-all', h('div', '', h('b', '', '统一'), h('span', 'soft', '没单独设的都用它')), capPick('所有 bot 的聊天', l.chat, 0, 1e6, (n) => setCap({ chat: n }, '已保存，新开的聊天按这个来')), capPick('所有开发卡', l.card, 0, 1e6, (n) => setCap({ card: n }, '已保存，下一次做开发卡按这个来'))),
      l.bots.map((b) => capRow(b, l, inCards.has(b.name)))),
    l.bots.some((b) => b.cli === 'Antigravity') && h('p', 'soft', 'Gemini 的聊天是做完一轮再压缩，聊天里会看到一条 /compact。它自己到约 50 万也会压缩，所以最多选 50 万。'))
}

function flowView(f) {
  if (f.loading) return [h('div', 'bar-top', btn('back', '返回', closeFlow, 'back')), h('h1', '', '流程分工'), h('p', 'soft', '正在读取'), waitRows(6)]
  const face = (x) => badge(x.gone ? { who: null } : ui.board.bots.find((b) => b.name === x.name) ?? x, 'mid')
  const row = (x, title, where, sub, fn, key) => h('li', x.gone ? 'gone' : '', btn('', [face(x), h('div', '', h('b', '', title), h('span', x.gone ? 't-red' : 'soft', x.gone ? `${x.name}已经不在了，点这里重新选人` : sub ? `${x.name}，${sub}` : x.name), x.ask && h('span', 'soft want', x.ask)), h('span', `at-${where === '专案' ? 'project' : 'chat'}`, where === '专案' ? '在专案里' : '在自己聊天里')], fn, key))
  const step = (k) => row(f.steps[k], PART[k], WHEN[k] ? '聊天' : '专案', WHEN[k], () => editStep(k), `step${k}`)
  const more = (where) => f.extra.map((x, i) => x.where === where && row(x, x.step, where, '', () => editExtra(i), `extra${x.step}`)).filter(Boolean)
  return [
    h('div', 'bar-top', btn('back', '返回', closeFlow, 'back'), f.custom && btn('text', '恢复默认', resetFlow, 'reset')),
    h('h1', '', '流程分工'), h('p', 'soft', '点一行就能换人。只影响新开的卡，正在做的照旧。'),
    h('ol', 'crew', step('写代码'),
      f.files.map((x, i) => h('li', `sub${x.gone ? ' gone' : ''}`, btn('', [badge(x.gone ? { who: null } : ui.board.bots.find((b) => b.name === x.name) ?? x, 'tiny'), h('div', '', h('b', '', x.path), h('span', x.gone ? 't-red' : 'soft', x.gone ? '人不在了，重新选' : `归${x.name}写`))], () => editFolder(i), `file${x.path}`))),
      h('li', 'sub add', btn('', '按目录分给别人', () => editFolder(), 'addfile')),
      step('审查'), more('专案'), step('审外观'), more('聊天'),
      f.extra.length < 5 && h('li', 'add', btn('', '加一步检查', () => editExtra(), 'addstep')),
      step('验收'), h('li', 'you', h('div', 'fixed', badge({ who: '你' }, 'mid'), h('div', '', h('b', '', '批准合并'), h('span', 'soft', '你，固定是最后一步'))))),
    h('p', 'soft pad', '“在专案里”：给这张卡单独开一份专案代码，用一次性会话做，聊天里看不到记录。“在自己聊天里”：派到这个 bot 的聊天，由他打开那份专案代码来检查。'),
    h('p', 'soft', '拆大需求、卡住时先看一眼，一直是汪参谋。发布上线一直是运维叔。'),
    f.limits && capBox(f), exportBox(), importBox()
  ]
}
