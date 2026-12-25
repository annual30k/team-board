/* 换电脑：旧电脑导出，新电脑照步骤装。 */
const copy = (text, label = '复制命令') => btn('small', label, async (e) => { try { await navigator.clipboard.writeText(text); toast('已复制') } catch { getSelection().selectAllChildren(e.target.closest('li').querySelector('code') ?? e.target); toast(`没能自动复制，已选中，按 ${/Win/.test(navigator.userAgent) ? 'Ctrl+C' : '⌘C'}`, true) } })

async function loadSetup() {
  if (ui.board?.setup.mode !== 'new') { ui.setup = null; return }
  try { ui.setup = await ask('setup.status') } catch (e) { ui.setup = { ...(ui.setup ?? {}), error: e.message } }
}
async function runSetup() {
  try { await ask('setup.run'); await refresh() } catch (e) { toast(e.message, true) }
}
function setupDone(job) {
  sheet({ title: '装好了', action: '开始用', body: [h('p', '', '跟 Alex管家 说一声要做什么，就能开始。已经开着的聊天还是旧设定，请开新聊天。'), job.todo.map((t) => h('p', 'soft next', t))], run: async () => {} })
}

function setupView(b) {
  const s = ui.setup, job = b.setup.job, going = job?.state === 'running'
  if (b.setup.mode === 'empty') return [h('h1', '', '这台电脑还没有工作流'), h('p', 'soft', '在旧电脑上打开“团队进度”，进“流程分工”，点最下面的“导出”。把导出的压缩包放到这台电脑的“下载”文件夹，不用解压，再点“导入”。'), h('div', 'row first', btn('main', ui.busy === 'import' ? '正在找' : '导入', doImport, 'import', { disabled: ui.busy === 'import' }))]
  if (!s) return [h('h1', '', '把团队装到这台电脑'), h('p', 'soft', '正在检查这台电脑')]
  if (!s.tools) return [h('h1', '', '把团队装到这台电脑'), h('p', 'note t-red', s.error)]
  const lack = s.tools.filter((t) => !t.ok), miss = s.bots.filter((x) => !x.ok), alex = miss.some((x) => x.name === 'Alex管家')
  const ok = [!lack.length, s.login, !miss.length], now = going ? 3 : ok.indexOf(false) < 0 ? 3 : ok.indexOf(false)
  const step = (i, title, done, body) => h('li', done ? 'done' : i === now ? 'on' : '', h('i', 'no', done ? '' : String(i + 1)), h('div', '', h('b', '', title), body))
  return [
    h('h1', '', '把团队装到这台电脑'), h('p', 'soft', '做完一步会自动打勾，不用刷新。'),
    s.orca && h('p', 'note t-red', `连不上 Orca：${s.orca}`),
    h('ol', 'setup',
      step(0, lack.length ? `还差 ${lack.length} 个工具` : '工具都有了', ok[0], lack.length > 0 && h('ul', 'need-tools', lack.map((t) => h('li', '', h('span', '', t.name), t.cmd ? copy(t.cmd) : h('span', 'soft', '到官网下载'), t.cmd && h('code', '', t.cmd))))),
      step(1, s.login ? 'OpenCode 已登录' : '登录 OpenCode', ok[1], !s.login && h('p', 'soft', '在 Orca 的设置里打开“账号”，登录 OpenCode。Claude 和 Antigravity 也顺手登录好。')),
      step(2, miss.length ? `建 ${s.bots.length} 个 bot，还差 ${miss.length} 个` : `${s.bots.length} 个 bot 都在`, ok[2], [
        h('div', 'pick setup-bots', s.bots.map((x) => h('div', x.ok ? 'has' : '', badge(b.bots.find((y) => y.name === x.name) ?? x, 'face'), h('span', '', x.name)))),
        miss.length > 0 && (alex ? [h('p', 'soft', '先自己建第一个：在 Orca 里新建 bot，类型选 Claude，名字填 Alex管家。'), h('div', 'row', copy('Alex管家', '复制名字'))]
          : [h('p', 'soft', '剩下的交给 Alex管家。它会在聊天里给每个 bot 出一张卡片，你点同意就行。'), h('div', 'row', btn('main', ui.askedBots ? '再叫它一次' : '让 Alex管家 去建', askBots, 'askbots'))])]),
      step(3, going ? '正在安装' : '安装', false, [h('p', 'soft', going ? '大约半分钟，可以先去忙别的。' : '装上每个 bot 的分工、开发流程和工作日早报。会覆盖同名 bot 的设定，旧的会先备份。'),
        job?.state === 'failed' && h('p', 'note t-red', job.error), h('div', 'row', btn('main', going ? '正在安装' : job?.state === 'failed' ? '再试一次' : '安装', runSetup, 'install', { disabled: going || now < 3 || !!s.orca }))])),
    h('p', 'soft pad', '这里没有任何项目。装好后，跟 Alex管家 说要改哪个文件夹里的项目就行。')
  ].filter(Boolean)
}

const askBots = async (e) => { e.target.disabled = true; try { await ask('setup.bots'); ui.askedBots = true; toast('已经告诉 Alex管家，去它的聊天里点同意') } catch (x) { toast(x.message, true) } draw(true) }
/** 首页的更新提示。 */
const updateNote = (b) => { const j = b.setup.job; return b.setup.mode === 'update' || (j?.state === 'running') ? h('div', 'try', h('div', '', h('b', '', j?.state === 'running' ? '正在更新工作流' : '工作流有新版'), h('p', 'soft', j?.state === 'failed' ? `上次没成功：${j.error}${j.miss?.length ? '。先让 Alex管家 去建，你点完同意再更新' : ''}` : `${b.setup.kit} 导出的`)),
  h('div', 'row', j?.state === 'failed' && j.miss?.length > 0 && btn('', ui.askedBots ? '再叫它一次' : '让 Alex管家 去建', askBots, 'askbots'), btn('main', '更新', () => sheet({ title: '更新工作流？', action: '更新', body: h('p', 'soft', '流程和各个 bot 的设定换成新版，在这台电脑上改过的设定会先备份。项目、记忆、任务、你选的备用模型和改过的流程分工都不动。'), run: runSetup }), 'update', { disabled: j?.state === 'running' }))) : null }

const exported = (r) => toast(`已放到“下载”文件夹，${r.mb} MB${r.lost?.length ? `。这几条分工没带上，因为 bot 还没加入团队：${r.lost.join('、')}` : ''}`)
/** 按钮写“正在……”靠记下来的状态，中途有新数据也不会变回去。 */
const working = (key) => { ui.busy = key; draw(true) }
async function doExport() {
  working('export')
  try {
    const r = await ask('setup.export')
    if (r.ok) { exported(r); return }
    const lines = h('ul', 'found', r.found.map((x) => h('li', '', h('small', '', `${x.file}，第 ${x.line} 行`), x.text)))
    const go = r.droppable ? { action: '去掉再导出', run: async () => { const again = await ask('setup.export', { drop: true }); if (!again.ok) throw new Error('去掉后还有别的项目内容，没有导出'); exported(again) } } : { action: '知道了', run: async () => {} }
    setTimeout(() => sheet({ title: '里面还有项目内容，先没导出', body: [h('p', 'soft', r.droppable ? '下面几行写到了项目。只在导出的那份里去掉那几句，这台电脑上的不变。' : '有几处在脚本或资料里，不能直接去掉，要先改好再导出。'), lines], ...go }))
  } catch (e) { toast(e.message, true) } finally { working(null) }
}
const exportBox = () => h('div', 'try move', h('div', '', h('b', '', '搬到另一台电脑'), h('p', 'soft', '导出流程、流程分工、团队里的 bot 和这个面板。不带项目、记忆和账号。')), h('div', 'row', btn('main', ui.busy === 'export' ? '正在导出' : '导出', doExport, 'export', { disabled: ui.busy === 'export' })))

const WHY = { mine: '找到的这份就是这台电脑导出的，不用导入。要拿到另一台电脑上导入。', old: '找到的这份比现在用的旧。请在旧电脑重新导出一份。', same: '找到的这份和现在用的一样，不用导入。' }
async function doImport() {
  working('import')
  try {
    const { best: x, broken } = await ask('setup.find')
    const again = { action: '再找一次', run: async () => { setTimeout(doImport) } }
    if (!x) { sheet({ title: '没找到导出的压缩包', body: [h('p', 'soft', '把旧电脑导出的“Orca工作流”压缩包放到这台电脑的“下载”文件夹，不用解压，也不要改名。'), broken > 0 && h('p', 'soft', `有 ${broken} 个同名的压缩包打不开，可能没传完，重新传一次。`)], ...again }); return }
    if (x.why) { sheet({ title: '不用导入', body: [h('p', 'soft', WHY[x.why]), h('p', 'soft', x.file)], ...again }); return }
    const fresh = ui.board.setup.mode === 'empty' || ui.board.setup.mode === 'new'
    sheet({
      title: fresh ? '导入这份工作流？' : '导入并更新工作流？', action: fresh ? '导入' : '导入并更新',
      body: [h('p', 'strong', x.file), h('p', 'soft', `${x.version} 导出。只导入你自己导出的文件，里面的脚本会在这台电脑上运行。`),
        h('p', 'soft', fresh ? '导入后，照页面上的步骤装好。' : '流程和各个 bot 的设定换成这份，在这台电脑上改过的设定会先备份。项目、记忆、任务、你选的备用模型和改过的流程分工都不动。'),
        x.panel && h('p', 'soft', '面板也有新版。导入只更新工作流，面板要另外重新装一次。')],
      run: async () => { await ask('setup.import', { file: x.file }); if (fresh) { toast('已导入'); await refresh() } else await runSetup() }
    })
  } catch (e) { toast(e.message, true) } finally { working(null) }
}
const importBox = () => h('div', 'try', h('div', '', h('b', '', '从另一台电脑导入'), h('p', 'soft', '先把导出的压缩包放到“下载”文件夹，不用解压。')), h('div', 'row', btn('main', ui.busy === 'import' ? '正在找' : '导入', doImport, 'import', { disabled: ui.busy === 'import' })))
