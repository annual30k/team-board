/* 把 Markdown 画成节点。只用 h() 建节点，不拼 HTML，所以需求里写的 <input> 这类标签会原样显示成文字。 */
const MD_ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/, MD_FENCE = /^\s*(```+|~~~+)/, MD_HEAD = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*$/
const MD_RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/, MD_QUOTE = /^\s{0,3}>\s?/, MD_COLS = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/
const indentOf = (l) => l.match(/^\s*/)[0].length
const cellsOf = (l) => l.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map((c) => c.trim().replaceAll('\\|', '|'))

/** 行内：代码、粗体、斜体、删除线、链接（只留文字，网址放在悬停提示里）。 */
function mdInline(text) {
  const out = [], re = /(`+)(.+?)\1(?!`)|\*\*(?=\S)(.+?)\*\*|~~(?=\S)(.+?)~~|\*(?=[^\s*])([^*]*[^\s*])\*|!?\[([^\]]+)\]\(([^)\s]+)[^)]*\)/g
  let at = 0
  for (const m of text.matchAll(re)) {
    out.push(text.slice(at, m.index)); at = m.index + m[0].length
    if (m[1]) out.push(h('code', '', m[2].trim() || m[2]))
    else if (m[3]) out.push(h('b', '', mdInline(m[3])))
    else if (m[4]) out.push(h('s', '', mdInline(m[4])))
    else if (m[5]) out.push(h('em', '', mdInline(m[5])))
    else { const a = h('span', 'link', mdInline(m[6])); a.title = m[7]; out.push(a) }
  }
  return [...out, text.slice(at)]
}

function mdBlocks(lines) {
  const out = []
  let i = 0
  const table = (n) => lines[n].includes('|') && lines[n + 1]?.includes('-') && lines[n + 1].includes('|') && MD_COLS.test(lines[n + 1])
  const starts = (n) => [MD_ITEM, MD_FENCE, MD_HEAD, MD_RULE, MD_QUOTE].some((re) => re.test(lines[n])) || table(n)
  while (i < lines.length) {
    const l = lines[i]
    let m
    if (!l.trim()) i++
    else if ((m = l.match(MD_FENCE))) {
      const body = [], pad = indentOf(l)
      for (i++; i < lines.length && !(lines[i].trim().startsWith(m[1]) && !lines[i].trim().replace(/^[`~]+/, '')); i++) body.push(lines[i].slice(Math.min(pad, indentOf(lines[i]))))
      i++; out.push(h('pre', '', body.join('\n')))
    } else if ((m = l.match(MD_HEAD))) { out.push(h(`h${Math.min(6, m[1].length + 2)}`, '', mdInline(m[2]))); i++ }
    else if (MD_RULE.test(l)) { out.push(h('hr')); i++ }
    else if (MD_QUOTE.test(l)) {
      const body = []
      while (i < lines.length && MD_QUOTE.test(lines[i])) body.push(lines[i++].replace(MD_QUOTE, ''))
      out.push(h('blockquote', '', mdBlocks(body)))
    } else if (table(i)) {
      const head = cellsOf(l), rows = []
      for (i += 2; i < lines.length && lines[i].trim() && lines[i].includes('|'); i++) rows.push(cellsOf(lines[i]))
      out.push(h('div', 'md-table', h('table', '', h('thead', '', h('tr', '', head.map((c) => h('th', '', mdInline(c))))),
        h('tbody', '', rows.map((r) => h('tr', '', head.map((_, n) => h('td', '', mdInline(r[n] ?? '')))))))))
    } else if ((m = l.match(MD_ITEM))) {
      const base = m[1].length, num = /\d/.test(m[2]), list = h(num ? 'ol' : 'ul')
      if (num) list.setAttribute('start', parseInt(m[2], 10))
      while (i < lines.length && (m = lines[i].match(MD_ITEM)) && m[1].length <= base && /\d/.test(m[2]) === num && !MD_RULE.test(lines[i])) {
        const wide = m[1].length + m[2].length + 1, task = m[3].match(/^\[([ xX])\]\s+(.*)$/), body = [task ? task[2] : m[3]]
        for (i++; i < lines.length; i++) {
          if (!lines[i].trim()) { if (!lines[i + 1]?.trim() || indentOf(lines[i + 1]) <= base) break; body.push('') }
          else if (indentOf(lines[i]) > base) body.push(lines[i].slice(Math.min(wide, indentOf(lines[i]))))
          else if (!lines[i - 1].trim() || starts(i)) break
          else body.push(lines[i])
        }
        const box = task && h('input')
        if (box) { box.setAttribute('type', 'checkbox'); box.setAttribute('disabled', ''); if (task[1] !== ' ') box.setAttribute('checked', '') }
        list.append(h('li', box ? 'task' : '', box, h('div', '', mdBlocks(body))))
        // 两条之间空一行，还是同一个列表。
        let next = i
        while (next < lines.length && !lines[next].trim()) next++
        const n = lines[next]?.match(MD_ITEM)
        if (n && n[1].length <= base && /\d/.test(n[2]) === num) i = next
      }
      out.push(list)
    } else {
      const body = [l]
      for (i++; i < lines.length && lines[i].trim() && !starts(i); i++) body.push(lines[i])
      out.push(h('p', '', body.map((x, n) => [n > 0 && h('br'), mdInline(x.trim())])))
    }
  }
  return out
}
const md = (text) => h('div', 'md', mdBlocks(String(text ?? '').replace(/\r\n?/g, '\n').replace(/\t/g, '    ').split('\n')))
