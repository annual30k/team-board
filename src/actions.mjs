// 主人在面板上点的操作：都交给流程脚本 card 去做，规则和检查由它把关。
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { rm, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { stop } from './preview.mjs'
import { ID, TEAM, cut, userEnv } from './sh.mjs'

const jobs = new Map()
export const jobView = () => Object.fromEntries([...jobs].filter(([, j]) => j.state === 'running' || Date.now() - j.at < 6e5))
const bad = (m) => Object.assign(new Error(m), { code: 'invalid_params' })

export function command(action, id, note = '') {
  if (action !== 'tick' && !ID.test(id ?? '')) throw bad('卡号不对')
  note = String(note).trim().slice(0, 2000)
  if (action === 'approve') return ['merge', id, '--ok', '主人在进度面板点了“批准合并”']
  if (action === 'reject') { if (!note) throw bad('请写明要改什么'); return ['retry', id, '--note', note] }
  if (action === 'retry') return note ? ['retry', id, '--note', note] : ['retry', id]
  if (action === 'cancel') return ['cancel', id, '--reason', note || '主人在进度面板取消']
  if (action === 'discard') return ['cancel', id, '--purge', '--reason', '主人在进度面板丢弃']
  if (action === 'tick') return ['tick']
  throw bad('不认识的操作')
}

export async function act({ action, id, note } = {}) {
  const args = command(action, id, note), key = id ?? 'tick'
  if (jobs.get(key)?.state === 'running') throw Object.assign(new Error('上一个操作还没做完'), { code: 'conflict' })
  const job = { action, state: 'running', text: '', at: Date.now() }
  jobs.set(key, job)
  // 脱离面板单独跑：合并可能要重跑测试，关掉面板也要做完。
  const end = (state, text) => Object.assign(job, { state, text: cut(text, 400), at: Date.now() })
  // 丢弃会删掉文件夹，先停掉在里面跑的预览。
  ;(action === 'discard' ? stop(id) : Promise.resolve()).then(userEnv).then((env) => {
    const p = spawn('python3', [join(TEAM, 'bin/card.py'), ...args], { env, detached: true, stdio: ['ignore', 'pipe', 'pipe'] })
    let out = ''
    for (const s of [p.stdout, p.stderr]) s.on('data', (d) => { out = (out + d).slice(-4000) })
    p.on('error', (e) => end('failed', e.message))
    p.on('close', (code) => end(code === 0 ? 'done' : 'failed', out || '没有输出'))
  }).catch((e) => end('failed', e.message))
  return { started: true }
}

const OFF = join(TEAM, 'state/notify-off')
export const notifyOn = () => !existsSync(OFF)
export async function setNotify({ on } = {}) { on ? await rm(OFF, { force: true }) : await writeFile(OFF, ''); return { on: notifyOn() } }
