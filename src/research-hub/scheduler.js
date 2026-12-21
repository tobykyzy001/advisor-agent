// Research Hub 宿主侧定时器：只负责在固定时点拉起纯 Python CLI。
// 时间全部按 Asia/Shanghai（UTC+8，无夏令时）计算，周末不触发；节假日由
// Stage 1 的 Tushare 交易日历检查拒绝，Stage 2 只认已冻结的同一交易日。

import { spawn } from 'node:child_process'
import {
  existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync,
} from 'node:fs'
import { dirname, join } from 'node:path'

export const HUB_TIMEZONE = 'Asia/Shanghai'
export const HUB_STAGE_TIMES = Object.freeze({
  stage1: '09:00:00',
  stage2: '09:25:02',
  momentum_intraday: '14:45:00',
  daily_close_sync: '17:35:00',
})
const SHANGHAI_OFFSET_MS = 8 * 60 * 60 * 1000
const MAX_LATE_TICK_MS = 90 * 1000

function parseTime(text) {
  const [hour, minute, second] = String(text).split(':').map(Number)
  if (![hour, minute, second].every(Number.isInteger)) throw new Error(`无效时间：${text}`)
  return { hour, minute, second }
}

export function shanghaiDateParts(moment = new Date()) {
  const shifted = new Date(moment.getTime() + SHANGHAI_OFFSET_MS)
  return {
    year: shifted.getUTCFullYear(),
    month: shifted.getUTCMonth() + 1,
    day: shifted.getUTCDate(),
    hour: shifted.getUTCHours(),
    minute: shifted.getUTCMinutes(),
    second: shifted.getUTCSeconds(),
    weekday: shifted.getUTCDay(),
  }
}

export function shanghaiDateString(moment = new Date()) {
  const p = shanghaiDateParts(moment)
  return `${p.year}-${String(p.month).padStart(2, '0')}-${String(p.day).padStart(2, '0')}`
}

export function shanghaiWallTimeToDate(year, month, day, timeText) {
  const { hour, minute, second } = parseTime(timeText)
  return new Date(Date.UTC(year, month - 1, day, hour, minute, second) - SHANGHAI_OFFSET_MS)
}

export function nextStageTrigger(stage, now = new Date()) {
  const timeText = HUB_STAGE_TIMES[stage]
  if (!timeText) throw new Error(`未知 Research Hub 阶段：${stage}`)
  const base = shanghaiDateParts(now)
  for (let offset = 0; offset < 16; offset += 1) {
    const probe = new Date(Date.UTC(base.year, base.month - 1, base.day + offset))
    const weekday = probe.getUTCDay()
    if (weekday === 0 || weekday === 6) continue
    const candidate = shanghaiWallTimeToDate(
      probe.getUTCFullYear(),
      probe.getUTCMonth() + 1,
      probe.getUTCDate(),
      timeText,
    )
    if (candidate.getTime() > now.getTime()) return candidate
  }
  throw new Error('未来 16 天内未找到工作日触发点')
}

export function sessionDispatchPath(workspaceRoot, tradeDate) {
  return join(workspaceRoot, 'output', 'research-hub', 'runs', tradeDate, 'session_dispatch.json')
}

export function readSessionDispatch(workspaceRoot, tradeDate) {
  const path = sessionDispatchPath(workspaceRoot, tradeDate)
  const base = {
    tradeDate,
    stage1_claim_at: null,
    stage1_session_id: null,
    stage2_claim_at: null,
    stage2_session_id: null,
  }
  if (!existsSync(path)) return base
  try {
    return { ...base, ...JSON.parse(readFileSync(path, 'utf8')) }
  } catch {
    return base
  }
}

function writeJsonAtomic(path, value) {
  mkdirSync(dirname(path), { recursive: true })
  const tmp = `${path}.${process.pid}.${Date.now()}.tmp`
  writeFileSync(tmp, JSON.stringify(value, null, 2), 'utf8')
  renameSync(tmp, path)
}

async function withSessionDispatchLock(workspaceRoot, tradeDate, fn, timeoutMs = 8000) {
  const path = sessionDispatchPath(workspaceRoot, tradeDate)
  const runDir = dirname(path)
  mkdirSync(runDir, { recursive: true })
  const lockDir = join(runDir, '.session_dispatch.lock')
  const deadline = Date.now() + timeoutMs
  for (;;) {
    try {
      mkdirSync(lockDir)
      break
    } catch (error) {
      if (error?.code !== 'EEXIST') throw error
      if (Date.now() >= deadline) throw new Error('session_dispatch 锁等待超时')
      await new Promise((resolve) => setTimeout(resolve, 25))
    }
  }
  try {
    return await fn()
  } finally {
    try { rmSync(lockDir, { recursive: true, force: true }) } catch {}
  }
}

function tailAppend(current, chunk) {
  const next = current + chunk.toString('utf8')
  return next.length > 6000 ? next.slice(-6000) : next
}

export function createResearchHubScheduler(options) {
  const {
    logger = console,
    pluginRoot,
    getWorkspaceRoot,
    getTushareToken = () => '',
    python = process.env.RESEARCH_HUB_PYTHON || 'python3',
  } = options || {}
  if (!pluginRoot) throw new Error('scheduler 缺少 pluginRoot')
  if (typeof getWorkspaceRoot !== 'function') throw new Error('scheduler 缺少 getWorkspaceRoot')

  const timers = new Map()
  const running = new Map()
  const pendingSessionTasks = []
  const state = {
    timezone: HUB_TIMEZONE,
    startedAt: null,
    next: { stage1: null, stage2: null, momentum_intraday: null, daily_close_sync: null },
    running: {},
    lastRuns: {},
    pendingSessionTask: null,
  }

  function refreshPendingState() {
    state.pendingSessionTask = pendingSessionTasks.length ? pendingSessionTasks[0] : null
  }

  function snapshot() {
    refreshPendingState()
    return JSON.parse(JSON.stringify(state))
  }

  async function runStage(stage, target, forcedWorkspace) {
    if (running.has(stage)) {
      logger.warn?.(`[research-hub] ${stage} 上一轮仍在运行，本次跳过`)
      return null
    }
    const workspaceRoot = forcedWorkspace || String(getWorkspaceRoot() || '').trim()
    if (!workspaceRoot) {
      const message = '未绑定 Research Hub 工作区，定时任务未执行'
      state.lastRuns[stage] = {
        ok: false,
        startedAt: new Date().toISOString(),
        finishedAt: new Date().toISOString(),
        error: message,
      }
      logger.error?.(`[research-hub] ${message}`)
      return { ok: false, error: message }
    }
    const tradeDate = shanghaiDateString(target)
    const stageArgs = stage === 'momentum_intraday'
      ? ['momentum-sync', '--root', workspaceRoot, '--mode', 'preview', '--fetch-remote']
      : stage === 'daily_close_sync'
        ? ['close-sync', '--root', workspaceRoot, '--fetch-remote']
        : [stage, '--root', workspaceRoot, '--date', tradeDate]
    const args = ['-m', 'quantify.theme_catalyst.hub_cli', ...stageArgs]
    let tushareToken = ''
    try { tushareToken = String(getTushareToken() || '').trim() } catch {}
    const env = {
      ...process.env,
      PYTHONPATH: [join(pluginRoot, 'src'), process.env.PYTHONPATH].filter(Boolean).join(process.platform === 'win32' ? ';' : ':'),
      PYTHONIOENCODING: 'utf-8',
    }
    if (tushareToken) env.TUSHARE_TOKEN = tushareToken
    const record = {
      stage,
      tradeDate,
      workspaceRoot,
      startedAt: new Date().toISOString(),
      finishedAt: null,
      ok: null,
      exitCode: null,
      stdout: '',
      stderr: '',
      error: null,
    }
    state.running[stage] = record
    running.set(stage, record)
    let child
    try {
      child = spawn(python, args, { env, cwd: workspaceRoot, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true })
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error)
      Object.assign(record, { ok: false, finishedAt: new Date().toISOString(), error: message })
      state.lastRuns[stage] = record
      delete state.running[stage]
      running.delete(stage)
      return record
    }
    let timedOut = false
    const timeout = setTimeout(() => {
      timedOut = true
      child.kill('SIGTERM')
      setTimeout(() => child.kill('SIGKILL'), 3000).unref?.()
    }, stage === 'stage1' || stage === 'momentum_intraday'
      ? 120000
      : stage === 'daily_close_sync'
        ? 180000
        : 45000)
    timeout.unref?.()
    child.stdout.on('data', (chunk) => { record.stdout = tailAppend(record.stdout, chunk) })
    child.stderr.on('data', (chunk) => { record.stderr = tailAppend(record.stderr, chunk) })
    return await new Promise((resolve) => {
      let settled = false
      const finish = (code, signal, spawnError) => {
        if (settled) return
        settled = true
        clearTimeout(timeout)
        Object.assign(record, {
          finishedAt: new Date().toISOString(),
          exitCode: code,
          ok: !spawnError && !timedOut && code === 0,
          error: spawnError
            ? (spawnError instanceof Error ? spawnError.message : String(spawnError))
            : timedOut
              ? '子进程超时被终止'
              : code === 0
                ? null
                : (record.stderr.trim().slice(-800) || `退出码 ${code}`),
          signal: signal || null,
        })
        state.lastRuns[stage] = record
        delete state.running[stage]
        running.delete(stage)
        if (!record.ok) logger.error?.(`[research-hub] ${stage} ${tradeDate} 失败：${record.error}`)
        resolve(record)
      }
      child.once('error', (error) => finish(null, null, error))
      child.once('close', (code, signal) => finish(code, signal, null))
    })
  }

  function schedule(stage, target) {
    const previous = timers.get(stage)
    if (previous) clearTimeout(previous)
    state.next[stage] = target.toISOString()
    const delay = Math.max(0, Math.min(target.getTime() - Date.now(), 2 ** 31 - 1))
    const timer = setTimeout(async () => {
      timers.delete(stage)
      const actual = Date.now()
      if (actual - target.getTime() > MAX_LATE_TICK_MS) {
        state.lastRuns[stage] = {
          stage,
          tradeDate: shanghaiDateString(target),
          ok: false,
          skipped: true,
          startedAt: new Date(actual).toISOString(),
          finishedAt: new Date(actual).toISOString(),
          error: '宿主休眠/卡顿错过触发窗口，按策略不迟到补跑',
        }
      } else {
        const workspaceRoot = String(getWorkspaceRoot() || '').trim()
        if (!workspaceRoot) {
          state.lastRuns[stage] = {
            stage, tradeDate: shanghaiDateString(target), ok: false,
            error: '未绑定 Research Hub 工作区，定时任务未执行',
            startedAt: new Date().toISOString(), finishedAt: new Date().toISOString(),
          }
        } else if (stage === 'stage1') {
          await handleStage1(target, workspaceRoot)
        } else if (stage === 'stage2') {
          await handleStage2(target, workspaceRoot)
        } else {
          await runStage(stage, target, workspaceRoot)
        }
      }
      if (state.startedAt) schedule(stage, nextStageTrigger(stage, new Date()))
    }, delay)
    timer.unref?.()
    timers.set(stage, timer)
  }

  function enqueueScheduledSession(workspaceRoot, tradeDate, stage, sessionId = null, result = null) {
    const existingIndex = pendingSessionTasks.findIndex(
      (task) => task.workspaceRoot === workspaceRoot && task.tradeDate === tradeDate && task.stage === stage,
    )
    const task = {
      workspaceRoot,
      tradeDate,
      stage,
      sessionId: sessionId || null,
      dryRun: false,
      result: result || null,
      created_at: new Date().toISOString(),
    }
    if (existingIndex >= 0) pendingSessionTasks[existingIndex] = task
    else pendingSessionTasks.push(task)
    refreshPendingState()
    return task
  }

  function getPendingSessionTask(workspaceRoot) {
    refreshPendingState()
    return pendingSessionTasks.find((task) => !workspaceRoot || task.workspaceRoot === workspaceRoot) || null
  }

  async function claimScheduledSession(workspaceRoot, filter = {}) {
    const tradeDate = filter.tradeDate || shanghaiDateString(new Date())
    return await withSessionDispatchLock(workspaceRoot, tradeDate, async () => {
      const index = pendingSessionTasks.findIndex((task) => (
        task.workspaceRoot === workspaceRoot
        && task.tradeDate === tradeDate
        && (!filter.stage || task.stage === filter.stage)
      ))
      if (index < 0) return { task: null, dispatch: readSessionDispatch(workspaceRoot, tradeDate) }
      const task = pendingSessionTasks[index]
      const dispatch = readSessionDispatch(workspaceRoot, tradeDate)
      const claimKey = `${task.stage}_claim_at`
      if (dispatch[claimKey]) {
        pendingSessionTasks.splice(index, 1)
        refreshPendingState()
        return { task: null, dispatch, alreadyClaimed: true }
      }
      dispatch[claimKey] = new Date().toISOString()
      if (task.stage === 'stage1') {
        dispatch.stage1_session_id = dispatch.stage1_session_id || null
      } else {
        dispatch.stage2_session_id = task.sessionId || dispatch.stage1_session_id || null
      }
      writeJsonAtomic(sessionDispatchPath(workspaceRoot, tradeDate), dispatch)
      pendingSessionTasks.splice(index, 1)
      refreshPendingState()
      return { task: { ...task, dryRun: false }, dispatch }
    })
  }

  async function reportScheduledSession(workspaceRoot, tradeDate, stage, sessionId) {
    if (!['stage1', 'stage2'].includes(stage)) throw new Error('stage 仅支持 stage1 / stage2')
    if (!sessionId) throw new Error('report 必须提供 sessionId')
    return await withSessionDispatchLock(workspaceRoot, tradeDate, async () => {
      const dispatch = readSessionDispatch(workspaceRoot, tradeDate)
      dispatch[`${stage}_session_id`] = sessionId
      writeJsonAtomic(sessionDispatchPath(workspaceRoot, tradeDate), dispatch)
      return dispatch
    })
  }

  function getDispatchState(workspaceRoot, tradeDate) {
    if (!workspaceRoot || !tradeDate) return null
    return readSessionDispatch(workspaceRoot, tradeDate)
  }

  async function handleStage1(target, workspaceRoot) {
    const tradeDate = shanghaiDateString(target)
    const dispatch = readSessionDispatch(workspaceRoot, tradeDate)
    if (dispatch.stage1_claim_at) {
      state.lastRuns.stage1 = {
        stage: 'stage1', tradeDate, ok: true, skipped: true, dryRun: false,
        detail: '当日早盘会话已认领，跳过重复派发',
        startedAt: new Date().toISOString(), finishedAt: new Date().toISOString(),
      }
      return state.lastRuns.stage1
    }
    const formalPlan = join(workspaceRoot, 'output', 'research-hub', 'plans', `${tradeDate}.json`)
    if (existsSync(formalPlan)) return await runStage('stage1', target, workspaceRoot)
    const task = enqueueScheduledSession(workspaceRoot, tradeDate, 'stage1')
    state.lastRuns.stage1 = {
      stage: 'stage1', tradeDate, ok: true, queued: true, dryRun: false,
      detail: '正式盘前计划未生成，已生成待认领的早盘建池会话任务',
      task, startedAt: new Date().toISOString(), finishedAt: new Date().toISOString(),
    }
    return state.lastRuns.stage1
  }

  async function handleStage2(target, workspaceRoot) {
    const tradeDate = shanghaiDateString(target)
    const record = await runStage('stage2', target, workspaceRoot)
    if (!record || !record.ok) return record
    let result = null
    try {
      result = JSON.parse(readFileSync(
        join(workspaceRoot, 'output', 'research-hub', 'runs', tradeDate, 'result.json'), 'utf8',
      ))
    } catch {}
    const dispatch = readSessionDispatch(workspaceRoot, tradeDate)
    const task = enqueueScheduledSession(
      workspaceRoot, tradeDate, 'stage2', dispatch.stage1_session_id || null, result,
    )
    record.sessionTask = task
    return record
  }

  function start() {
    if (state.startedAt) return snapshot()
    const now = new Date()
    state.startedAt = now.toISOString()
    for (const jobKey of Object.keys(HUB_STAGE_TIMES)) {
      schedule(jobKey, nextStageTrigger(jobKey, now))
    }
    return snapshot()
  }

  function stop() {
    for (const timer of timers.values()) clearTimeout(timer)
    timers.clear()
    state.startedAt = null
    state.next = { stage1: null, stage2: null, momentum_intraday: null, daily_close_sync: null }
  }

  return {
    start, stop, getStatus: snapshot, runStage,
    enqueueScheduledSession, getPendingSessionTask, claimScheduledSession,
    reportScheduledSession, getDispatchState, handleStage1, handleStage2,
    _state: state,
  }
}
