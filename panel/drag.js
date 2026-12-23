// 拖头像换位置。拖的时候不重画，松手才保存；没拖动就还是普通的点击。
let dragging = false
const sortBots = (bots, ids) => [...bots].sort((a, b) => (ids.indexOf(a.id) + 1 || 1e3) - (ids.indexOf(b.id) + 1 || 1e3))

async function saveOrder(ids) {
  const mine = (ui.order = { ids, saved: Infinity })
  ui.board.bots = sortBots(ui.board.bots, ids); draw(true)
  try { await ask('bots.order', { ids }); mine.saved = Date.now() } catch (e) {
    if (ui.order === mine) ui.order = null
    toast(`位置没保存：${e.message}`, true); refresh()
  }
}
/** 保存前就发出去的读取，拿回来的还是旧顺序，这时以刚拖好的为准。 */
function keepOrder(bots, asked) {
  if (ui.order && asked > ui.order.saved) ui.order = null
  return ui.order ? sortBots(bots, ui.order.ids) : bots
}

/** 头像墙一直是同一个节点，处理时现取，不记旧的。 */
function dragWall(node, bots) {
  const ids = bots.map((b) => b.id)
  const move = (list, from, to) => { const x = [...list]; x.splice(to, 0, ...x.splice(from, 1)); return x }
  node.ondragstart = (e) => e.preventDefault()
  // 键盘：Alt 加左右方向键。
  node.onkeydown = (e) => {
    const wall = e.currentTarget
    const step = e.altKey && { ArrowLeft: -1, ArrowRight: 1 }[e.key], from = [...wall.children].indexOf(e.target.closest('button'))
    if (!step || from < 0) return
    e.preventDefault()
    if (ids[from + step]) saveOrder(move(ids, from, from + step))
  }
  node.onpointerdown = (e) => {
    const wall = e.currentTarget
    const it = e.target.closest('button'), kids = [...wall.children], from = kids.indexOf(it)
    if (from < 0 || e.button || !e.isPrimary) return
    const slots = kids.map((k) => [k.offsetLeft, k.offsetTop]), stop = new AbortController(), on = (t, n, f) => t.addEventListener(n, f, { signal: stop.signal })
    let to = from, moved = false
    const end = (keep) => {
      stop.abort()
      if (!moved) return
      // 松手后浏览器还会补一次点击，拦掉，不然会打开这个 bot。
      const eat = (c) => { c.stopPropagation(); c.preventDefault() }
      addEventListener('click', eat, true)
      setTimeout(() => {
        removeEventListener('click', eat, true); dragging = false
        keep && to !== from ? saveOrder(move(ids, from, to)) : draw(true)
      })
    }
    on(window, 'pointermove', (m) => {
      const dx = m.pageX - e.pageX, dy = m.pageY - e.pageY
      if (!moved) {
        if (Math.hypot(dx, dy) < 6) return
        moved = dragging = true; it.setPointerCapture(e.pointerId); wall.classList.add('sorting'); it.classList.add('lift')
      }
      const far = ([x, y]) => Math.hypot(x - slots[from][0] - dx, y - slots[from][1] - dy)
      to = slots.reduce((best, s, i) => (far(s) < far(slots[best]) ? i : best), 0)
      move(kids, from, to).forEach((k, i) => { const [x, y] = slots[kids.indexOf(k)]; k.style.transform = k === it ? `translate(${dx}px, ${dy}px)` : `translate(${slots[i][0] - x}px, ${slots[i][1] - y}px)` })
    })
    on(window, 'pointerup', () => end(true)); on(window, 'pointercancel', () => end(false)); on(window, 'blur', () => end(false))
    on(window, 'keydown', (k) => { if (k.key === 'Escape' && moved) end(false) })
  }
}
