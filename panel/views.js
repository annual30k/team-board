const TONE = { 卡住: 't-red', 待批准: 't-amber', 待做: '', 已合并: '', 已取消: '' }
const SAY = {
  开卡中: '在看代码、定范围', 开发中: '在写代码', 审查中: '在审查代码', 设计审查: '在做检查', 待验收: '等验收',
  待批准: '等你批准', 卡住: '卡住了', 待做: '还没开始', 已合并: '已合并', 已取消: '已取消'
}
/** 结束的卡：合并是绿，取消是橙。 */
const endTag = (s) => h('span', { 已合并: 'tag ok', 已取消: 'tag off' }[s] ?? '', s)
const JOB = { approve: '正在合并', reject: '正在打回', retry: '正在重新开始', cancel: '正在取消', discard: '正在丢弃', tick: '正在续跑', say: '正在传话' }
const toneOf = (c) => (c.stopped ? 't-red' : TONE[c.status] ?? '')
const busyJob = (c) => { const j = ui.board?.jobs[c.id]; return ['running', 'waiting'].includes(j?.state) ? j : null }
const active = (c) => c.live || c.status === '设计审查'

/** 卡现在的状态，一句话。主人换过人、加过步骤的，按实际的写。 */
const sayOf = (c) => {
  const p = c.people[c.now], own = ['审查', '审外观', '验收'].includes(p?.step)
  return c.status === '设计审查' ? `${p.who} 在${own ? '审外观' : `做「${p.step}」`}` : c.status === '待验收' ? `等${p.who}验收` : c.status === '审查中' && !own ? `在做「${p.step}」` : SAY[c.status]
}
const last = (p) => p?.who ?? null, modelOf = (p) => p?.model?.split('、').at(-1) ?? null
/** 全栈哥（DeepSeek） */
const full = (p) => p?.who && `${p.who}${modelOf(p) ? `（${modelOf(p)}）` : ''}`
/** 进度：一条线分几段，每段写明谁负责。 */
const byId = (id, n) => { n.dataset.id = id; return n }
const stepsRow = (c) => byId(`steps${c.id}`, h('ol', 'steps', c.steps.map((name, i) =>
  h('li', i < c.now ? 'done' : i === c.now && c.status !== '待做' ? `at${active(c) ? ' run' : ''}` : '', h('b', '', name), h('span', '', last(c.people[i]) ?? '待定')))))

/** 卡片左边的头像：现在这张卡在谁手上。等你批准的，是 Alex管家 递过来的。 */
const holder = (c) => (c.status === '待批准' ? { who: 'Alex管家', img: 'alex' } : c.status === '待做' ? { who: null } : c.people[Math.min(c.now, c.people.length - 1)])

function stateLine(c, brief) {
  const job = busyJob(c), who = c.live && full(c.people[c.now])
  const word = job ? JOB[job.action] : c.stopped ? '意外中断' : c.status === '卡住' ? `卡在${c.steps[c.now]}` : c.status === '待做' && c.after ? `等「${ui.board?.cards.find((x) => x.id === c.after)?.title ?? c.after}」做完` : `${who ? `${who}${who.endsWith('）') ? '' : ' '}` : ''}${sayOf(c)}`
  return h('p', 'now', h('b', '', word), timer(c.since, '，', ''), c.fixes && !brief ? `，修复过 ${c.fixes} 次` : '')
}
const doingLine = (c) => c.doing && h('p', 'doing-now', h('span', '', c.doing.text), timer(c.doing.at, '', '前'))
function filesLine(c) {
  if (!c.files?.length) return null
  const add = c.files.reduce((n, f) => n + (f.add ?? 0), 0), del = c.files.reduce((n, f) => n + f.del, 0)
  return h('p', 'files-line', `改了 ${c.files.length} 个文件 `, add > 0 && h('span', 'add', `+${add}`), ' ', del > 0 && h('span', 'del', `−${del}`))
}
const NAME = (o) => (o.kind === 'card' ? `「${o.title}」` : o.kind === 'branch' ? `分支 ${o.who} ` : o.who)
function overlapNote(c, full) {
  const list = (c.overlaps ?? []).filter((o) => full || o.conflict !== false)
  if (!list.length) return null
  return list.map((o) => h('p', 'note', h('b', o.conflict ? 't-red' : '', o.conflict ? '会冲突。' : o.conflict === false ? '能自动合并。' : '同一个文件。'),
    `${NAME(o)}也改了 ${o.files.slice(0, 2).map(short).join('、')}${o.files.length > 2 ? ` 等 ${o.files.length} 个文件` : ''}`,
    o.conflict ? '，后合并的那个要处理。' : o.conflict === false ? '，已经试算过。' : o.kind === 'main' ? '。合并不会动它，以后提交时可能要对一下。' : '，能不能自动合并还算不出来。'))
}
const jobError = (c) => { const j = ui.board?.jobs[c.id]; return j?.state === 'failed' ? h('p', 'note', h('b', 't-red', `${{ approve: '没有合并', reject: '没有打回', retry: '没能重试', cancel: '没能取消', discard: '没有丢弃', say: '话没传到' }[j.action] ?? '操作没成功'}。`), j.text) : null }

/* ---------- 操作 ---------- */
const submit = (action, c, said) => async (note) => { await ask('card.act', { action, id: c.id, note }); toast(said); refresh() }
/** 记下的意见跟着一起发，发出去就清掉。 */
const sendNotes = (action, c, said) => async (note) => { await submit(action, c, said)(allText(c, note)); if (notesOf(c.id).length) setNotes(c.id, []) }
function approve(c) {
  const d = ui.detail?.id === c.id ? ui.detail : c
  const facts = [d.checks?.length ? `${d.checks.filter((x) => x.ok).length} 项测试通过` : '测试通过', ...c.people.filter((p) => !['定范围', '写代码', '你批准'].includes(p.step)).map((p) => `${full(p)}${p.step === '审查' ? '审查代码' : p.step}通过`)].filter(Boolean)
  sheet({
    title: '批准合并？',
    body: [h('p', 'strong', c.title), h('ul', 'facts', facts.map((f) => h('li', '', f))), overlapNote(c), notesOf(c.id).length > 0 && h('p', 'note', `你记的 ${notesOf(c.id).length} 条意见还没发。批准后不会发出去，要改请点“打回”。`), h('p', 'soft', `合并到本地 ${d.base ?? 'develop'}，不会推送，也不会发布。`)],
    action: '批准合并', yours: true, run: submit('approve', c, '已批准，正在合并')
  })
}
const reject = (c) => sheet({ title: '打回修改', body: [h('p', 'soft', '会回到原来的会话接着改，改完重新测试和审查。'), notesBox(c)], field: notesOf(c.id).length ? '还要补充什么，可以不填' : '哪里不对，想改成什么样', required: () => !notesOf(c.id).length, action: '打回', run: sendNotes('reject', c, '已打回，正在重新修改') })
const retry = (c) => sheet({ title: '再试一次', body: [c.problem && h('p', 'note t-red', c.problem), notesBox(c)], field: '补充说明，可以不填', action: '重试', run: sendNotes('retry', c, '已重新开始') })
const cancel = (c) => { const why = whyBox(); sheet({ title: '取消这张卡？', body: [h('p', 'strong', c.title), h('p', 'soft', '会停止开发。已经写的代码留在它自己的分支里，不会删除。'), h('p', 'ask-why', '为什么取消？'), why.box], field: '也可以写一句，可以不填', action: '取消这张卡', danger: true, run: (note) => submit('cancel', c, '正在取消')(why.text(note)) }) }
/** 做完了但不要：连它的分支和文件夹一起删。取消则会留着。 */
const discard = (c) => {
  const next = ui.board.cards.filter((x) => x.after === c.id), why = whyBox()
  sheet({ title: '丢弃这张卡？', body: [h('p', 'strong', c.title), next.length > 0 && h('p', 'note', `「${next.map((x) => x.title).join('」「')}」是接着这张卡做的，已经带着这里的代码。丢弃不会停掉它，以后合并它时，这些代码会一起合进去。`), h('p', 'soft', '不会合并。这张卡的分支和文件夹会一起删掉，写好的代码找不回来。已经合并的代码不受影响。点完有 10 秒可以撤销。'), h('p', 'ask-why', '为什么不要了？'), why.box], field: '也可以写一句，可以不填', action: '丢弃并删除', danger: true,
    run: async (note) => { await ask('card.act', { action: 'discard', id: c.id, note: why.text(note), wait: true }); refresh() } })
}
async function preview(c) {
  ui.starting = c.id; draw(true)
  try { const v = await ask('preview.start', { id: c.id }); await show(v.url) } catch (e) { toast(e.message, true) }
  await loadDetail(); ui.starting = null; draw(true)
}
async function show(url) { try { await ask('preview.show', { url }); toast('已在浏览器打开') } catch (e) { toast(e.message, true) } }

/* ---------- 列表 ---------- */
/** 收起时两行加一条进度，常用操作在右边；点开就地展开，一次只开一张。 */
function cardNode(c) {
  const job = busyJob(c), open = ui.open === c.id, mine = isMine(c)
  const [label, fn, cls] = c.stopped ? ['接着跑', () => submit('tick', { id: undefined }, '正在续跑')().catch((e) => toast(e.message, true)), '']
    : c.status === '待批准' ? ['批准合并', () => approve(c), 'yours'] : ['重试', () => retry(c), '']
  const act = mine && btn(`main ${cls}`, job ? JOB[job.action] : open ? label : label.slice(0, 2) === '批准' ? '批准' : label, fn, `go${c.id}`, { disabled: !!job })
  const line = btn('line', [badge(holder(c), 'mid'), h('div', 'lead', h('h3', '', c.title), stateLine(c, !open), !open && doingLine(c))],
    () => { ui.open = open ? null : c.id; draw(true) }, c.id, { 'aria-expanded': String(open), 'aria-label': `${c.title}，${sayOf(c)}` })
  return byId(c.id, h('article', `card ${toneOf(c)}${open ? ' open' : ''}`, h('div', 'head', line, open ? h('span', 'pct', `${c.percent}%`) : act ? h('div', 'row', act) : h('span', 'pct', `${c.percent}%`)), stepsRow(c),
    open && h('div', 'under', doingLine(c), filesLine(c), jobError(c), c.problem && h('p', 'note', c.problem), overlapNote(c),
      h('div', 'row', act, c.files?.length ? btn('', '看改动', () => openCard(c.id, '改动'), `see${c.id}`) : null, btn('', c.status === '待批准' ? '看结果' : '详情', () => openCard(c.id), `more${c.id}`),
        c.status === '待批准' && btn('drop', '丢弃', () => discard(c), `drop${c.id}`, { disabled: !!job })))))
}

const HOP = (name, sub, state) => h('li', state, badge({ who: name, img: ui.board.bots.find((x) => x.name === name)?.img }, 'tiny'), h('b', '', name.replace(/^(Alex)管家$/, '$1')), h('span', '', sub))
/** 大需求的接力：正在负责的人站在线上，后面的还没轮到。 */
function relay(all) {
  const n = all.length, coded = all.filter((c) => ['待验收', '待批准', '已合并'].includes(c.status)).length
  const at = all.every((c) => c.status === '已合并') ? 6 : coded < n ? 3 : all.some((c) => c.status === '待验收') ? 4 : 5
  const now = all.find((c) => c.live), st = (i) => (i < at ? 'done' : i === at ? 'on' : '')
  return h('ol', 'relay', HOP('你', '提需求', st(0)), HOP('Alex管家', '转交', st(1)), HOP('汪参谋', '拆卡', st(2)),
    h('li', st(3), badge(now ? now.people[now.now] : { who: null }, 'tiny'), h('b', '', '专案'), h('span', '', `${coded}/${n} 张`)),
    HOP(all[0].people.find((p) => p.step === '验收')?.who ?? '汪参谋', '验收', st(4)), HOP('你', '批准', st(5)))
}
function groupNode(need, cards, recent) {
  const all = [...cards, ...recent.filter((x) => x.need === need && x.status === '已合并')].sort((a, b) => a.id.localeCompare(b.id))
  const pct = Math.round(all.reduce((n, x) => n + x.percent, 0) / all.length)
  return byId(need, h('div', 'list need', h('div', 'need-top', h('div', 'between', h('b', '', `大需求，拆成 ${all.length} 张卡`), h('span', 'pct', `${pct}%`)), h('p', 'soft', need), bar(pct, '', `大需求 ${need}`), relay(all)), cards.map(cardNode)))
}
const isMine = (c) => ['待批准', '卡住'].includes(c.status) || c.stopped

/** 团队：固定一行，点谁看谁；鼠标放到头像上，看他在做什么。 */
const WORD = (b) => ({ working: b.where === '专案' ? '在专案里做' : '在自己聊天里做', waiting: '等你回应', queued: b.approve ? '等你批准' : '下一个处理' }[b.state] ?? '空闲')
const pick = (b) => () => { ui.bot = ui.bot === b.name ? null : b.name; if (ui.bot) loadChoices().catch(() => {}); draw(true) }
const until = (ms) => { const d = new Date(ms); return ms - Date.now() < 864e5 ? clock(ms) : `${d.getMonth() + 1}/${d.getDate()}` }
/** 一个账号的额度：每个时间段一条，写已用多少、什么时候重置。 */
function quota(p) {
  if (!p) return h('p', 'soft', '这个账号不提供用量')
  return [p.off && h('p', 't-red', `${p.reason}${p.until ? `，${until(p.until)} 恢复` : ''}`),
    p.windows?.length ? p.windows.map((w) => h('div', `win${w.used >= 90 ? ' t-red' : ''}`, h('span', '', w.name), bar(w.used, '', `${w.name}已用`), h('b', '', `已用 ${w.used}%`), h('span', 'soft', w.resets ? `${until(w.resets)} 重置` : ''))) : h('p', 'soft', '暂时读不到用量'),
    p.windows?.some((w) => w.old) && h('p', 'soft', '这会儿读不到，先显示上次的用量。')]
}
const swap = (b, now, o, pools) => sheet({
  title: `让${b.name}改用 ${o.name}？`, action: '改用', body: [h('p', '', `现在用 ${now.name}（${now.cli}），改成 ${o.name}（${o.cli}${thinks(o) ? `，思考强度${thinks(o)}` : ''}）。`), h('div', 'swap-quota', quota(pools[o.pool])), h('p', 'soft', '派活时额度用完会自动换，不用点。直接聊天要点“改用”，新开的聊天才生效。')],
  run: async () => { const r = await ask('bot.model', { name: b.name, label: o.label }); toast(`${b.name}以后用 ${o.name}${soulWord(r)}`); refresh() }
})
/** 换完模型，顺带说 SOUL.md 有没有跟着改。 */
const soulWord = (r) => ({ ok: '，SOUL.md 也改好了', none: '。它的 SOUL.md 没有“运行在”那一行，没改', failed: '。但 SOUL.md 没改成' }[r?.soul] ?? '')
const EFFORT = { low: '低', medium: '中', high: '高', xhigh: '很高', max: '最高' }
const thinks = (o) => (o.effort ? EFFORT[o.effort] ?? o.effort : '')
/** 换默认模型：先选型号，能调思考强度的再选强度。 */
let choices = null
/** 能选的型号第一次要问好几家 CLI，慢。点开 bot 时就先去读，读过的 5 分钟内直接用。 */
function loadChoices() {
  if (!choices || Date.now() - choices.at > 3e5) {
    const c = choices = { at: Date.now(), list: ask('bot.choices') }
    c.list.then((l) => { if (!l.length && choices === c) choices = null }, () => { if (choices === c) choices = null })
  }
  return choices.list
}
async function pickDefault(b, m) {
  const title = `${b.name}的默认模型`, wait = waitRows(2)
  sheet({ title, action: '换成这个', loading: true, body: [h('p', 'soft', '正在读取能选的模型，第一次会慢一点'), wait] })
  let list, bad
  try { list = await loadChoices(); if (!list.length) bad = '现在读不到能选的模型' } catch (e) { bad = e.message }
  if (!$('sheet').open || !wait.isConnected) return // 等的时候已经关掉了
  if (bad) { $('sheet').close(); return toast(bad, true) }
  const at = Math.max(0, list.findIndex((o) => o.name === m.name && o.cli === m.cli)), pools = ui.board.models.pools
  const model = h('select', '', [...new Set(list.map((o) => o.cli))].map((cli) => { const g = h('optgroup', '', list.map((o, i) => { if (o.cli !== cli) return null; const n = h('option', '', o.name); n.value = i; n.selected = i === at; return n })); g.label = cli; return g }))
  const effort = h('select'), row = h('label', 'field', h('span', '', '思考强度'), effort), left = h('div', 'swap-quota')
  const paint = () => {
    const o = list[model.value]
    row.hidden = !o.efforts.length
    effort.replaceChildren(...['', ...o.efforts].map((e) => { const n = h('option', '', e ? EFFORT[e] ?? e : '默认'); n.value = e; n.selected = e === (o === list[at] ? m.effort ?? '' : ''); return n }))
    left.replaceChildren(...[pools[o.acct] && quota(pools[o.acct])].flat(9).filter(Boolean))
  }
  model.onchange = paint; paint()
  sheet({ title, action: '换成这个', body: [h('div', 'edit choose', h('label', 'field', h('span', '', '模型'), model), row), left, h('p', 'soft', '新聊天和派的活用它。已经开着的聊天可能要在聊天里自己换。SOUL.md 里写的模型会一起改。')],
    run: async () => { const o = list[model.value], r = await ask('bot.pick', { name: b.name, agent: o.agent, id: o.id, effort: effort.value || null }); toast(`${b.name}以后用 ${o.name}${soulWord(r)}`); refresh() } })
}
/** 剩余额度的圆环，中间放标志。像电量一样看。 */
function ring(o, left) {
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg')
  svg.setAttribute('viewBox', '0 0 48 48'); svg.setAttribute('aria-hidden', 'true')
  for (const part of left ? ['rest', 'left'] : ['rest']) {
    const c = document.createElementNS(NS, 'circle')
    for (const [k, v] of Object.entries({ class: part, cx: 24, cy: 24, r: 22, pathLength: 100, ...(part === 'left' && { 'stroke-dasharray': `${left} 100` }) })) c.setAttribute(k, v)
    svg.append(c)
  }
  return h('span', 'ring', svg, logo(o.icon, o.maker))
}
const leftOf = (p) => (p?.off ? 0 : p?.windows?.length ? 100 - Math.max(...p.windows.map((w) => w.used)) : null)
/** 编辑备用：从上到下依次换，每个账号只放一个。 */
function editBackups(b, m, team) {
  let options = team
  const accts = [...new Set(options.map((o) => o.acct))].filter((a) => a !== m.pool), of = (a) => options.filter((o) => o.acct === a)
  const box = h('div', 'edit'), effort = Object.fromEntries(m.backups.filter((o) => o.effort).map((o) => [o.label, o.effort]))
  // 每个型号能选哪些思考强度，要问各家 CLI；读到之前先显示已经选过的。
  let can = []
  const levels = (o) => can.find((c) => c.agent === o.agent && c.id === o.base)?.efforts ?? [], full = (o) => `${o.name}${o.strong && !levels(o).length ? '（强）' : ''}`
  // 能选强度时，同一个型号的“强”和普通两条并成一条
  const kindsOf = (o) => { const all = of(o.acct), list = all.some((k) => k.label === o.label) ? all : [o, ...all]; return list.filter((k, i) => k.label === o.label || !levels(k).length || !list.some((j, n) => j !== k && j.base === k.base && (j.label === o.label || n < i))) }
  const option = (value, text, on) => { const n = h('option', '', text); n.value = value; n.selected = on; return n }
  const strength = (o, i) => {
    const now = effort[o.label] ?? o.level ?? '', list = [...new Set([...(o.level ? [] : ['']), ...levels(o), now])]
    if (!levels(o).length && !effort[o.label]) return null
    const sel = h('select', 'soft', list.map((e) => option(e, `思考强度：${e ? EFFORT[e] ?? e : '默认'}`, e === now)))
    sel.setAttribute('aria-label', `${o.name} 的思考强度`); sel.dataset.key = `eff${i}`
    sel.onchange = () => { if (sel.value) effort[o.label] = sel.value; else delete effort[o.label] }
    return sel
  }
  // 新加时先选别的 bot 也在用的型号，不会一加就是最贵的。
  const common = new Set(Object.values(ui.board.models.bots).flatMap((x) => x.backups.map((o) => o.label)))
  let list = m.backups.map((o) => o.label)
  const find = (l) => options.find((o) => o.label === l) ?? m.backups.find((o) => o.label === l)
  const paint = (focus) => {
    const used = list.map((l) => find(l).acct), free = accts.filter((a) => !used.includes(a))
    box.replaceChildren(...[
      list.length ? h('ol', '', list.map((l, i) => {
        const o = find(l), sel = h('select', '', kindsOf(o).map((k) => option(k.label, full(k), k.label === l)))
        sel.setAttribute('aria-label', `第 ${i + 1} 个备用的型号`); sel.onchange = () => { list[i] = sel.value; paint(`sel${i}`) }; sel.dataset.key = `sel${i}`
        return h('li', '', logo(o.icon, o.maker), h('div', '', sel, h('div', 'how', h('span', 'soft', o.cli), strength(o, i))),
          btn('small', '↑', () => { [list[i - 1], list[i]] = [list[i], list[i - 1]]; paint(`up${i - 1}`) }, `up${i}`, { disabled: i === 0, title: '上移', 'aria-label': `${o.name} 上移` }),
          btn('small', '✕', () => { list.splice(i, 1); paint() }, `del${i}`, { title: '移除', 'aria-label': `移除 ${o.name}` }))
      })) : h('p', 'soft none', '没有备用。额度用完时，派给他的活会停下来等。'),
      free.length && h('div', 'adds', free.map((a) => { const o = of(a).find((x) => common.has(x.label)) ?? of(a)[0], twin = accts.some((x) => x !== a && of(x)[0].cli === o.cli); return btn('small', [logo(o.cliIcon, o.cli, 'mini'), `加 ${o.cli}${twin ? ` 的 ${o.name.split(' ')[0]}` : ''}`], () => { list.push(o.label); paint(`sel${list.length - 1}`) }) }))
    ].filter(Boolean))
    if (focus) box.querySelector(`[data-key="${focus}"]`)?.focus()
  }
  paint()
  loadChoices().then((l) => {
    // 团队配置里还没有的型号也能选；同一家的按 Orca 的顺序，新的在前
    const at = (o) => { const i = l.findIndex((c) => c.agent === o.agent && c.id === o.base); return i < 0 ? 999 : i }
    can = l; options = [...team, ...l.filter((c) => !team.some((o) => o.agent === c.agent && o.base === c.id))].sort((x, y) => at(x) - at(y))
    if (box.isConnected) paint(box.contains(document.activeElement) ? document.activeElement.dataset.key : null)
  }, () => {})
  const save = async (labels, text) => { const r = await ask('bot.backups', { name: b.name, labels, efforts: labels && Object.fromEntries(labels.filter((l) => effort[l]).map((l) => [l, effort[l]])) }); toast(text + soulWord(r)); refresh() }
  const reset = m.custom && btn('text', '恢复默认顺序', async () => { try { await save(null, `${b.name}的备用已恢复默认`); $('sheet').close() } catch (e) { toast(e.message, true) } })
  sheet({ title: `${b.name}的备用模型`, action: '保存', keep: true, body: [h('p', 'soft', '额度用完时，从上往下依次换。同一个账号的额度是一起用完的，所以每个账号只放一个。'), box, reset],
    run: () => save(list, `${b.name}的备用已保存`) })
}
/** 上面是主人设的默认模型，下面一排是用完后依次换的；点备用看额度、改用。最近的聊天用的不一样时，另写一行说明。 */
function botModel(b, m, pools, options) {
  if (!m) return null
  const off = (o) => pools[o.pool]?.off, next = off(m) ? m.backups.find((o) => !off(o)) : null
  const word = (o) => { const p = pools[o.pool], left = leftOf(p); return p?.off ? (p.until ? `${until(p.until)} 恢复` : p.reason) : left === null ? '用量未知' : `剩 ${left}%` }
  const tone = (o) => { const left = leftOf(pools[o.pool]); return off(o) ? 'off' : left !== null && left <= 10 ? 'low' : '' }
  const edit = btn('text', m.backups.length ? '编辑' : '加备用', () => editBackups(b, m, options), `edit${b.name}`, { 'aria-label': `编辑${b.name}的备用模型` })
  return h('div', 'bot-model',
    h('div', `using ${off(m) ? '' : 'on'} ${tone(m)}`, ring(m, leftOf(pools[m.pool])), h('div', '', h('b', '', m.name), h('span', 'soft', [m.maker, `用 ${m.cli} 运行`, thinks(m) && `思考强度${thinks(m)}`].filter(Boolean).join('，'))), h('span', 'left-word', off(m) ? '用完了' : '默认')),
    quota(pools[m.pool]),
    h('div', 'between next-head', h('span', 'soft', `新聊天和派的活用它。${m.live ? `最近那个聊天还在用 ${m.live.name}，要换得在那个聊天里换` : ''}`), btn('text', '更换', () => pickDefault(b, m), `pick${b.name}`, { 'aria-label': `更换${b.name}的默认模型` })),
    h('div', 'between next-head', h('span', 'soft', next ? `派的活由 ${next.name} 顶替` : m.backups.length ? '用完后依次换' : '没有备用，用完就停'), edit),
    m.backups.length > 0 && h('ol', 'nexts', m.backups.map((o) => h('li', '', btn(`${o === next ? 'on' : ''} ${tone(o)}`, [ring(o, leftOf(pools[o.pool])), h('span', 'nm', h('b', '', o.name.split(' ')[0]), h('span', '', o.name.split(' ').slice(1).join(' '))), h('span', 'left-word', word(o), thinks(o) && h('span', '', `强度${thinks(o)}`))], () => swap(b, m, o, pools), `swap${b.name}${o.label}`, { title: `${o.name}，${thinks(o) ? `思考强度${thinks(o)}，` : ''}${word(o)}`, 'aria-label': `备用 ${o.name}，${o === next ? '顶替中，' : ''}${word(o)}` })))))
}
/** 每个头像至少留 44 宽，一行最多 8 个；放不下就换行，每行人数尽量一样。 */
function fitWall(wall) {
  const n = wall.children.length, room = Math.max(1, Math.min(8, Math.floor((document.documentElement.clientWidth - 24) / 44)))
  wall.style.gridTemplateColumns = `repeat(${Math.ceil(n / Math.ceil(n / room))}, minmax(0, 1fr))`
}
addEventListener('resize', () => { const w = document.querySelector('.wall'); if (w) fitWall(w) })
/** 手上的卡，或者上次做过的卡，点了直接打开。 */
function jobRow(b) {
  const c = ui.board.cards.find((x) => x.id === b.card), done = c ? null : ui.board.recent.find((x) => x.people.some((p) => p.who === b.name && p.state === 'done'))
  const x = c ?? done
  return x && [h('dt', '', c ? '手上' : '上次做'), h('dd', '', btn('text', x.title, () => openCard(x.id), 'job'), h('span', 'soft', ` ${c ? `${c.percent}%` : x.status}`))]
}
/** 头像的悬停提示。重画后头像换了新节点，按名字找回来，内容跟着更新。已经点开的，下面有详情，不再提示。 */
function showTip(name) {
  const tip = $('tip'), at = name && [...document.querySelectorAll('.wall button')].find((x) => x.dataset.key === name), b = at && name !== ui.bot && ui.board.bots.find((x) => x.name === name)
  ui.tip = b ? name : null; tip.hidden = !b || ui.board.partial || dragging || $('home').hidden
  if (tip.hidden) return
  const m = ui.board.models.bots[name]
  patch(tip, [h('p', '', h('b', '', name), ` ${WORD(b)}${b.doing ? `：${b.doing}` : ''}`), ...(m ? [h('p', 'soft', `${m.cli}，${m.name}`)] : [])])
  const r = at.getBoundingClientRect(), wide = document.documentElement.clientWidth
  tip.style.left = `${Math.max(8, Math.min(r.left + r.width / 2 - tip.offsetWidth / 2, wide - tip.offsetWidth - 8))}px`
  tip.style.top = `${r.bottom + 4}px`
}
const tipAt = (e) => e.target.closest('.wall button')?.dataset.key ?? null
$('team').addEventListener('pointerover', (e) => { if (e.pointerType !== 'touch') showTip(tipAt(e)) })
$('team').addEventListener('pointerleave', () => showTip(null))
$('team').addEventListener('pointerdown', () => showTip(null))
$('team').addEventListener('focusin', (e) => { if (e.target.matches(':focus-visible')) showTip(tipAt(e)) })
$('team').addEventListener('focusout', () => showTip(null))
addEventListener('scroll', () => showTip(null), { passive: true })
/** 自己新建的 bot：写一句它负责什么，就登记进团队，Alex管家 会派活给它。 */
function joinSheet(b) {
  const what = line(b.joined ? b.role : '', '比如：整理客户反馈，写成需求')
  what.maxLength = 100
  const done = async (name, input, said) => {
    const r = await ask(name, { name: b.name, ...input })
    toast(r.failed.length ? `${said}，但 ${r.failed.join('、')} 的说明没写成，再保存一次试试` : said, r.failed.length > 0); refresh()
  }
  sheet({ title: b.joined ? `${b.name}负责什么？` : `让${b.name}加入团队`, action: b.joined ? '保存' : '加入团队', keep: true, body: [label('负责什么', what),
    h('p', 'soft', 'Alex管家 按这句话派活给它。新开的聊天才知道，已经开着的不变。'),
    b.joined && btn('text t-red', '移出团队', async () => { try { await done('bot.leave', {}, `${b.name}已移出团队`); $('sheet').close() } catch (e) { toast(e.message, true) } })],
    run: () => done('bot.join', { duty: what.value }, b.joined ? '已保存' : `${b.name}已加入团队`) })
  what.focus()
}
function teamNode(bots, models) {
  const open = bots.find((b) => b.name === ui.bot)
  const yours = (b) => b.state === 'waiting' || (b.state === 'queued' && b.approve)
  const face = (b) => { const m = models.bots[b.name]; return h('span', 'face-box', badge(b, 'face'), m && logo(m.cliIcon, m.cli, `cli${models.pools[m.pool]?.off ? ' off' : ''}`)) }
  const wall = h('div', 'wall', bots.map((b) => btn(`${b.state}${yours(b) ? ' yours' : ''}${b === open ? ' sel' : ''}`, [face(b), h('span', '', b.name.replace(/^(Alex)管家$/, '$1'))], pick(b), b.name, { 'aria-expanded': String(b === open), 'aria-label': `${b.name}，${b.state === 'idle' ? '空闲' : `${WORD(b)}，${b.doing}`}` })))
  fitWall(wall); dragWall(wall, bots)
  return [wall,
    open && ui.board.partial && byId(open.name, h('div', 'list', h('p', 'soft pad bot-row', '正在读取'))),
    open && !ui.board.partial && byId(open.name, h('div', 'list', h('div', 'bot-row', h('div', 'between', h('p', '', h('b', '', open.name), ` ${open.state === 'idle' ? '现在空闲' : `${WORD(open)}：${open.doing}`}`), btn('text', '收起', pick(open), 'botclose')),
      open.percent !== null && bar(open.percent, yours(open) ? 't-amber' : '', `${open.name} 手上的卡`),
      h('dl', '', h('dt', '', '负责'), h('dd', '', open.role, open.joined && [' ', btn('text', '修改', () => joinSheet(open), 'joinedit', { 'aria-label': `修改${open.name}负责什么` })]), open.duty.length > 0 && [h('dt', '', '流程里'), h('dd', '', open.duty.join('、'))], jobRow(open), h('dt', '', '上次说'), h('dd', '', open.said || '还没有记录', open.last && h('span', 'soft', ' ', timer(open.last, '', '前')))),
      open.extra && !open.joined && h('div', 'join', h('p', 'soft', '加入后，Alex管家 会派活给它，搬到另一台电脑也会带上它。'), h('div', 'row', btn('main', '加入团队', () => joinSheet(open), 'join')))),
      botModel(open, models.bots[open.name], models.pools, models.options))) ].flat(9).filter(Boolean)
}

const section = (title, ...kids) => h('section', '', h('h2', '', title), kids)
/** 每个页签里有哪些卡；详情页的上一张、下一张也按这个顺序。 */
function cardsIn(view, d = ui.board) {
  if (view === '已结束') return d.recent
  if (view === '待处理') return d.cards.filter(isMine)
  const rest = d.cards.filter((c) => !isMine(c)), needs = [...new Set(rest.filter((c) => c.need).map((c) => c.need))]
  return [...rest.filter((c) => !c.need), ...needs.flatMap((n) => d.cards.filter((c) => c.need === n))]
}
/** 没有开发卡、但正在跑的：bot 自己的聊天，或者专案里别的会话。点 bot 的那行，在上面看他的详情。 */
function workRow(w) {
  const b = ui.board.bots.find((x) => x.name === w.who)
  const kids = [b ? badge(b, 'mid') : badge({ who: w.agent === 'claude' ? 'Claude' : w.agent === 'antigravity' ? 'Gemini' : w.agent }, 'mid'),
    h('div', 'lead', h('h3', '', w.title), h('p', 'now', h('b', w.waiting ? 'wants' : 'runs', w.waiting ? '等你回应' : b ? `${w.who} 在聊天里做` : `在专案 ${w.project} 里做`), w.at && timer(w.at, '，', '前更新')), w.said && h('p', 'soft clamp', w.said))]
  return byId(w.id, b ? btn('gone work', kids, () => { if (ui.bot !== w.who) ui.bot = w.who; draw(true); scrollTo(0, 0) }, w.id) : h('div', 'gone work still', kids))
}
function listView(d) {
  const cards = cardsIn(ui.view, d), working = d.working ?? []
  if (ui.view === '待处理') {
    // 默认展开第一张，处理完自动换下一张；自己收起的就不再打开。
    if (ui.open !== null && !cards.some((c) => c.id === ui.open)) ui.open = cards[0]?.id
    return [cards.length ? h('div', 'list', cards.map(cardNode)) : h('p', 'empty', d.cards.length ? '没有要你处理的。做完或卡住了会出现在这里。' : '现在没有开发卡。跟 Alex管家 说需求，就会出现在这里。')]
  }
  if (ui.view === '已结束') return endedView(cards)
  const solo = cards.filter((c) => !c.need), needs = [...new Set(cards.filter((c) => c.need).map((c) => c.need))]
  if (d.partial && !cards.length) return [waitRows(2)]
  const chats = working.length > 0 && byId('working', h('div', 'list', working.map(workRow)))
  return cards.length || chats ? [chats, solo.length > 0 && byId('solo', h('div', 'list', solo.map(cardNode))), ...needs.map((n) => groupNode(n, d.cards.filter((c) => c.need === n), d.recent))].filter(Boolean) : [h('p', 'empty', '现在没有 bot 在做事。')]
}

/** 结束的卡按结果分两组：先看做成了什么，再看哪些没做、为什么。 */
function endedNode(c) {
  const p = c.people.find((x) => x.step === '写代码') ?? c.people[0], secs = c.people.reduce((n, x) => n + x.secs, 0), ok = c.status === '已合并'
  const meta = [`${dayOf(c.updated)} ${clock(c.updated)}`, ok ? null : `停在${c.steps[c.now] === '你批准' ? '等你批准' : c.steps[c.now]}`, secs > 0 && `模型跑了 ${spent(secs)}`].filter(Boolean).join('，')
  return btn(`gone ended${ok ? '' : ' dropped'}`, [badge(p, 'mid'), h('div', 'lead', h('h3', '', c.title), h('p', 'soft', meta), !ok && h('p', c.why ? 'why' : 'soft', c.why ? `原因：${c.why}` : '没写原因'))], () => openCard(c.id), c.id)
}
function endedView(cards) {
  if (!cards.length) return [h('p', 'empty', '最近 7 天没有结束的卡。')]
  return ['已合并', '已取消'].map((s) => [s, cards.filter((c) => c.status === s)]).filter(([, l]) => l.length).map(([s, l]) => byId(s, h('section', 'ended-box', h('h2', '', s, h('span', 'soft', ` ${l.length}`)), h('div', 'list', l.map(endedNode)))))
}

/* ---------- 详情 ---------- */
/** 时间线：最新的在最上面，按天分段。rows 每项 { at, id, cls, body, st }，已按新到旧排好。 */
const dayOf = (ms) => { const n = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(ms).setHours(0, 0, 0, 0)) / 864e5); return n === 0 ? '今天' : n === 1 ? '昨天' : new Date(ms).toLocaleDateString('zh-CN', { month: 'long', day: 'numeric' }) }
const waited = (ms) => { const m = Math.round(ms / 6e4); return m < 60 ? `${m} 分钟` : `${Math.round(m / 60)} 小时` }
function timeline(rows) {
  const days = []
  for (const r of rows) { const day = dayOf(r.at); if (days.at(-1)?.day !== day) days.push({ day, rows: [] }); days.at(-1).rows.push(r) }
  return days.map(({ day, rows: list }) => [
    (days.length > 1 || day !== '今天') && byId(`day${day}`, h('p', 'day', day)),
    byId(`tl${day}`, h('ol', 'tl', list.flatMap((r, i) => {
      const next = list[i + 1], idle = next ? r.at - next.at : 0
      return [byId(r.id, h('li', r.cls, r.fold ? h('span') : h('time', '', clock(r.at)), h('i'), r.body, r.st && h('span', 'st', r.st))),
        idle >= 10 * 6e4 && byId(`gap${r.id}`, h('li', 'gap', h('span'), h('i'), h('span', 'soft', `隔了 ${waited(idle)}`)))]
    }))) ])
}
const moodOf = (x) => (/没通过|没过|打回|卡住|失败|冲突|中断|没有/.test(x) ? 'bad' : /通过|已合并|同意/.test(x) ? 'good' : '')
/** 流程走到哪一步是大圆点，两步之间的具体动作是小圆点；动作多了收起来，点开再看。 */
function tabNow(d) {
  const quiet = d.live && !d.actions.some((a) => a.at >= d.since - 5000)
  const steps = d.history.map((x, n) => ({ at: x.at, id: `h${n}`, cls: `mile ${moodOf(x.x)}`, body: h('p', '', x.x) })).reverse()
  const acts = d.actions.map((a) => ({ at: a.at, id: `a${a.at}${a.text}`, act: true, cls: a.running ? 'run' : '', body: h('div', '', h('p', `k-${a.kind}`, a.text), a.detail && h('code', '', a.detail)), st: a.running ? '进行中' : a.by }))
  const all = [...steps, ...acts].sort((a, b) => b.at - a.at), rows = []
  for (let i = 0; i < all.length;) {
    if (!all[i].act) { rows.push(all[i++]); continue }
    let j = i; while (all[j]?.act) j++
    const seg = all.slice(i, j), key = `fold${all[j]?.id ?? ''}`, open = seg.length <= 5 || ui.more?.includes?.(key)
    rows.push(...(open ? seg : seg.slice(0, 3)))
    if (!open) rows.push({ at: seg.at(-1).at, id: key, fold: true, cls: 'fold', body: btn('text', `还有 ${seg.length - 3} 个动作`, () => { ui.more = [...(ui.more || []), key]; draw(true) }, key) })
    i = j
  }
  return [
    quiet && h('p', 'note', `${d.people[d.now]?.who ?? '模型'} 做完这一步才会给出动作记录，期间可以在“改动”里看文件变化。`),
    rows.length ? timeline(rows) : h('p', 'empty', '还没有记录。')
  ]
}
function diffNode(p) {
  if (!p) return h('p', 'soft pad', '正在读取')
  if (p.error) return h('p', 'pad', p.error)
  if (p.binary) return h('p', 'soft pad', '这个文件不是文本，没法逐行看。')
  return h('div', 'diff', diffLines(ui.detail, p), p.more ? h('p', 'soft pad', `还有 ${p.more} 行没显示`) : null)
}
const fileCells = (f) => [h('span', '', h('b', '', short(f.file)), h('small', '', f.file.split('/').slice(0, -1).join('/'))), h('span', 'num', f.add === null ? '新文件' : [h('span', 'add', `+${f.add}`), ' ', h('span', 'del', `−${f.del}`)])]
function tabFiles(d) {
  return [
    overlapNote(d, true),
    canNote(d) && d.files.length > 0 && h('p', 'soft hint', '打开文件，点哪一行就能给哪一行写意见，打回时一起发。'),
    d.files.length ? h('div', 'files', d.files.map((f) => {
      const open = ui.file === f.file
      return byId(f.file, h('div', '', btn('file', fileCells(f), () => openFile(d.id, open ? null : f.file), f.file, { 'aria-expanded': String(open) }), open && diffNode(ui.patch)))
    })) : h('p', 'empty', '还没有改动文件。')
  ]
}
const VIA = { DeepSeek: 'OpenCode', Gemini: 'Antigravity', Claude: 'Claude Code' }
/** 谁做了哪一步，时间花在谁身上。顺序和上面的进度条一致。 */
function tabWho(d) {
  const job = { 定范围: '定范围', 写代码: '写代码、自己测试', 审查: '审查代码', 审外观: '审页面外观', 验收: '验收整个需求', 你批准: '批准合并' }
  const st = (p) => (p.state === 'done' ? (p.secs ? spent(p.secs) : '已完成') : p.state === 'todo' ? '还没开始' : d.status === '卡住' ? '卡在这里' : d.status === '已取消' ? '停在这里' : p.step === '你批准' ? '等你' : '进行中')
  const secs = d.people.reduce((n, p) => n + p.secs, 0), tokens = d.people.reduce((n, p) => n + p.tokens, 0), top = Math.max(1, ...d.people.map((p) => p.secs))
  const where = (p) => (p.session ? `在专案里${modelOf(p) ? `用 ${modelOf(p)}${VIA[modelOf(p)] ? `（${VIA[modelOf(p)]}）` : ''}` : ''}` : p.step !== '你批准' ? '在自己聊天里' : '')
  return [
    h('p', 'soft hint', `你提的需求，${d.need ? '汪参谋 拆的卡' : 'Alex管家 开的卡'}。${secs ? `模型一共跑了 ${spent(secs)}${tokens ? `，${wan(tokens)} token` : ''}。` : ''}`),
    h('ol', 'duty', d.people.map((p) => byId(p.step, h('li', p.state, badge(p, 'mid'), h('div', '',
      h('div', 'between', h('b', '', p.who ?? '开始时分配'), h('span', 'st', st(p))),
      h('p', 'soft', [job[p.step] ?? p.step, where(p)].filter(Boolean).join('，')),
      p.secs > 0 && h('div', 'spent', bar(Math.max(2, Math.round((p.secs / top) * 100)), '', `${p.who} 用时 ${spent(p.secs)}`), p.tokens > 0 && h('small', 'soft', `${wan(p.tokens)} token`))))))),
    d.worktree && [h('h2', '', '代码改在哪'), h('p', 'soft where', `这张卡专用的专案副本，不在任何 bot 自己的文件夹里：${d.worktree}`)],
    d.links.length > 0 && [h('h2', '', '有关联的卡'), h('div', 'gone-box', d.links.map((x) => btn(`gone ${TONE[x.status] ?? ''}`, [h('span', '', h('small', '', x.rel), x.title), endTag(x.status)], () => openCard(x.id), x.id)))],
    d.ask && [h('h2', '', '需求'), md(d.ask)]
  ]
}
/** 检查清单：没过的排最前面并展开，过了的收起来，点一下看全部。 */
function tabChecks(d) {
  const who = (step) => d.people.find((p) => p.step === step)?.who, tailOf = (s) => (s ?? '').trim().split('\n').at(-1)
  const list = [...d.checks.map((x, n) => ({ key: `cmd${n}`, ok: x.ok, title: x.title, brief: x.ok ? tailOf(x.tail) : '', full: [h('code', '', x.cmd), x.tail && h('pre', 'tail', x.tail)] })),
    d.review && { key: '审查', ok: d.review.pass, title: '代码审查', by: `${who('审查') ?? '审查'}（${d.review.by}）`, text: d.review.text },
    d.design && { key: '审外观', ok: !/^打回/.test(d.design.text), title: '审外观', by: who('审外观') ?? 'UI姐', text: d.design.text },
    ...d.outside.map((x) => ({ key: x.step, ok: x.pass, title: x.step, by: `${x.who}${x.by ? `（${x.by}）` : ''}`, text: x.text }))].filter(Boolean)
  if (!list.length) return [h('p', 'empty', '还没跑到测试。'), shotsBox(d)]
  const bad = list.filter((x) => !x.ok), ok = list.filter((x) => x.ok)
  return [
    h('h2', '', bad.length ? [h('span', 't-red', `${bad.length} 项没过`), ok.length > 0 && `，${ok.length} 项通过`] : `${ok.length} 项全部通过`),
    h('ul', 'result fold-list', [...bad, ...ok].map((x) => {
      const open = ui.checks[x.key] ?? !x.ok
      return byId(x.key, h('li', x.ok ? 'good' : 'bad', btn('check', [h('i'), h('span', '', h('b', '', x.title), x.by && h('span', 'soft', ` ${x.by}`), !open && (x.brief || x.text) && h('span', 'soft clamp', x.brief || x.text)), h('span', 'turn')], () => { ui.checks[x.key] = !open; draw(true) }, `check${x.key}`, { 'aria-expanded': String(open) }),
        open && h('div', 'full', x.full ?? h('p', 'ask', x.text || '没写说明。'))))
    })),
    shotsBox(d)
  ]
}
const TABS = { 结果: tabResult, 动态: tabNow, 改动: tabFiles, 分工: tabWho, 测试: tabChecks }

/** 等你批准的，先看“结果”。 */
const tabsOf = (d) => (d.status === '待批准' ? ['结果', '动态', '改动', '分工', '测试'] : ['动态', '改动', '分工', '测试'])
function pager(d) {
  const ids = cardsIn(ui.view).map((c) => c.id), i = ids.indexOf(d.id)
  if (i < 0 || ids.length < 2) return h('span', 'soft', d.id)
  const go = (n, label) => btn('', label, () => openCard(ids[n], ui.tab === '结果' ? undefined : ui.tab), `page${label}`, { disabled: !ids[n] })
  return h('div', 'row', go(i - 1, '上一张'), h('span', 'soft', `${i + 1}/${ids.length}`), go(i + 1, '下一张'))
}
function detailView(d) {
  if (!d) return [btn('back', '返回', goHome, 'back'), h('p', 'soft pad', '正在读取')]
  const job = busyJob(d), closed = ['已合并', '已取消'].includes(d.status)
  const v = d.preview, tabs = tabsOf(d), tab = tabs.includes(ui.tab) ? ui.tab : tabs[0]
  const acts = closed ? null : d.status === '待批准' ? [btn('drop', '丢弃', () => discard(d), 'drop', { disabled: !!job }), btn('', notesOf(d.id).length ? `打回（${notesOf(d.id).length} 条意见）` : '打回', () => reject(d), 'reject', { disabled: !!job }), btn('main yours', job ? JOB[job.action] : '批准合并', () => approve(d), 'approve', { disabled: !!job })]
    : d.status === '卡住' ? [btn('', '取消', () => cancel(d), 'cancel', { disabled: !!job }), btn('main', job ? JOB[job.action] : '重试', () => retry(d), 'retry', { disabled: !!job })]
      : [btn('', job && job.action !== 'say' ? JOB[job.action] : canSay(d) ? '取消' : '取消这张卡', () => cancel(d), 'cancel', { disabled: !!job }), canSay(d) && sayForm(d)]
  return [
    h('div', 'bar-top', btn('back', '返回', goHome, 'back'), pager(d)),
    h('div', `hero ${toneOf(d)}`, badge(holder(d), 'large'), h('div', 'lead', h('h1', '', d.title), stateLine(d), h('span', 'pct', `${d.percent}%，${d.id}`)), stepsRow(d), jobError(d), d.problem && h('p', 'note', d.problem)),
    d.canPreview && !closed && d.files.length ? h('div', 'try', h('div', '', h('b', '', v ? `${v.name}已启动` : '看实际效果'), h('p', 'soft', v ? v.url : `启动这张卡的${d.canPreview.name}页面`), (v?.note || d.canPreview.note) && h('p', 'soft', v?.note || d.canPreview.note)),
      h('div', 'row', v ? [btn('', '停止', async () => { await ask('preview.stop', { id: d.id }).catch((e) => toast(e.message, true)); await loadDetail(); draw(true) }, 'pstop'), btn('main', '打开', () => show(v.url), 'popen')] : btn('main', ui.starting === d.id ? '正在启动，约 10 秒' : '启动', () => preview(d), 'pstart', { disabled: ui.starting === d.id }))) : null,
    h('nav', 'tabs', tabs.map((t) => btn(tab === t ? 'sel' : '', t === '改动' && d.files.length ? `改动 ${d.files.length}` : t, () => { ui.tab = t; ui.more = false; loadShots(); draw(true) }, `tab${t}`, { 'aria-pressed': String(tab === t) }))),
    byId(`${d.id}${tab}`, h('div', 'pane', d.partial ? h('p', 'soft wait-text', '正在读取') : TABS[tab](d).flat(3).filter(Boolean))),
    acts && byId(`dock${d.id}`, h('div', 'dock', acts))
  ].filter(Boolean)
}

/* ---------- 用量 ---------- */
/** 每个账号一块：什么 CLI、跑哪些模型、还剩多少、谁在用。 */
function accounts({ models: m }) {
  const all = [...Object.entries(m.bots).flatMap(([bot, x]) => [x, x.live].filter(Boolean).map((o) => ({ ...o, bot }))), ...m.chains.flatMap((c) => c.list)]
  return Object.values(m.pools).map((p) => {
    const mine = all.filter((x) => x.pool === p.pool), kinds = [...new Map(mine.map((x) => [x.name, x])).values()], who = [...new Set(mine.map((x) => x.bot).filter(Boolean))]
    return h('div', 'acct', h('div', 'who-model', logo(mine[0].cliIcon, mine[0].cli), h('div', '', h('b', '', mine[0].cli), kinds.map((x) => h('span', 'kind', logo(x.icon, x.maker, 'mini'), [x.maker, x.name].filter(Boolean).join(' ')))),
      p.marked && btn('small', '现在恢复', async () => { try { await ask('pool.clear', { pool: p.pool }); toast(`${mine[0].cli} 已恢复使用`); refresh() } catch (e) { toast(e.message, true) } }, `pool${p.pool}`)),
      quota(p), h('p', 'soft', who.length ? `${who.join('、')}在用` : '现在没有 bot 用，只作备用'))
  })
}
const chainRow = (c, pools) => h('div', 'flow', h('p', '', c.title), h('ol', '', c.list.map((o) => h('li', o.label === c.now ? 'on' : pools[o.pool]?.off ? 'off' : '', logo(o.icon, o.maker, 'mini'), h('span', '', [o.name, thinks(o) && `强度${thinks(o)}`].filter(Boolean).join('，'))))))
function usageView(s, d) {
  if (d.partial) return [waitRows(4)]
  return [section('账号额度', h('div', 'panel', accounts(d))),
    d.models.chains.length ? section('专案里用哪个模型', h('div', 'panel', d.models.chains.map((c) => chainRow(c, d.models.pools)), h('p', 'soft next', '加粗的是现在会用的，前面的用完了自动换后面的。要改就点这个 bot，换他的默认模型或备用。审查尽量不用写代码的那个模型。'))) : null,
    ...statsView(s)].filter(Boolean)
}
function statsView(s) {
  if (!s) return [waitRows(4)]
  if (s.error) return [h('p', 'note t-red', s.error)]
  const w = s.week, max = Math.max(1, ...w.days.map((d) => d.tokens)), most = Math.max(1, ...w.models.map((m) => m.tokens), ...w.bots.map((b) => b.tokens)), top = Math.max(1, ...s.models.map((m) => m.tokens))
  const gone = s.drops.reduce((n, x) => n + x.n, 0)
  return [
    gone > 0 && section('最近 30 天为什么取消', h('div', 'panel', s.drops.map((x) => h('div', 'model', h('div', 'between', h('b', '', x.why), h('span', '', `${x.n} 张`)), bar(Math.round((x.n / gone) * 100), '', x.why))))),
    section('最近 7 天', h('div', 'panel', h('p', 'big', wan(w.card + w.bot), h('small', '', ' token')), h('p', 'soft', w.missing ? '只有专案里的开发和审查。bot 聊天的用量没读到。' : `专案 ${wan(w.card)}，bot 聊天 ${wan(w.bot)}。大部分是重读前文，走缓存，比新内容便宜得多。`),
      h('ol', 'days', w.days.map((d, n) => { const i = h('i'); i.style.height = `${Math.max(d.tokens ? 4 : 2, Math.round((d.tokens / max) * 84))}px`; return h('li', n === w.days.length - 1 ? 'today' : '', h('span', '', d.tokens ? wan(d.tokens) : ''), i, h('time', '', d.day.replace(/^0/, '').replace('-0', '-').replace('-', '/'))) })))),
    w.models.length > 0 && section('最近 7 天，各模型用了多少', h('div', 'panel', w.models.map((m) => h('div', 'model', h('div', 'between', h('b', 'named', LOGO[m.name] && logo(LOGO[m.name], m.name, 'mini'), m.name), h('span', '', wan(m.tokens))), bar(Math.round((m.tokens / most) * 100), '', `${m.name} 最近 7 天用量`),
      h('p', 'soft', [m.card && `专案 ${wan(m.card)}`, m.bot && `bot 聊天 ${wan(m.bot)}`].filter(Boolean).join('；')))))),
    w.bots.length > 0 && section('最近 7 天，各 bot 聊天用了多少', h('div', 'panel', w.bots.map((b) => h('div', 'model', h('div', 'between', h('b', '', b.name), h('span', '', wan(b.tokens))), bar(Math.round((b.tokens / most) * 100), '', `${b.name} 最近 7 天用量`),
      h('p', 'soft', `${b.models.join('、')}；调用 ${b.calls} 次，平均每次 ${wan(Math.round(b.tokens / b.calls))}`))),
      h('p', 'soft next', 'Orca 的自动整理不留记录，这里没算。'))),
    section('各模型在专案里的表现', h('div', 'panel', s.models.length ? s.models.map((m) => h('div', 'model', h('div', 'between', h('b', 'named', LOGO[m.name] && logo(LOGO[m.name], m.name, 'mini'), m.name), h('span', '', wan(m.tokens))), bar(Math.round((m.tokens / top) * 100), '', `${m.name} 用量`),
      h('p', 'soft', [m.dev && `写代码 ${m.dev} 张，${m.first} 张一次做对`, m.reviews && `审查 ${m.reviews} 次，打回 ${m.rejects} 次`].filter(Boolean).join('；')))) : h('p', 'soft', '还没有记录。'),
      s.cards ? h('p', 'soft next', `共 ${s.cards} 张卡，平均每张 ${wan(Math.round(s.tokens / s.cards))} token。${s.cards < 10 ? '卡还不多，数字仅供参考。' : ''}`) : null))
  ]
}
