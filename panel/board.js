const ui = { view: null, open: undefined, board: null, stats: null, flow: null, card: null, detail: null, tab: '动态', bot: null, file: null, patch: null, more: false, zoom: null, shots: new Map(), faces: new Map(), seen: new Set(), scroll: 0 }
let shown = '', pressing = false
addEventListener('pointerdown', () => { pressing = true })
for (const e of ['pointerup', 'pointercancel', 'blur']) addEventListener(e, () => setTimeout(() => { pressing = false }, 60))

async function loadDetail() {
  const id = ui.card
  if (!id) return
  try { const d = await ask('card.detail', { id }); if (ui.card === id) ui.detail = d } catch (e) { if (ui.card === id && !ui.detail) { toast(e.message, true); goHome() } }
}
async function loadStats() { try { ui.stats = await ask('stats.get') } catch (e) { ui.stats ??= { error: e.message } } }
async function loadPatch() {
  const id = ui.card, file = ui.file
  if (!file) return
  let p
  try { p = await ask('card.patch', { id, file }) } catch (e) { p = { error: e.message } }
  if (ui.card === id && ui.file === file) ui.patch = p
}
function loadShots() {
  const d = ui.detail
  if (!d || ui.tab !== '测试') return
  for (const n of d.shots) {
    const k = `${d.id}/${n}`
    if (ui.shots.has(k)) continue
    ui.shots.set(k, null)
    ask('card.shot', { id: d.id, name: n }).then((r) => { ui.shots.set(k, r.src); draw(true) }).catch(() => ui.shots.delete(k))
  }
}
async function openFile(id, file) { ui.file = file; ui.patch = null; draw(true); await loadPatch(); draw(true) }
async function openCard(id, tab = '动态') {
  if (!ui.card) ui.scroll = scrollY
  Object.assign(ui, { card: id, detail: null, tab, file: null, patch: null, more: false, zoom: null })
  draw(true); scrollTo(0, 0)
  await loadDetail()
  if (ui.card !== id) return
  if (tab === '改动' && ui.detail?.files[0]) { ui.file = (ui.detail.files.find((f) => !/\.(spec|test)\./.test(f.file)) ?? ui.detail.files[0]).file; await loadPatch() }
  draw(true); document.querySelector('.back')?.focus({ preventScroll: true })
}
function goHome() {
  const from = ui.card
  ui.card = ui.detail = null
  draw(true); scrollTo(0, ui.scroll)
  document.querySelector(`#list [data-key="${CSS.escape(from ?? '')}"]`)?.focus({ preventScroll: true })
}
addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('sheet').open) { if (ui.card) goHome(); else if (ui.flow) closeFlow() } })
$('toflow').onclick = openFlow

function draw(force) {
  const d = ui.board
  if (!d || dragging) return
  // 做完或失败的操作只提示一次。
  for (const [id, j] of Object.entries(d.jobs)) {
    const k = `${id}${j.at}`
    if (j.state === 'running' || ui.seen.has(k)) continue
    ui.seen.add(k)
    if (Date.now() - j.at < 15000) toast(j.state === 'done' ? ({ approve: '已合并到本地', reject: '已打回，正在修改', retry: '已重新开始', cancel: '已取消', discard: '已丢弃，分支和文件夹都删了', tick: '已续跑' }[j.action] ?? '完成') : '操作没成功，原因写在卡上', j.state !== 'done')
  }
  const key = JSON.stringify([d.jobs, d.bots, d.models, d.cards, d.recent, d.notify, d.error, ui.detail, ui.stats, ui.patch, ui.flow, d.setup, ui.setup])
  if (force || (key !== shown && !pressing && !String(getSelection()))) {
    shown = key
    const tip = ui.tip, focus = document.activeElement?.dataset?.key, side = document.querySelector('.diff')?.scrollLeft
    const n = (f) => d.cards.filter(f).length
    const ok = n((c) => c.status === '待批准'), stuck = n((c) => c.status === '卡住' || c.stopped), going = n((c) => active(c) || c.status === '待验收')
    const yours = [ok && `${ok} 张等你批准`, stuck && `${stuck} 张卡住`].filter(Boolean).join('，')
    $('summary').textContent = yours || (going ? `${going} 张在做，不用你管` : '现在没有活')
    $('sub').textContent = yours ? (going ? `另有 ${going} 张在做` : '没有别的在做') : going ? '做完会叫你' : '跟 Alex管家 说一声就能开始'
    $('error').hidden = !d.error; $('error').textContent = d.error ?? ''
    const fresh = ['new', 'empty'].includes(d.setup.mode)
    $('setup').hidden = !fresh; if (fresh) $('setup').replaceChildren(...setupView(d))
    $('notice').replaceChildren(...[updateNote(d)].filter(Boolean))
    $('home').hidden = !!(ui.card || ui.flow) || fresh; $('detail').hidden = !ui.card; $('flow').hidden = !!ui.card || !ui.flow
    $('toflow').textContent = d.flow?.gone.length ? '流程缺人' : '流程分工'; $('toflow').classList.toggle('t-red', !!d.flow?.gone.length)
    if (fresh) { /* 还没装，只显示安装步骤 */ }
    else if (ui.flow && !ui.card) $('flow').replaceChildren(...flowView(ui.flow))
    else if (ui.card) $('detail').replaceChildren(...detailView(ui.detail))
    else {
      ui.view ??= ok || stuck || !d.cards.length ? '待处理' : '进行中'
      const tabs = $('tabs'), count = { 待处理: ok + stuck, 进行中: d.cards.length - ok - stuck }
      $('team').replaceChildren(...teamNode(d.bots, d.models))
      tabs.replaceChildren(...['待处理', '进行中', '已结束', '用量'].map((t) => btn(ui.view === t ? 'sel' : '', [t, count[t] ? h('span', t === '待处理' ? 'num yours' : 'num', String(count[t])) : null], async () => { ui.view = t; ui.open = t === '待处理' ? undefined : null; draw(true); if (tabs.getBoundingClientRect().top <= 0) scrollTo(0, tabs.offsetTop); if (t === '用量') { await loadStats(); draw(true) } }, `view${t}`, { 'aria-pressed': String(ui.view === t) })),
        btn(`bell${d.notify ? ' on' : ''}`, [h('span', '', '提醒'), h('i')], async () => { try { d.notify = (await ask('notify.set', { on: !d.notify })).on; toast(d.notify ? '待批准或卡住时会弹系统通知' : '不再弹系统通知'); draw(true) } catch (e) { toast(e.message, true) } }, 'bell', { role: 'switch', 'aria-label': '系统提醒', 'aria-checked': String(d.notify), title: '待批准或卡住时弹系统通知' }))
      $('list').hidden = ui.view === '用量'; $('usage').hidden = ui.view !== '用量'
      ui.view === '用量' ? $('usage').replaceChildren(...usageView(ui.stats, d)) : $('list').replaceChildren(...listView(d))
    }
    if (focus) document.querySelector(`[data-key="${CSS.escape(focus)}"]`)?.focus({ preventScroll: true })
    showTip(tip)
    if (side) { const x = document.querySelector('.diff'); if (x) x.scrollLeft = side }
  }
  tick()
}

let timerId, turn = 0
async function refresh() {
  clearTimeout(timerId)
  const me = ++turn, asked = Date.now()
  try {
    const [b] = await Promise.all([ask('board.get'), loadDetail(), ui.view === '用量' && !ui.card ? loadStats() : null, ui.detail?.live ? loadPatch() : null])
    b.bots = keepOrder(b.bots, asked)
    const was = ui.board?.setup.job?.state
    ui.board = b
    if (was === 'running' && b.setup.job?.state === 'done') { b.setup.job.first ? setupDone(b.setup.job) : toast('工作流已更新，请开新聊天') }
    if (was === 'running' && b.setup.job?.state === 'failed') toast('没装成，原因写在页面上', true)
    await loadSetup()
    for (const x of b.bots) if (x.face && !ui.faces.has(x.name)) { ui.faces.set(x.name, null); ask('bot.face', { name: x.name }).then((r) => { ui.faces.set(x.name, r.src); draw(true) }).catch(() => ui.faces.delete(x.name)) }
    $('live').className = 'live'; $('live').textContent = '实时'
    draw()
  } catch (e) {
    $('live').className = 'live off'; $('live').textContent = '没连上'
    $('error').hidden = false; $('error').textContent = `读不到进度，正在重试：${e.message}`
    shown = ''
  }
  if (me === turn) timerId = setTimeout(refresh, 3000)
}
refresh()
