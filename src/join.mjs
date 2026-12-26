// 自己新建的 bot 加入团队。分工只记在 models.json 的 roles 里（派活脚本认的就是它），
// TEAM.md 和 Alex管家 的设定里那一段都由它生成，所以不会各写各的。
import { mkdir, readFile, readdir, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { BOTS } from './board.mjs'
import { BOT_DIR, editConfig, readBots, readModels, saved } from './models.mjs'
import { TEAM, cached, forget, swap } from './sh.mjs'

const HUB = 'Alex管家', HEAD = '## 后来加入的同事'
const bad = (text) => { throw Object.assign(new Error(text), { code: 'invalid_params' }) }
/** 名字会用在文件名、命令和表格里，带这些符号的登记不了。 */
const usable = (n) => n.length <= 40 && !/^[-.]|[|/\\`'"{}<>*?:\n]/.test(n)
const members = async () => (await readBots()).filter((b) => b.duty && !BOTS.some((x) => x.name === b.name))

/** 把“后来加入的同事”那一段换成最新的。原来没有就放在 after 那一节后面；没人时整段去掉。 */
export function section(text, list, after) {
  const block = list.length ? `${HEAD}\n\n主人在“团队进度”面板里加的，也在那里改，别手改这一段。归他们管的活直接交给他们，用“交接”里写的 modelrouter，名字一个字不改。要改代码的需求照旧开卡。\n\n${list.map((b) => `- ${b.name}：${b.duty}`).join('\n')}\n\n` : ''
  const at = (re, from = 0) => { const i = text.slice(from).search(re); return i < 0 ? -1 : i + from }
  const next = (i) => { const j = at(/^## /m, i + 3); return j < 0 ? text.length : j }
  const had = at(/^## 后来加入的同事$/m)
  if (had >= 0) return `${(text.slice(0, had) + block + text.slice(next(had))).trimEnd()}\n`
  if (!block) return text
  const home = at(after), spot = home < 0 ? text.length : next(home)
  return `${`${text.slice(0, spot).trimEnd()}\n\n${block}${text.slice(spot)}`.trimEnd()}\n`
}

/** 重写 TEAM.md 和 Alex管家 的设定（顶替它的模型看的那份也写）。改之前留一份原样的。返回没写成的。 */
export async function syncTeam() {
  forget('bots')
  const list = await members(), hub = (await readBots()).find((b) => b.name === HUB), souls = join(TEAM, 'souls'), kept = join(TEAM, 'backups/panel-soul'), failed = []
  const stand = (await readdir(souls).catch(() => [])).filter((f) => f.endsWith(`-${HUB}.md`)).map((f) => [join(souls, f), `souls-${f}`, /^## 分诊/m])
  for (const [f, copy, after] of [[join(TEAM, 'TEAM.md'), 'TEAM.md', /^## 成员/m], [hub && join(BOT_DIR, hub.dir, 'SOUL.md'), `${hub?.dir}-SOUL.md`, /^## 分诊/m], ...stand]) {
    try {
      const text = await readFile(f, 'utf8'), next = section(text, list, after)
      if (next === text) continue
      await mkdir(kept, { recursive: true }); await writeFile(join(kept, copy), text)
      await writeFile(`${f}.new`, next); await swap(`${f}.new`, f)
    } catch { failed.push(copy === 'TEAM.md' ? 'TEAM.md' : HUB) }
  }
  return [...new Set(failed)]
}

/** 主人在面板上点“加入团队”，或者改它负责什么。 */
export async function joinTeam({ name, duty } = {}) {
  forget('bots')
  const bots = await readBots(), bot = bots.find((b) => b.name === name), what = String(duty ?? '').replace(/\s*\|\s*/g, '，').replace(/\s+/g, ' ').trim()
  if (!bot) bad('没有这个 bot')
  if (BOTS.some((b) => b.name === name)) bad(`${name}本来就在团队里`)
  if (!usable(name)) bad('名字里有特殊符号，派活时会出错。先在 Orca 里给它改个名字')
  if (!what) bad('先写一句它负责什么')
  if (what.length > 100) bad(`写短一点，最多 100 字，现在 ${what.length} 字`)
  const pool = (await readModels()).bots[name]?.pool ?? bot.agent ?? 'other'
  await editConfig((cfg) => {
    cfg.roles ??= {}; cfg.chains ??= {}; cfg.chains.dispatch ??= []
    const r = cfg.roles[name]
    // 重名的岗位（比如“知识库”）不能占；同名的旧 bot 已经删了，就换成新的
    if (r && r.bot !== bot.id && (!r.bot || bots.some((b) => b.id === r.bot))) bad(`“${name}”和流程里的岗位重名，先在 Orca 里给它改个名字`)
    cfg.roles[name] = { pool, chain: 'dispatch', ...(r?.bot === bot.id ? r : {}), bot: bot.id, duty: what }
  })
  return { name, duty: what, failed: await syncTeam() }
}
/** 移出团队：不再派活给它。自己选过的备用模型留着。 */
export async function leaveTeam({ name } = {}) {
  forget('bots')
  const bot = (await members()).find((b) => b.name === name)
  if (!bot) bad('它不在团队里')
  await editConfig((cfg) => { const r = cfg.roles[name]; delete r.duty; if (!r.backups) delete cfg.roles[name] })
  return { name, failed: await syncTeam() }
}

/** 在 Orca 里改了名字或删掉的，登记跟着改。两处都读到了才动手，免得一时读不到就当成删了。 */
export const tidy = () => cached('tidy', 60000, async () => {
  const roles = JSON.parse(await readFile(join(TEAM, 'models.json'), 'utf8')).roles ?? {}, mine = Object.entries(roles).filter(([, r]) => r.duty)
  if (!mine.length) return
  const [set, bots] = await Promise.all([saved(), readBots()])
  if (!Object.keys(set).length || !bots.length) return
  const moved = mine.map(([was, r]) => [was, bots.find((b) => b.id === r.bot)?.name ?? (set[r.bot] ? was : null)]).filter(([was, now]) => was !== now)
  if (!moved.length) return
  await editConfig((cfg) => {
    for (const [was, now] of moved) {
      const r = cfg.roles[was]; delete cfg.roles[was]
      if (now && usable(now) && (!cfg.roles[now] || cfg.roles[now].bot === r.bot)) cfg.roles[now] = { ...r, ...cfg.roles[now] }
    }
  })
  await syncTeam()
}).catch(() => null)

/** 给 Alex管家 用的命令：主人点了 Create bot 之后，它自己把新 bot 加入团队。 */
export async function cli([name, ...words]) {
  try {
    if (!name || !words.length) bad('用法：node "$HOME/.orca/team/bin/join-team.mjs" <名字> "<一句话说它负责什么>"')
    const r = await joinTeam({ name, duty: words.join(' ') })
    console.log(`${r.name}加入团队了，负责：${r.duty}${r.failed.length ? `\n分工记下了，但没写进：${r.failed.join('、')}` : ''}`)
  } catch (e) {
    console.error(e.message === '没有这个 bot' ? '没有这个 bot。主人点了 Create bot 它才存在；名字要一字不差，用 orca bot list 看' : e.message)
    process.exitCode = 1
  }
}
/** 命令要放在固定的地方，而插件每次更新都换文件夹，所以由面板写一个指向现在这份的入口。还没装工作流就不写。 */
export async function linkCommand() {
  const f = join(TEAM, 'bin/join-team.mjs')
  const text = `// “团队进度”面板写的，别手改。把新 bot 加入团队：node "$HOME/.orca/team/bin/join-team.mjs" <名字> "<负责什么>"\nimport { cli } from ${JSON.stringify(new URL('./join.mjs', import.meta.url).href)}\nawait cli(process.argv.slice(2))\n`
  try { if (await readFile(f, 'utf8').catch(() => '') !== text) await writeFile(f, text) } catch { /* bin 文件夹还没有 */ }
}
