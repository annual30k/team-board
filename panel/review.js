/* 批准前看结果、指着改、中途补话、丢弃能撤销、离开后有什么变化。 */
const canNote = (d) => ['待批准', '卡住'].includes(d.status) && !busyJob(d)
const notesOf = (id) => ui.notes[id] ?? []
async function setNotes(id, list) {
  ui.notes[id] = list; draw(true)
  try { await ask('memo.save', { notes: { [id]: list } }) } catch (e) { toast(`意见没存下来，关掉面板会丢：${e.message}`, true) }
}
const spot = (n) => (n.file ? `${short(n.file)} 第 ${n.line} 行` : `截图 ${n.shot}`)
/** 发给写代码的人看的：位置写清楚，他能直接找到。 */
const notesText = (id, list) => list.length ? `具体位置：\n${list.map((n, i) => `${i + 1}. ${n.file ? `${n.file} 第 ${n.line} 行${n.gone ? '（删掉的那行）' : ''}「${n.code}」` : `截图 ~/.orca/team/tasks/${id}-design-shots/${n.shot}，从左 ${n.x}%、从上 ${n.y}% 的位置`}：${n.text}`).join('\n')}` : ''
const allText = (c, note) => [note, notesText(c.id, notesOf(c.id))].filter(Boolean).join('\n\n')

/** 写一条意见。已经写过的位置，打开就是原来那条，能改能删。 */
function addNote(d, at, code) {
  const list = notesOf(d.id), i = list.findIndex((n) => (at.file ? n.file === at.file && n.line === at.line && !!n.gone === !!at.gone : n.shot === at.shot && n.x === at.x && n.y === at.y)), old = list[i]
  sheet({
    title: old ? '改这条意见' : '这里要怎么改', action: '记下', field: '比如：换成日期范围，默认本月', required: true, draft: old?.text,
    body: [h('p', 'soft', spot(at)), code && h('code', 'quote', code), old && btn('text t-red', '删掉这条', () => { $('sheet').close(); setNotes(d.id, list.filter((_, k) => k !== i)) })],
    run: (text) => { const n = { ...at, text }; if (at.file) n.code = code.slice(0, 120); setNotes(d.id, old ? list.map((x, k) => (k === i ? n : x)) : [...list, n]) }
  })
}
/** 打回和重试时，把记下的意见列出来，能删。 */
function notesBox(c) {
  const box = h('ol', 'notes')
  const paint = () => patch(box, notesOf(c.id).map((n, i) => h('li', '', h('div', '', h('span', 'soft', spot(n)), h('p', '', n.text)), btn('small', '删掉', () => { setNotes(c.id, notesOf(c.id).filter((_, k) => k !== i)); paint() }, null, { 'aria-label': `删掉第 ${i + 1} 条` }))))
  paint(); return box
}

/* ---------- 改动：点一行写意见 ---------- */
/** 给每行标上行号。删掉的行用旧行号，其余用新行号。 */
function numbered(lines) {
  let a = 0, b = 0
  return lines.map((t) => {
    const m = t.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)/)
    if (m) { a = +m[1]; b = +m[2]; return { t, hunk: true } }
    if (t[0] === '-') return { t, line: a++, gone: true }
    if (t[0] === '+') return { t, line: b++ }
    if (t[0] === '\\') return { t }
    a++; return { t, line: b++ }
  })
}
function diffLines(d, p) {
  const mine = notesOf(d.id).filter((n) => n.file === p.file), can = canNote(d), rows = numbered(p.lines)
  const pre = h('pre', can ? 'can' : '', rows.flatMap((r) => {
    const cls = r.hunk ? 'hunk' : { '+': 'plus', '-': 'minus' }[r.t[0]] ?? '', n = r.line && mine.find((x) => x.line === r.line && !!x.gone === !!r.gone)
    const s = h('span', `${cls || 'same'}${n ? ' noted' : ''}`, r.hunk ? r.t.replace(/^@@.*?@@ ?/, '') || ' ' : r.t || ' ')
    if (r.line) { s.dataset.line = r.line; if (r.gone) s.dataset.gone = 1 }
    return n ? [s, h('span', 'said', n.text)] : [s]
  }))
  if (can) pre.onclick = (e) => {
    const s = e.target.closest('[data-line]')
    if (s && !String(getSelection())) addNote(d, { file: p.file, line: +s.dataset.line, ...(s.dataset.gone && { gone: true }) }, s.textContent.slice(1).trim())
  }
  return pre
}

/* ---------- 截图：放大后点图上的位置 ---------- */
function shotsBox(d) {
  if (!d.shots.length) return null
  return h('div', 'shots', d.shots.map((n) => {
    const src = ui.shots.get(`${d.id}/${n}`), big = ui.zoom === n, mine = notesOf(d.id).filter((x) => x.shot === n)
    const box = (cls, ...kids) => { const x = h('div', cls, kids); x.dataset.id = n; return x }
    if (!src) return box('shot wait')
    const img = Object.assign(h('img'), { src, alt: `UI姐 的截图 ${n}` }), zoom = () => { ui.zoom = big ? null : n; draw(true) }
    if (!big) return box('shot', btn('pic', [img, mine.length > 0 && h('b', 'count', `${mine.length} 条意见`)], zoom, null, { 'aria-label': `放大截图 ${n}` }))
    const pin = (e) => { const r = e.currentTarget.getBoundingClientRect(), at = (v, a, size) => Math.round(((v - a) / size) * 100); e.detail && addNote(d, { shot: n, x: at(e.clientX, r.left, r.width), y: at(e.clientY, r.top, r.height) }) }
    return box('shot big', h('div', 'between', h('span', 'soft', canNote(d) ? '点图上要改的地方，写意见' : n), btn('text', '缩小', zoom)),
      h('div', 'canvas', btn('pic', img, canNote(d) ? pin : zoom, null, { 'aria-label': canNote(d) ? '点要改的位置' : '缩小截图' }),
        mine.map((x, i) => { const p = btn('pin', String(i + 1), () => addNote(d, { shot: n, x: x.x, y: x.y }), null, { title: x.text, 'aria-label': `第 ${i + 1} 条：${x.text}` }); p.style.left = `${x.x}%`; p.style.top = `${x.y}%`; return p })))
  }))
}

/* ---------- 结果：批准前一屏看完 ---------- */
const plainWant = (t) => (t ?? '').replace(/^#+\s*/gm, '').replace(/\n{2,}/g, '\n').trim()
function tabResult(d) {
  const ok = d.checks.filter((x) => x.ok).length, bad = d.checks.length - ok
  const row = (good, title, text, go) => h('li', good ? 'good' : good === null ? 'bad mild' : 'bad', h('i'), h('div', '', h('b', '', title), text && h('p', 'soft clamp', text)), go && btn('text', '细看', go, null, { 'aria-label': `细看${title}` }))
  const see = (tab, key) => () => { ui.tab = tab; if (key) ui.checks[key] = true; loadShots(); draw(true) }
  const clash = (d.overlaps ?? []).filter((o) => o.conflict !== false)
  return [
    h('p', 'want', plainWant(d.ask) || d.title),
    shotsBox(d),
    h('ul', 'result',
      d.checks.length ? row(!bad, bad ? `${bad} 项测试没过` : `${ok} 项测试通过`, bad ? d.checks.find((x) => !x.ok).title : '', see('测试')) : row(false, '没有测试记录', '', null),
      d.review && row(d.review.pass, `审查${d.review.pass ? '通过' : '打回'}，${d.people.find((p) => p.step === '审查')?.who ?? ''}（${d.review.by}）`, d.review.text, see('测试', '审查')),
      d.design && row(!/^打回/.test(d.design.text), `审外观，${d.people.find((p) => p.step === '审外观')?.who ?? 'UI姐'}`, d.design.text, see('测试', '审外观')),
      d.outside.map((x) => row(x.pass, `${x.step}${x.pass ? '通过' : '打回'}，${x.who}`, x.text, see('测试', x.step))),
      row(clash.some((o) => o.conflict) ? false : clash.length ? null : true, clash.some((o) => o.conflict) ? '合并时会冲突' : clash.length ? '有别的改动碰到同一个文件' : '和别的改动没有冲突', clash.length ? '' : `合并到本地 ${d.base}，不会推送`, null)),
    clash.length > 0 && overlapNote(d),
    h('h2', '', filesLine(d) ?? '没有改动文件'),
    d.files.length > 0 && h('div', 'files', d.files.slice(0, 6).map((f) => btn('file', fileCells(f), () => { ui.tab = '改动'; openFile(d.id, f.file) }, f.file)), d.files.length > 6 && btn('file', h('span', 'soft', `还有 ${d.files.length - 6} 个文件`), see('改动'), 'morefiles'))
  ]
}

/* ---------- 中途补一句话 ---------- */
const canSay = (d) => !d.talk && (d.live || d.status === '待做')
function sayForm(d) {
  const input = h('input'), job = busyJob(d)
  Object.assign(input, { type: 'text', placeholder: '补一句话，做完手上这步就照着改', maxLength: 2000 }); input.setAttribute('aria-label', '给正在做的人补一句话')
  const form = h('form', 'say', input, btn('main', job?.action === 'say' ? '正在传话' : '发送', (e) => e.currentTarget.form.requestSubmit(), 'say', { disabled: !!job }))
  form.onsubmit = async (e) => {
    e.preventDefault()
    const box = e.currentTarget.querySelector('input'), note = box.value.trim()
    if (!note || busyJob(d)) return box.focus()
    try { await ask('card.act', { action: 'say', id: d.id, note }); box.value = ''; refresh() } catch (x) { toast(x.message, true) }
  }
  return form
}

/* ---------- 取消和丢弃的原因 ---------- */
const WHYS = ['不需要了', '方向不对', '做得不好', '只是试一下']
/** 点一个原因就行，也可以再写几句。 */
function whyBox() {
  const box = h('div', 'whys'), it = { box, why: '' }
  const paint = () => patch(box, WHYS.map((w) => btn(`chip${it.why === w ? ' sel' : ''}`, w, () => { it.why = it.why === w ? '' : w; paint() }, w, { 'aria-pressed': String(it.why === w) })))
  paint(); it.text = (note) => [it.why, note].filter(Boolean).join('，'); return it
}

/* ---------- 丢弃后 10 秒内能撤销 ---------- */
function drawUndo(d) {
  const list = Object.entries(d.jobs).filter(([, j]) => j.state === 'waiting')
  $('undo').hidden = !list.length
  patch($('undo'), list.map(([id, j]) => {
    const left = h('b', '', secs(j.until)); left.dataset.until = j.until
    const row = h('div', '', h('span', '', d.cards.find((c) => c.id === id)?.title ?? id), left, btn('', '撤销', async () => { try { await ask('card.undo', { id }); toast('没有丢弃，卡还在') } catch (e) { toast(e.message, true) } refresh() }, `undo${id}`))
    row.dataset.id = id; return row
  }))
  clearInterval(ui.count); if (list.length) ui.count = setInterval(tick, 500)
}

/* ---------- 离开后的变化 ---------- */
const AWAY = 10 * 6e4
const statuses = (b) => Object.fromEntries([...b.cards, ...b.recent].map((c) => [c.id, c.status]))
/** 和上次看到的比。离开不到 10 分钟不提。 */
function whatsNew(b) {
  const seen = ui.seenAt
  if (!seen || Date.now() - seen.at < AWAY) return
  const now = [...b.cards, ...b.recent].filter((c) => seen.cards[c.id] !== c.status && (seen.cards[c.id] || c.updated > seen.at)), n = (s) => now.filter((c) => c.status === s).length
  const words = [['已合并', '合并'], ['待批准', '做完等你批准'], ['卡住', '卡住'], ['已取消', '取消']].filter(([s]) => n(s)).map(([s, w]) => (s === '待批准' ? `${n(s)} 张${w}` : `${w} ${n(s)} 张`))
  if (words.length) ui.away = { from: seen.at, text: words.join('，'), view: n('待批准') || n('卡住') ? '待处理' : '已结束' }
}
function keepSeen(b) {
  const cards = statuses(b), old = ui.seenAt
  if (away() || (old && Date.now() - old.at < 6e4 && JSON.stringify(old.cards) === JSON.stringify(cards))) return
  ui.seenAt = { at: Date.now(), cards }
  ask('memo.save', { seen: ui.seenAt }).catch(() => {})
}
const awayNote = () => ui.away && h('div', 'try away', h('div', '', h('b', '', ui.away.text), h('p', 'soft', `你不在的 ${ago(ui.away.from)}里`)),
  h('div', 'row', btn('', '知道了', () => { ui.away = null; draw(true) }, 'awayok'), btn('main', '去看', () => { ui.view = ui.away.view; ui.open = ui.view === '待处理' ? undefined : null; ui.away = null; draw(true) }, 'awaygo')))
