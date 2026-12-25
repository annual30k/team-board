const ui = { view: null, open: undefined, board: null, stats: null, flow: null, card: null, detail: null, tab: '动态', bot: null, file: null, patch: null, more: false, zoom: null, shots: new Map(), faces: new Map(), seen: new Set(), notes: {}, checks: {}, seenAt: null, away: null, busy: null, starting: null, scroll: 0 }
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
  if (!d || d.partial || !['测试', '结果'].includes(ui.tab)) return
  for (const n of d.shots) {
    const k = `${d.id}/${n}`
    if (ui.shots.has(k)) continue
    ui.shots.set(k, null)
    ask('card.shot', { id: d.id, name: n }).then((r) => { ui.shots.set(k, r.src); draw(true) }).catch(() => ui.shots.delete(k))
  }
}
async function openFile(id, file) { ui.file = file; ui.patch = null; draw(true); await loadPatch(); draw(true) }
/** 列表上已有的先显示出来，细节读到了再补，不闪空白页。 */
const known = (id) => { const c = [...ui.board.cards, ...ui.board.recent].find((x) => x.id === id); return c ? { files: [], overlaps: [], actions: [], checks: [], outside: [], links: [], shots: [], review: null, design: null, ask: '', ...c, partial: true } : null }
async function openCard(id, tab) {
  if (!ui.card) ui.scroll = scrollY
  const first = known(id); tab ??= first?.status === '待批准' ? '结果' : '动态'
  Object.assign(ui, { card: id, detail: first, tab, file: null, patch: null, more: false, checks: {}, zoom: null })
  draw(true); scrollTo(0, 0); document.querySelector('#detail .back')?.focus({ preventScroll: true })
  await loadDetail()
  if (ui.card !== id) return
  if (tab === '改动' && ui.detail?.files[0]) { ui.file = (ui.detail.files.find((f) => !/\.(spec|test)\./.test(f.file)) ?? ui.detail.files[0]).file; await loadPatch() }
  loadShots(); draw(true)
}
function goHome() {
  const from = ui.card
  ui.card = ui.detail = null
  draw(true); scrollTo(0, ui.scroll)
  document.querySelector(`#list [data-key="${CSS.escape(from ?? '')}"]`)?.focus({ preventScroll: true })
}
addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('sheet').open) { if (ui.card) goHome(); else if (ui.flow) closeFlow() } })
/* 键盘：上下选卡，回车进详情，空格就地展开。 */
addEventListener('keydown', (e) => {
  if (!['ArrowDown', 'ArrowUp', 'Enter'].includes(e.key) || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey || e.isComposing || ui.card || ui.flow || $('sheet').open || $('list').hidden || $('home').hidden) return
  const at = document.activeElement
  if (e.key === 'Enter') { if (at?.matches('#list .line')) { e.preventDefault(); openCard(at.dataset.key) } return }
  if (!$('list').contains(at) && at !== document.body) return
  const all = [...$('list').querySelectorAll('.line, .gone')], i = all.indexOf(at.closest('article')?.querySelector('.line') ?? at)
  const to = all[i < 0 ? 0 : Math.max(0, Math.min(all.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))]
  if (to) { e.preventDefault(); to.focus({ preventScroll: true }); to.closest('article, .gone').scrollIntoView({ block: 'nearest' }) }
})
$('toflow').onclick = openFlow

const say = (id, text) => { if ($(id).textContent !== text) $(id).textContent = text }
function draw(force) {
  const d = ui.board
  if (!d || dragging) return
  // 做完或失败的操作只提示一次。
  for (const [id, j] of Object.entries(d.jobs)) {
    const k = `${id}${j.at}`
    if (['running', 'waiting'].includes(j.state) || ui.seen.has(k)) continue
    ui.seen.add(k)
    if (Date.now() - j.at < 15000) toast(j.state === 'done' ? ({ approve: '已合并到本地', reject: '已打回，正在修改', retry: '已重新开始', cancel: '已取消', discard: '已丢弃，分支和文件夹都删了', tick: '已续跑', say: '话带到了，做完手上这步就照着改' }[j.action] ?? '完成') : '操作没成功，原因写在卡上', j.state !== 'done')
  }
  const key = JSON.stringify([d.jobs, d.bots, d.working, d.models, d.cards, d.recent, d.notify, d.error, ui.detail, ui.stats, ui.patch, ui.flow, d.setup, ui.setup, d.partial, ui.away])
  if (force || (key !== shown && !pressing && !String(getSelection()))) {
    shown = key
    const tip = ui.tip, focus = document.activeElement?.dataset?.key
    const n = (f) => d.cards.filter(f).length
    const ok = n((c) => c.status === '待批准'), stuck = n((c) => c.status === '卡住' || c.stopped), going = n((c) => active(c) || c.status === '待验收')
    const yours = [ok && `${ok} 张等你批准`, stuck && `${stuck} 张卡住`].filter(Boolean).join('，')
    const chats = (d.working ?? []).length, asks = (d.working ?? []).filter((w) => w.waiting).length
    say('summary', yours || (going ? `${going} 张在做，不用你管` : asks ? `${asks} 件事等你回应` : chats ? `${chats} 件事在做，不用你管` : d.partial ? '正在读取' : '现在没有活'))
    say('sub', yours ? (going ? `另有 ${going} 张在做` : '没有别的在做') : going ? '做完会叫你' : chats ? asks ? '去那个 bot 的聊天里回一句' : '聊天里直接派的，没有开发卡' : d.partial ? '马上就好' : '跟 Alex管家 说一声就能开始')
    $('error').hidden = !d.error; say('error', d.error ?? '')
    const fresh = ['new', 'empty'].includes(d.setup.mode)
    $('setup').hidden = !fresh; if (fresh) patch($('setup'), setupView(d))
    patch($('notice'), [updateNote(d), awayNote()]); drawUndo(d)
    $('home').hidden = !!(ui.card || ui.flow) || fresh; $('detail').hidden = !ui.card; $('flow').hidden = !!ui.card || !ui.flow
    say('toflow', d.flow?.gone.length ? '流程缺人' : '流程分工'); $('toflow').classList.toggle('t-red', !!d.flow?.gone.length)
    if (fresh) { /* 还没装，只显示安装步骤 */ }
    else if (ui.flow && !ui.card) patch($('flow'), flowView(ui.flow))
    else if (ui.card) patch($('detail'), detailView(ui.detail))
    else {
      // 刚打开时先按读到的选，读全了再定一次；主人点过页签就不再替他换
      if (!ui.view || ui.guess) { ui.view = ok || stuck || (!d.cards.length && !chats) ? '待处理' : '进行中'; ui.guess = !!d.partial }
      const tabs = $('tabs'), count = { 待处理: ok + stuck, 进行中: d.cards.length - ok - stuck + chats }
      patch($('team'), teamNode(d.bots, d.models))
      patch(tabs, [...['待处理', '进行中', '已结束', '用量'].map((t) => btn(ui.view === t ? 'sel' : '', [t, count[t] ? h('span', t === '待处理' ? 'num yours' : 'num', String(count[t])) : null], async () => { ui.view = t; ui.guess = false; ui.open = t === '待处理' ? undefined : null; draw(true); if (tabs.getBoundingClientRect().top <= 0) scrollTo(0, tabs.offsetTop); if (t === '用量') { await loadStats(); draw(true) } }, `view${t}`, { 'aria-pressed': String(ui.view === t) })),
        btn(`bell${d.notify ? ' on' : ''}`, [h('span', '', '提醒'), h('i')], async () => { try { d.notify = (await ask('notify.set', { on: !d.notify })).on; toast(d.notify ? '待批准或卡住时会弹系统通知' : '不再弹系统通知'); draw(true) } catch (e) { toast(e.message, true) } }, 'bell', { role: 'switch', 'aria-label': '系统提醒', 'aria-checked': String(d.notify), title: '待批准或卡住时弹系统通知' })])
      $('list').hidden = ui.view === '用量'; $('usage').hidden = ui.view !== '用量'
      if (ui.view === '用量') patch($('usage'), usageView(ui.stats, d))
      else { glide($('list'), ui.shownView === ui.view, () => patch($('list'), listView(d))); ui.shownView = ui.view }
    }
    if (focus && document.activeElement === document.body) document.querySelector(`[data-key="${CSS.escape(focus)}"]`)?.focus({ preventScroll: true })
    showTip(tip)
  }
  tick()
}

/* 看不见时不刷新，回来马上刷；有活时 3 秒一次，空闲 12 秒一次。 */
const away = () => document.hidden || !innerWidth || !innerHeight
const busyNow = (b) => !b || b.partial || b.cards.some(active) || b.working?.length > 0 || b.bots.some((x) => x.state === 'working') || Object.values(b.jobs).some((j) => ['running', 'waiting'].includes(j.state)) || b.setup.mode === 'new' || b.setup.job?.state === 'running'
let timerId, turn = 0, compare = true
async function refresh() {
  clearTimeout(timerId)
  const me = ++turn, asked = Date.now()
  try {
    const [b] = await Promise.all([ask('board.get'), loadDetail(), ui.view === '用量' && !ui.card ? loadStats() : null, ui.detail?.live ? loadPatch() : null])
    if (me !== turn) return
    b.bots = keepOrder(b.bots, asked)
    const was = ui.board?.setup.job?.state
    ui.board = b
    if (was === 'running' && b.setup.job?.state === 'done') { b.setup.job.first ? setupDone(b.setup.job) : toast('工作流已更新，请开新聊天') }
    if (was === 'running' && b.setup.job?.state === 'failed') toast('没装成，原因写在页面上', true)
    await loadSetup()
    for (const x of b.bots) if (x.face && !ui.faces.has(x.name)) { ui.faces.set(x.name, null); ask('bot.face', { name: x.name }).then((r) => { ui.faces.set(x.name, r.src); draw(true) }).catch(() => ui.faces.delete(x.name)) }
    // 刚打开，或者藏起来一阵又回来：先和上次看到的比，再记下这次的
    await memo
    if (compare) { compare = false; whatsNew(b) }
    keepSeen(b)
    $('live').className = 'live'; say('live', '实时')
    loadShots(); draw()
  } catch (e) {
    $('live').className = 'live off'; $('live').textContent = '没连上'
    $('error').hidden = false; $('error').textContent = `读不到进度，正在重试：${e.message}`
    shown = ''
  }
  if (me === turn && !away()) timerId = setTimeout(refresh, busyNow(ui.board) ? 3000 : 12000)
}
let hid = away()
function wake() {
  if (away()) { hid = true; clearTimeout(timerId); return }
  if (!hid) return
  hid = false; compare = true
  refresh()
}
document.addEventListener('visibilitychange', wake); addEventListener('resize', wake)

const memo = ask('memo.get').then((m) => { ui.seenAt = m.seen; ui.notes = m.notes; draw(true) }).catch(() => {})
ask('board.fast').then((b) => { if (!ui.board) { ui.board = b; draw(true) } }).catch(() => {})
refresh()
