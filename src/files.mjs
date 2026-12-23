// 每张卡改了哪些文件，以及和谁碰到了同一个文件。只读 git，不动任何分支。
import { existsSync } from 'node:fs'
import { cached, cut, git } from './sh.mjs'

export async function changed(s) {
  if (!s.base_sha || !existsSync(s.worktree ?? '')) return []
  const [a, b] = await Promise.all([git(s.worktree, 'diff', '--numstat', '--no-renames', s.base_sha), git(s.worktree, 'ls-files', '-o', '--exclude-standard')])
  const rows = a.out.split('\n').filter(Boolean).map((l) => { const [add, del, ...f] = l.split('\t'); return { file: f.join('\t'), add: +add || 0, del: +del || 0 } })
  return [...rows, ...b.out.split('\n').filter(Boolean).map((file) => ({ file, add: null, del: 0 }))]
}

/** 主目录里没提交的改动。 */
const dirty = (repo) => cached(`dirty:${repo}`, 15000, async () => (await git(repo, 'status', '--porcelain', '--no-renames')).out.split('\n').filter(Boolean).map((l) => l.slice(3)))

/** 最近 14 天、还没合并、又不是面板上这些卡的分支。 */
const branches = (repo, base, skip) => cached(`br:${repo}:${base}:${skip}`, 60000, async () => {
  const r = await git(repo, 'for-each-ref', '--no-merged', `refs/heads/${base}`, '--format=%(refname:short)%09%(committerdate:unix)', 'refs/heads')
  const list = r.out.split('\n').filter(Boolean).map((l) => l.split('\t')).filter(([n, t]) => !n.startsWith('card/') && !n.startsWith('trial/') && Date.now() / 1000 - t < 14 * 86400).slice(0, 12)
  return Promise.all(list.map(async ([name]) => ({ name, files: (await git(repo, 'diff', '--name-only', '--no-renames', `refs/heads/${base}...refs/heads/${name}`)).out.split('\n').filter(Boolean) })))
})

/** 真的试算一次合并（只写临时对象，不碰分支）：true 会冲突，false 能自动合，null 算不出来。 */
async function clash(repo, a, b) {
  const [x, y] = await Promise.all([a, b].map(async (n) => (await git(repo, 'rev-parse', '--verify', '-q', `refs/heads/${n}`)).out.trim()))
  if (!x || !y) return null
  return cached(`mt:${x}:${y}`, 6e6, async () => {
    const r = await git(repo, 'merge-tree', '--write-tree', '--name-only', x, y)
    return r.ok ? false : /^[0-9a-f]{40}/.test(r.out) ? true : null
  })
}

/** 给每张没结束的卡加上 files 和 overlaps。 */
export async function addFiles(cards, raw) {
  const s = new Map(raw.map((x) => [x.id, x]))
  await Promise.all(cards.map(async (c) => { c.files = await cached(`ch:${c.id}`, c.live ? 4000 : 15000, () => changed(s.get(c.id))).catch(() => []) }))
  await Promise.all(cards.map(async (c) => {
    c.overlaps = []
    if (!c.files.length) return
    const me = s.get(c.id), mine = new Set(c.files.map((f) => f.file)), hit = (l) => l.filter((f) => mine.has(f))
    for (const o of cards) {
      // 接着上一张卡做的，本来就包含它的改动，不算撞车。
      if (o.id === c.id || o.project !== c.project || o.after === c.id || c.after === o.id) continue
      const files = hit(o.files.map((f) => f.file))
      if (files.length) c.overlaps.push({ who: o.id, title: cut(o.title, 24), kind: 'card', files, conflict: await clash(me.project, me.branch, s.get(o.id).branch) })
    }
    const [d, bs] = await Promise.all([dirty(me.project), branches(me.project, me.base, '')])
    const df = hit(d)
    if (df.length) c.overlaps.push({ who: '主目录里没提交的改动', kind: 'main', files: df, conflict: null })
    for (const b of bs) {
      const files = hit(b.files)
      if (files.length) c.overlaps.push({ who: b.name, kind: 'branch', files, conflict: await clash(me.project, me.branch, b.name) })
    }
  }))
}

export async function patch(s, file) {
  const known = (await changed(s)).find((f) => f.file === file)
  if (!known) throw Object.assign(new Error('这张卡没有改这个文件'), { code: 'invalid_params' })
  const r = known.add === null ? await git(s.worktree, 'diff', '--no-index', '--', '/dev/null', file) : await git(s.worktree, 'diff', '--no-renames', s.base_sha, '--', file)
  const lines = r.out.split('\n'), at = lines.findIndex((l) => l.startsWith('@@'))
  if (at < 0) return { file, lines: [], more: 0, binary: true }
  const body = lines.slice(at)
  return { file, lines: body.slice(0, 600).map((l) => l.slice(0, 400)), more: Math.max(0, body.length - 600), binary: false }
}
