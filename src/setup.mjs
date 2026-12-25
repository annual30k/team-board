// 换电脑：在旧电脑导出整套工作流，在新电脑照步骤装好。真正的活由 setup/ 里的两个脚本做。
import { existsSync } from 'node:fs'
import { readFile, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { syncTeam } from './join.mjs'
import { NO_PYTHON, TEAM, cached, forget, orca, py, reveal } from './sh.mjs'

const HERE = process.env.TEAM_BOARD_SETUP ?? fileURLToPath(new URL('../setup', import.meta.url)), OWN = join(HERE, '../kit'), GOT = join(TEAM, 'kit')
const text = (f) => readFile(f, 'utf8').then((t) => t.trim()).catch(() => null)
let job = null
/** 工作流有两个来源：面板自带的，和后来导入的。用新的那份。 */
async function kitNow() {
  const [own, got] = await Promise.all([text(join(OWN, 'version')), text(join(GOT, 'version'))])
  return got && (!own || got >= own) ? { dir: GOT, version: got, own } : { dir: OWN, version: own, own }
}

/** new：新电脑还没装；update：装过，面板带来了新版；empty：没装，面板里也没带工作流；ok：不用管。 */
export async function setupState() {
  const [{ version: kit }, now] = await Promise.all([kitNow(), text(join(TEAM, 'state/workflow-version'))])
  const half = existsSync(join(TEAM, 'state/workflow-version.half')), installed = existsSync(join(TEAM, 'bin/card.py')) && !half
  return { mode: job?.state === 'running' && job.first ? 'new' : !installed ? (kit ? 'new' : 'empty') : kit && now && kit !== now ? 'update' : 'ok', kit, job }
}

async function script(name, args, timeout) {
  const r = await py([join(HERE, name), ...args], { timeout }).catch((e) => ({ out: '', err: e.message }))
  if (r.err === NO_PYTHON) return { ok: false, error: NO_PYTHON }
  try { return JSON.parse(r.out.trim().split('\n').at(-1)) } catch {
    return { ok: false, error: /xcode-select|xcrun|ENOENT/.test(r.err) ? NO_PYTHON : r.err.trim().split('\n').at(-1).slice(0, 300) || '脚本没有反应' }
  }
}
const need = async (r) => { const v = await r; if (!v.ok) throw new Error(v.error); return v }

export const setupStatus = () => cached('setup', 2500, async () => need(script('install.py', ['--check', '--kit', (await kitNow()).dir], 25000)))

/** 让 Alex管家 去建其他 bot。Orca 规定每一个都要主人在卡片上点同意。 */
export async function setupBots() {
  forget('setup')
  const s = await setupStatus(), miss = s.bots.filter((b) => !b.ok).map((b) => b.name)
  if (miss.includes('Alex管家')) throw new Error('先建好 Alex管家')
  if (!miss.length) return { asked: 0 }
  const all = JSON.parse(await readFile(join((await kitNow()).dir, 'bots.json'), 'utf8')).filter((b) => miss.includes(b.name))
  const q = (t) => `'${t.replaceAll("'", '')}'`, f = join(homedir(), '.orca/建团队.md')
  await writeFile(f, `主人在“团队进度”面板里点了按钮，要建下面 ${all.length} 个 bot。逐条运行，每条会在这个聊天里出一张卡片，由主人点同意。名字一个字都不要改，不做别的事。\n\n\`\`\`bash\n${all.map((b) => `orca bot create --offer --name ${q(b.name)} --agent ${b.agent} --purpose ${q(b.purpose)}`).join('\n')}\n\`\`\`\n`)
  await orca('orchestration', 'send', '--environment', 'local', '--from', 'team-automation', '--to', 'bot:Alex管家', '--type', 'handoff', '--subject', `建其他 ${all.length} 个 bot`, '--body-file', f)
  return { asked: all.length }
}

/** 安装要几十秒，放到后台做，面板来问进展。 */
export async function setupRun() {
  if (job?.state === 'running') return { started: true }
  job = { state: 'running', at: Date.now(), first: (await setupState()).mode === 'new' }
  const mine = job
  script('install.py', ['--kit', (await kitNow()).dir], 180000).then(async (r) => {
    // 装的时候 TEAM.md 和 Alex管家 的设定换成了新的，这台电脑上后来加入的人要写回去
    const lost = r.ok ? await syncTeam().catch(() => ['TEAM.md']) : []
    Object.assign(mine, { state: r.ok ? 'done' : 'failed', at: Date.now(), error: r.error ?? null, miss: r.miss ?? [], todo: [...(r.todo ?? []), ...(lost.length ? ['后来加入的同事没写进团队说明，点开它的头像重新保存一次分工'] : [])] }); forget('setup'); forget('bots')
  })
  return { started: true }
}

/** 导出到“下载”文件夹，并在访达或资源管理器里选中它。 */
export async function setupExport({ drop } = {}) {
  const r = await script('pack.py', drop ? ['--drop'] : [], 28000)
  if (r.ok) await reveal(r.file)
  else if (!r.found) throw new Error(r.error)
  return r
}

/** 从旧电脑导出的 zip 导入。不带 file 是找“下载”里最新的一份；带 file 是取出来，之后照常安装或更新。 */
async function bring(...args) {
  const [{ own }, now, panel] = await Promise.all([kitNow(), text(join(TEAM, 'state/workflow-version')), text(join(HERE, '../orca-plugin.json'))])
  return need(script('import.py', ['--now', [own, now].filter(Boolean).sort().at(-1) ?? '', '--panel', JSON.parse(panel ?? '{}').version ?? '', ...args], 28000))
}
export const setupFind = () => bring()
export async function setupImport({ file } = {}) {
  if (job?.state === 'running') throw new Error('正在安装，等它做完再导入')
  const r = await bring('--file', String(file ?? '无'), '--to', GOT)
  if (job) job = null
  forget('setup')
  return r
}
