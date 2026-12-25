/* 局部更新：拿新画的和页面上现有的比，只改不一样的地方。节点不拆，头像不闪、滚动不跳、输入的字和焦点都在。 */
const HANDLERS = ['onclick', 'onkeydown', 'onpointerdown', 'ondragstart', 'onsubmit', 'onchange']
const keyOf = (n) => n.dataset?.id ?? n.dataset?.key ?? null
const kindOf = (n) => (n.getAttribute?.('class') ?? '').trim().split(/\s+/)[0]
/** 能不能接着用：同一种标签、同一个 key；列表项的样式名就是状态，不拿来比。 */
const same = (a, b) => a.nodeName === b.nodeName && keyOf(a) === keyOf(b) && (a.nodeType !== 1 || a.nodeName === 'LI' || keyOf(a) !== null || kindOf(a) === kindOf(b))

function morph(old, now) {
  if (old.nodeType !== 1) { if (old.data !== now.data) old.data = now.data; return }
  for (const { name, value } of [...now.attributes]) if (old.getAttribute(name) !== value) old.setAttribute(name, value)
  for (const { name } of [...old.attributes]) if (!now.hasAttribute(name)) old.removeAttribute(name)
  for (const k of HANDLERS) if (old[k] !== now[k]) old[k] = now[k]
  patch(old, [...now.childNodes])
  if (now.dataset.saved !== undefined && old.value !== now.value) old.value = now.value // 选了就存的下拉框：没存上要退回原来的
}
function patch(parent, next) {
  const rest = [...parent.childNodes]
  const kids = next.flat(9).filter((n) => n !== null && n !== undefined && n !== false && n !== '').map((n) => {
    if (!(n instanceof Node)) n = document.createTextNode(n)
    const i = rest.findIndex((o) => same(o, n))
    if (i < 0) return n
    const [o] = rest.splice(i, 1)
    morph(o, n)
    return o
  })
  // 先删再摆，位置没变的一个都不动。
  rest.forEach((n) => n.remove())
  let at = parent.firstChild
  for (const n of kids) n === at ? (at = at.nextSibling) : parent.insertBefore(n, at)
}

/* 动画只有三处：卡片展开收起、卡片换位置、进度往前走（在样式里）。 */
const calm = matchMedia('(prefers-reduced-motion: reduce)')
const GLIDE = { duration: 200, easing: 'cubic-bezier(.2, .8, .2, 1)' }
function glide(root, on, change) {
  if (!on || calm.matches || root.hidden || !root.offsetParent) return change()
  const cards = () => [...root.querySelectorAll('article')], was = new Map(cards().map((n) => [n, [n.offsetTop, n.offsetHeight]]))
  was.forEach((_, n) => n.getAnimations().forEach((a) => a.cancel()))
  change()
  const now = cards(), before = [...was.keys()].filter((n) => n.isConnected), stay = now.filter((n) => was.has(n))
  const moved = was.size !== now.length || before.some((n, i) => n !== stay[i])
  for (const [n, top, high] of stay.map((n) => [n, n.offsetTop, n.offsetHeight])) {
    const [y, tall] = was.get(n)
    if (moved) { if (Math.abs(y - top) > 1) n.animate([{ transform: `translateY(${y - top}px)` }, { transform: 'none' }], GLIDE) } else if (Math.abs(tall - high) > 1) n.animate([{ height: `${tall}px`, overflow: 'hidden' }, { height: `${high}px`, overflow: 'hidden' }], GLIDE)
  }
}
