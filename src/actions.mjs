// 主人在面板上点的操作：都交给流程脚本 card 去做，规则和检查由它把关。
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { rm, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { stop } from './preview.mjs'
import { ID, TEAM, cut, python, userEnv } from './sh.mjs'

const jobs = new Map()
export const jobView = () => Object.fromEntries([...jobs].map(([id, { timer, ...j }]) => [id, j]).filter(([, j]) => ['running', 'waiting'].includes(j.state) || Date.now() - j.at < 6e5))
const bad = (m) => Object.assign(new Error(m), { code: 'invalid_params' })

export function command(action, id, note = '') {
  if (action !== 'tick' && !ID.test(id ?? '')) throw bad('卡号不对')
  note = String(note ?? '').trim()
  if (note.length > 8000) throw bad('说明太长了，最多 8000 个字')
  if (action === 'approve') return ['merge', id, '--ok', '主人在进度面板点了“批准合并”']
  if (action === 'reject') { if (!note) throw bad('请写明要改什么'); return ['retry', id, '--note', note] }
  if (action === 'retry') return note ? ['retry', id, '--note', note] : ['retry', id]
  if (action === 'cancel') return ['cancel', id, '--reason', note || '主人在进度面板取消']
  if (action === 'discard') return ['cancel', id, '--purge', '--reason', note || '主人在进度面板丢弃']
  if (action === 'say') { if (!note) throw bad('先写一句要补充什么'); return ['say', id, '--', note] }
  if (action === 'tick') return ['tick']
  throw bad('不认识的操作')
}

/** 丢弃会删代码：先等 10 秒，这段时间能撤销。面板关了也照样算时间。 */
export const WAIT = 10000
export async function act({ action, id, note, wait } = {}) {
  const args = command(action, id, note), key = id ?? 'tick'
  if (['running', 'waiting'].includes(jobs.get(key)?.state)) throw Object.assign(new Error('上一个操作还没做完'), { code: 'conflict' })
  const job = { action, state: 'running', text: '', at: Date.now() }
  jobs.set(key, job)
  if (action !== 'discard' || !wait) { go(job, action, id, args); return { started: true } }
  Object.assign(job, { state: 'waiting', until: Date.now() + WAIT, timer: setTimeout(() => { delete job.timer; Object.assign(job, { state: 'running', at: Date.now() }); go(job, action, id, args) }, WAIT) })
  return { waiting: true, until: job.until }
}
export function undo({ id } = {}) {
  const job = jobs.get(id)
  if (job?.state !== 'waiting') throw Object.assign(new Error('已经开始丢弃，来不及撤销了'), { code: 'conflict' })
  clearTimeout(job.timer); jobs.delete(id)
  return { ok: true }
}

function go(job, action, id, args) {
  // 脱离面板单独跑：合并可能要重跑测试，关掉面板也要做完。
  const end = (state, text) => Object.assign(job, { state, text: cut(text, 400), at: Date.now() })
  // 丢弃会删掉文件夹，先停掉在里面跑的预览。
  ;(action === 'discard' ? stop(id) : Promise.resolve()).then(() => Promise.all([userEnv(), python()])).then(([env, [bin, ...pre]]) => {
    const p = spawn(bin, [...pre, join(TEAM, 'bin/card.py'), ...args], { env, detached: true, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
    let out = ''
    for (const s of [p.stdout, p.stderr]) s.on('data', (d) => { out = (out + d).slice(-4000) })
    p.on('error', (e) => end('failed', e.message))
    p.on('close', (code) => end(code === 0 ? 'done' : 'failed', out || '没有输出'))
  }).catch((e) => end('failed', e.message))
}

const OFF = join(TEAM, 'state/notify-off')
export const notifyOn = () => !existsSync(OFF)
export async function setNotify({ on } = {}) { on ? await rm(OFF, { force: true }) : await writeFile(OFF, ''); return { on: notifyOn() } }
