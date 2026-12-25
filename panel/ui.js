// 小工具：建节点、时间、头像、弹层、提示。
const $ = (id) => document.getElementById(id)
const h = (tag, cls, ...kids) => {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  n.append(...kids.flat(9).filter((k) => k !== null && k !== undefined && k !== '' && k !== false))
  return n
}
const btn = (cls, label, onclick, key, props = {}) => {
  const n = h('button', cls, label)
  n.type = 'button'; n.onclick = onclick
  if (key) n.dataset.key = key
  for (const [k, v] of Object.entries(props)) k in n ? (n[k] = v) : n.setAttribute(k, v)
  return n
}
const ago = (ms) => {
  const m = Math.floor((Date.now() - ms) / 6e4)
  return m < 1 ? '不到 1 分钟' : m < 60 ? `${m} 分钟` : m < 1440 ? `${Math.floor(m / 60)} 小时` : `${Math.floor(m / 1440)} 天`
}
const sinceText = ({ since, before, after }) => (before === '，' && Date.now() - since < 6e4 ? '，刚开始' : before + ago(+since) + after)
const timer = (since, before, after) => { const s = h('span', '', sinceText({ since, before, after })); Object.assign(s.dataset, { since, before, after }); return s }
const secs = (until) => `${Math.max(0, Math.ceil((until - Date.now()) / 1000))} 秒后丢弃`
const tick = () => document.querySelectorAll('[data-since], [data-until]').forEach((n) => { const t = n.dataset.until ? secs(+n.dataset.until) : sinceText(n.dataset); if (n.textContent !== t) n.textContent = t })
const clock = (ms) => new Date(ms).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
const wan = (n) => (n >= 1e4 ? `${Math.round(n / 1e4)} 万` : String(n))
const spent = (s) => (s < 60 ? `${s} 秒` : `${Math.round(s / 60)} 分钟`)
const short = (f) => f.split('/').pop()

function bar(percent, tone, label) {
  const i = h('i'); i.style.width = `${percent}%`
  const b = h('div', `bar ${tone}`, i)
  for (const [k, v] of Object.entries({ role: 'progressbar', 'aria-label': label, 'aria-valuenow': percent, 'aria-valuemin': 0, 'aria-valuemax': 100 })) b.setAttribute(k, v)
  return b
}
/** 头像：bot 用照片，专案里的模型用缩写，你是暖黄底的人像。 */
const MARK = { 脚本: '脚本' }
/** 公司和 CLI 的标志，都放在白底上，白天黑夜一样清楚。没有标志的用公司名第一个字。 */
const FILE = { antigravity: 'antigravity.png' }
const LOGO = { DeepSeek: 'deepseek', Gemini: 'gemini', Claude: 'claude' }
function logo(icon, name, cls = '') {
  if (!icon) return h('span', `logo ${cls}`, name?.[0] ?? '?')
  const i = h('img'); i.src = `./icons/${FILE[icon] ?? `${icon}.svg`}`; i.alt = name ?? ''
  const n = h('span', `logo ${cls}`, i); n.title = name ?? ''; return n
}
function badge(p, size = '') {
  if (p.img) { const i = h('img', `badge ${size}`); i.src = `./avatars/${p.img}.jpg`; i.alt = p.who ?? p.name ?? ''; return i }
  const face = ui.faces.get(p.who ?? p.name)
  if (face) { const i = h('img', `badge ${size}`); i.src = face; i.alt = p.who ?? p.name; return i }
  const first = (p.who ?? p.name)?.split('、').at(-1)
  if (first === '你') { const i = h('img', `badge you ${size}`); i.src = './avatars/you.svg'; i.alt = '你'; return i }
  if (LOGO[first]) return logo(LOGO[first], first, `badge ${size}`)
  const n = h('span', `badge ${first ? 'model' : 'none'} ${size}`, first ? MARK[first] ?? first[0] : '')
  n.title = p.who ?? '开始时分配'
  return n
}

/** 还没读到时的占位：灰色的行，看得出在加载。 */
const waitRows = (n = 3) => h('div', 'list wait', Array.from({ length: n }, () => h('div', '', h('i'), h('span', '', h('i'), h('i')))))

let toastTimer
function toast(text, bad) {
  $('toast').className = `show${bad ? ' bad' : ''}`; $('toast').textContent = text
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').className = '' }, bad ? 7000 : 3500)
}

/** 确认弹层。field 有值时带输入框；run 失败时留在弹层里，输入的内容不丢。 */
/** 点框外就关。keep 的弹框改过东西以后不关，免得误点丢了，只提醒一句。loading 是先弹出来，内容还在读。 */
function sheet({ title, body, field, draft, required, action, danger, yours, keep, loading, run }) {
  const d = $('sheet'), t = h('h2', '', title); t.id = 'sheet-title'
  const input = field ? h('textarea') : null, err = h('p', 'err'); err.hidden = true
  if (input) { input.rows = 4; input.value = draft ?? ''; input.placeholder = field; input.setAttribute('aria-label', field) }
  const go = btn(`main ${danger ? 'danger' : ''} ${yours ? 'yours' : ''}`, action, async () => {
    const note = input?.value.trim() ?? ''
    if ((typeof required === 'function' ? required() : required) && !note) { err.textContent = '先写一句要改什么。'; err.hidden = false; input.focus(); return }
    go.disabled = true; go.textContent = '正在提交'
    try { await run(note); d.close() } catch (e) { err.textContent = e.message; err.hidden = false; go.disabled = false; go.textContent = action }
  })
  if (input) input.onkeydown = (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !e.isComposing) go.click() }
  d.replaceChildren(t, ...[body].flat(9).filter(Boolean), ...(input ? [input] : []), err, h('div', 'row', btn('', '返回', () => d.close()), go))
  go.disabled = !!loading
  let dirty = false, down = false
  const outside = (e) => { const r = d.getBoundingClientRect(); return e.target === d && (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) }
  d.oninput = d.onchange = () => { dirty = true }
  d.onpointerdown = (e) => { down = outside(e) } // 在框里按下、拖到框外松手的，不算点框外
  d.onclick = (e) => {
    if (e.target.closest('button') && !e.target.closest('dialog > .row')) dirty = true
    if (!down || !outside(e) || (go.disabled && !loading)) return
    if (keep && dirty) { err.textContent = `改动还没保存。要保存点“${action}”，不要了点“返回”。`; err.hidden = false } else if (!input?.value) d.close()
  }
  if (!d.open) d.showModal()
  ;(loading ? d.querySelector('.row button') : input ?? go).focus()
}
const ask = (name, input) => orca.plugin.request(name, input, { timeoutMs: name === 'preview.start' ? 60000 : 30000 })
