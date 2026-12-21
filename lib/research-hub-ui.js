// Research Hub Phase 1 前端真源。由 scripts/build_research_hub_client.mjs 内嵌进 lib/client.js。
// 依赖外层 lib/client.js 词法环境：React 传入本工厂；请求路径/配置/主题变量由工厂内部自带。
function createResearchHub(React) {
  const { useEffect, useMemo, useRef, useState } = React
  const HUB_BASE = '/plugins/advisor-agent/research-hub'
  const THEME_KEY = 'advisor-agent.research-hub.theme'
  const TAB_KEY = 'advisor-agent.research-hub.tab'
  const DRY_KEY = 'advisor-agent.research-hub.dryrun'

  const PALETTES = {
    dark: {
      bg: '#0a111e', panel: '#111a2b', panelAlt: '#0d1626', panelHover: '#172338',
      border: '#25334a', borderSoft: '#1b2940', text: '#e8eef7', muted: '#95a5bb',
      faint: '#6f8098', accent: '#5aa9ff', accentSoft: '#142c49', accentText: '#cfe4ff',
      ok: '#48d597', okSoft: '#103126', warn: '#f0b64b', warnSoft: '#362b15',
      danger: '#ff7b72', dangerSoft: '#3a1d20', neutral: '#a7b4c8', neutralSoft: '#1c293d',
      shadow: '0 18px 50px rgba(0,0,0,.48)', input: '#0b1423', tableHead: '#0e1829',
      rowAlt: 'rgba(255,255,255,.018)', overlay: 'rgba(3,8,16,.6)',
    },
    light: {
      bg: '#eef2f6', panel: '#ffffff', panelAlt: '#f7f9fc', panelHover: '#f2f6fb',
      border: '#d6dfe9', borderSoft: '#e7edf4', text: '#172235', muted: '#5a6b80',
      faint: '#8291a5', accent: '#1769d2', accentSoft: '#e8f1fd', accentText: '#124f9f',
      ok: '#0b875a', okSoft: '#e4f6ee', warn: '#a9680c', warnSoft: '#fff1da',
      danger: '#c3382f', dangerSoft: '#fdecea', neutral: '#5f6f83', neutralSoft: '#eef2f7',
      shadow: '0 18px 50px rgba(23,34,53,.2)', input: '#ffffff', tableHead: '#f4f7fb',
      rowAlt: 'rgba(23,34,53,.022)', overlay: 'rgba(23,34,53,.32)',
    },
  }

  const h = (tag, props, ...children) => React.createElement(tag, props, ...children)
  const nowTheme = () => {
    try { return localStorage.getItem(THEME_KEY) === 'light' ? 'light' : 'dark' } catch { return 'dark' }
  }
  const nowTab = () => {
    try { return localStorage.getItem(TAB_KEY) || 'theme' } catch { return 'theme' }
  }
  const nowDry = () => {
    try { return localStorage.getItem(DRY_KEY) !== 'off' } catch { return true }
  }

  const ACTION_COPY = {
    NO_ANCHOR_CONSENSUS: ['无锚点共识', '空仓观察', 'danger'],
    TRIGGER_ENTRY: ['锚点确认', '右侧跟随', 'ok'],
    ANCHOR_OK_NO_COMFORT_TARGET: ['锚点确认', '无舒适买点', 'warn'],
    HOLD_OFF: ['情绪冰点', '暂停触发', 'warn'],
    WATCH_ONLY: ['仅观察', 'B级催化', 'neutral'],
    REJECTED_LOOKAHEAD: ['防穿越拦截', '时间戳越界', 'danger'],
  }
  const TIER_COPY = {
    leader_10cm: '10cm 龙头',
    elastic_20cm: '20cm 弹性',
    capacity_core: '容量中军',
  }
  const REASON_COPY = {
    ANCHOR_CONFIRMED: '无锚点共识',
    AUCTION_DATA: '缺竞价截面',
    BUYABLE: '近涨停不可买',
    COOLED: '筹码未冷却',
    AUCTION_VOLUME: '竞价量不足',
    OPEN_IN_COMFORT_RANGE: '高开不在舒适区',
  }
  const STAGE_COLOR = { done: 'ok', error: 'danger', missed: 'warn', pending: 'neutral' }
  const FIELDS = [
    { key: 'memory_half_life_days', label: '妖股记忆半衰期', hint: '交易日', min: 30, max: 240, step: 5 },
    { key: 'min_cooldown_days', label: '最短冷却交易日', hint: '日', min: 5, max: 60, step: 1 },
    { key: 'overheated_drawdown_min', label: '高位回撤保护阈值', hint: '比例', min: 0.05, max: 0.45, step: 0.01 },
    { key: 'min_turnover_digestion', label: '套牢盘换手消化线', hint: '倍', min: 0.5, max: 4, step: 0.1 },
    { key: 'macro_freeze_quantile', label: '宏观情绪冰点线', hint: '分位', min: 0, max: 0.6, step: 0.01 },
    { key: 'anchor_lock_ratio_min', label: '一字封单市值比下限', hint: '%', min: 0, max: 5, step: 0.1 },
    { key: 'anchor_high_open_min', label: '锚点强高开下限', hint: '%', min: 1, max: 9, step: 0.1 },
    { key: 'anchor_auc_prev_ratio_min', label: '锚点竞价量比下限', hint: '竞价额/昨额', min: 0, max: 0.3, step: 0.005 },
    { key: 'min_entry_auc_prev_ratio', label: '跟随标的竞价量比下限', hint: '竞价额/昨额', min: 0, max: 0.2, step: 0.005 },
  ]

  async function hubRequest(path, options) {
    const response = await fetch(HUB_BASE + path, Object.assign({ cache: 'no-store' }, options || {}))
    let data = null
    try { data = await response.json() } catch {}
    if (!response.ok) throw new Error((data && data.error) || `Research Hub 请求失败（${response.status}）`)
    return data
  }

  function fmtNum(value, digits = 2) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
    return Number(value).toFixed(digits)
  }
  function fmtPct(value, digits = 2) {
    if (value === null || value === undefined) return '—'
    const n = Number(value)
    return `${n > 0 ? '+' : ''}${n.toFixed(digits)}%`
  }
  function fmtRatioPct(value) {
    if (value === null || value === undefined) return '—'
    return `${(Number(value) * 100).toFixed(2)}%`
  }
  function fmtTime(value) {
    if (!value) return '—'
    const text = String(value)
    if (/Z$/.test(text) || /[+-]\d{2}:\d{2}$/.test(text)) {
      const parsed = new Date(text)
      if (!Number.isNaN(parsed.getTime())) {
        return parsed.toLocaleTimeString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' })
      }
    }
    const match = text.match(/T(\d{2}:\d{2}:\d{2})/)
    return match ? match[1] : text.slice(0, 19)
  }
  function blockReason(item) {
    const reasons = item.blocking_reasons || []
    return reasons.length ? reasons.map((key) => REASON_COPY[key] || key).join(' / ') : '全部通过'
  }

  function StatusDot({ state, palette }) {
    const tone = palette[STAGE_COLOR[state] || 'neutral']
    const bg = palette[`${STAGE_COLOR[state] || 'neutral'}Soft`] || palette.neutralSoft
    return h('span', {
      style: { width: 8, height: 8, borderRadius: 99, background: tone, boxShadow: `0 0 0 3px ${bg}`, display: 'inline-block', flexShrink: 0 },
    })
  }

  function StageLight({ stageKey, fallbackLabel, stage, palette }) {
    const state = (stage && stage.state) || 'pending'
    const tone = palette[STAGE_COLOR[state] || 'neutral']
    return h('div', {
      title: `${stage ? stage.detail : '等待状态'}${stage && stage.at ? ` · ${stage.at}` : ''}`,
      'data-testid': `research-hub-${stageKey}-light`,
      style: {
        display: 'flex', alignItems: 'center', gap: 7, padding: '5px 9px', borderRadius: 8,
        border: `1px solid ${palette.border}`, background: palette.panelAlt, whiteSpace: 'nowrap', flexShrink: 0,
      },
    },
      h(StatusDot, { state, palette }),
      h('span', { style: { fontSize: 11, color: palette.muted } }, fallbackLabel),
      h('strong', { style: { fontSize: 11, color: tone } }, state === 'done' ? 'DONE' : state === 'error' ? 'ERROR' : state === 'missed' ? 'MISSED' : 'PENDING'),
      stage && stage.at ? h('span', { style: { fontSize: 10, color: palette.faint } }, fmtTime(stage.at)) : null,
    )
  }

  function Badge({ children, tone, palette }) {
    const fg = palette[tone] || palette.neutral
    const bg = palette[`${tone}Soft`] || palette.neutralSoft
    return h('span', {
      style: { color: fg, background: bg, border: `1px solid ${fg}33`, borderRadius: 6, padding: '2px 7px', fontSize: 11, fontWeight: 650, whiteSpace: 'nowrap', display: 'inline-flex', alignItems: 'center' },
    }, children)
  }

  function CheckCell({ check, mode, palette }) {
    const passed = check ? check.passed : null
    const tone = passed === true ? 'ok' : passed === false ? 'danger' : 'neutral'
    const actual = check ? check.actual : null
    let text = passed === true ? '✓ 通过' : passed === false ? '✗ 未过' : '— 未评估'
    if (mode === 'anchor') text = passed === true ? '✓ 已确认' : '✗ 无锚点'
    if (mode === 'cooldown') text = passed === true ? '✓ 已冷却' : '✗ 套牢区'
    if (mode === 'open') text = actual === null || actual === undefined ? '—' : `${passed ? '✓' : '✗'} ${fmtPct(actual)}`
    if (mode === 'volume') text = actual === null || actual === undefined ? '—' : `${passed ? '✓' : '✗'} ${fmtRatioPct(actual)}`
    return h('span', {
      title: check ? `${check.label}｜实际：${check.actual}｜阈值：${check.threshold}` : '',
      style: { color: palette[tone], fontSize: 11, fontWeight: 560 },
    }, text)
  }

  function DiagnosticsTable({ result, palette }) {
    const rows = result.candidate_diagnostics || []
    const th = { padding: '7px 10px', textAlign: 'left', fontSize: 11, fontWeight: 650, color: palette.muted, background: palette.tableHead, borderBottom: `1px solid ${palette.border}`, whiteSpace: 'nowrap' }
    const td = { padding: '8px 10px', fontSize: 12, color: palette.text, borderBottom: `1px solid ${palette.borderSoft}`, whiteSpace: 'nowrap', verticalAlign: 'middle' }
    return h('div', { style: { border: `1px solid ${palette.border}`, borderRadius: 10, background: palette.panel, overflow: 'hidden' } },
      h('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, padding: '10px 12px', borderBottom: `1px solid ${palette.borderSoft}` } },
        h('div', { style: { display: 'flex', alignItems: 'baseline', gap: 8, whiteSpace: 'nowrap' } },
          h('strong', { style: { fontSize: 13 } }, '候选池排序与阈值诊断'),
          h('span', { style: { fontSize: 11, color: palette.muted } }, `全池 ${rows.length} 只 · 零折行通栏 · 悬停单元格查看实际值与门槛`),
        ),
        h(Badge, { tone: 'neutral', palette }, result.action === 'NO_ANCHOR_CONSENSUS' ? '诊断保留 / 不生成买点' : '诊断排序'),
      ),
      h('div', { style: { width: '100%', overflowX: 'auto' } },
        h('table', { 'data-testid': 'research-hub-diagnostics-table', style: { width: '100%', minWidth: 1320, borderCollapse: 'collapse', tableLayout: 'auto', whiteSpace: 'nowrap' } },
          h('thead', null, h('tr', null,
            ['排名', '代码', '名称', '角色', '综合分', '记忆分', '竞价高开', '竞价量比', '锚点共识', '可买性', '筹码冷却', '量能门槛', '舒适区间', '阻塞原因'].map((label) => h('th', { key: label, style: th }, label)),
          )),
          h('tbody', null, rows.map((item, index) => h('tr', { key: item.ts_code, style: index === 0 ? { background: palette.rowAlt } : null },
            h('td', { style: Object.assign({}, td, { fontWeight: 700, color: palette.accent }) }, String(item.rank).padStart(2, '0')),
            h('td', { style: Object.assign({}, td, { fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: 11 }) }, item.ts_code),
            h('td', { style: Object.assign({}, td, { fontWeight: 650 }) }, item.name),
            h('td', { style: td }, TIER_COPY[item.tier] || item.tier),
            h('td', { style: Object.assign({}, td, { fontWeight: 700, color: palette.accentText }) }, fmtNum(item.composite_score, 4)),
            h('td', { style: td }, fmtNum(item.memory_score, 4)),
            h('td', { style: td }, fmtPct(item.open_pct)),
            h('td', { style: td }, fmtRatioPct(item.auc_to_prev_ratio)),
            h('td', { style: td }, h(CheckCell, { check: item.checks.anchor_confirmed, mode: 'anchor', palette })),
            h('td', { style: td }, h(CheckCell, { check: item.checks.buyable, mode: 'buyable', palette })),
            h('td', { style: td }, h(CheckCell, { check: item.checks.cooled, mode: 'cooldown', palette })),
            h('td', { style: td }, h(CheckCell, { check: item.checks.auction_volume, mode: 'volume', palette })),
            h('td', { style: td }, h(CheckCell, { check: item.checks.open_in_comfort_range, mode: 'open', palette })),
            h('td', { style: Object.assign({}, td, { color: item.blocking_reasons.length ? palette.danger : palette.ok, fontSize: 11 }) }, blockReason(item)),
          ))),
        ),
      ),
    )
  }

  function ResultCards({ result, palette }) {
    const anchors = result.anchors || []
    const picks = result.picks || []
    const card = { background: palette.panel, border: `1px solid ${palette.border}`, borderRadius: 10, padding: '10px 12px', minHeight: 94 }
    return h('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 } },
      h('div', { style: card },
        h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 } },
          h('strong', { style: { fontSize: 12 } }, '10cm 情绪锚点'), h(Badge, { tone: anchors.length ? 'ok' : 'danger', palette }, anchors.length ? `${anchors.length} 只确认` : '未确认')),
        anchors.length === 0
          ? h('div', { style: { fontSize: 12, color: palette.muted, lineHeight: 1.55 } }, '前排记忆龙头既未强封单封死，也未达到爆量高开门槛；今日不把次级跟随当成锚点。')
          : anchors.map((a) => h('div', { key: a.ts_code, style: { display: 'flex', gap: 10, fontSize: 12, color: palette.text, whiteSpace: 'nowrap' } }, `${a.name} ${fmtPct(a.open_pct)} · 封单比 ${fmtNum(a.bid_lock_ratio, 2)}% · 量比 ${fmtRatioPct(a.auc_to_prev_ratio)}`)),
      ),
      h('div', { style: card },
        h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 } },
          h('strong', { style: { fontSize: 12 } }, '可买跟随标的'), h(Badge, { tone: picks.length ? 'ok' : 'neutral', palette }, picks.length ? `${picks.length} 只` : 'picks = []')),
        picks.length === 0
          ? h('div', { style: { fontSize: 12, color: palette.muted, lineHeight: 1.55 } }, '未形成入场结论；排序分只用于解释“谁更接近门槛”，不改变空仓语义。')
          : picks.map((p) => h('div', { key: p.ts_code, style: { display: 'flex', gap: 10, fontSize: 12, whiteSpace: 'nowrap' } }, `#${p.rank} ${p.name} · 综合 ${fmtNum(p.composite_score, 4)} · 仓位系数 ${p.position_scale}`)),
      ),
    )
  }

  function ReviewTimeline({ active, palette }) {
    const stages = (active.status && active.status.stages) || {}
    const snap = active.auction_snapshot || {}
    const meta = active.stage1_meta || {}
    const samples = snap.samples || {}
    const historySource = meta.sources && meta.sources.history ? meta.sources.history : {}
    const item = (index, title, tag, body) => h('div', { style: { display: 'grid', gridTemplateColumns: '24px 1fr', gap: 8 } },
      h('div', { style: { display: 'flex', flexDirection: 'column', alignItems: 'center' } },
        h('span', { style: { width: 20, height: 20, borderRadius: 99, background: palette.accentSoft, color: palette.accentText, fontSize: 10, fontWeight: 700, display: 'inline-flex', alignItems: 'center', justifyContent: 'center' } }, String(index)),
        index < 3 ? h('span', { style: { width: 1, height: '100%', minHeight: 26, background: palette.border } }) : null,
      ),
      h('div', { style: { paddingBottom: 10 } },
        h('div', { style: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 3 } }, h('strong', { style: { fontSize: 12 } }, title), h(Badge, { tone: tag.tone || 'neutral', palette }, tag.label)),
        h('div', { style: { fontSize: 11, color: palette.muted, lineHeight: 1.65 } }, body),
      ),
    )
    return h('div', { style: { border: `1px solid ${palette.border}`, borderRadius: 10, background: palette.panel, padding: '11px 12px' } },
      h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 } },
        h('strong', { style: { fontSize: 13 } }, '盘后复盘 · 从冻结到结论'), h(Badge, { tone: 'neutral', palette }, active.mode === 'live' ? '实时链路' : '真实截面回放')),
      item(1, '08:00 冻结 Stage 1', { label: stages.stage1 ? stages.stage1.state : '—', tone: STAGE_COLOR[stages.stage1 && stages.stage1.state] || 'neutral' }, `${stages.stage1 ? stages.stage1.detail : ''} · 仅含 T-1 及以前历史，payload ${String(meta.payload_sha256 || '').slice(0, 12)}…`),
      item(2, '09:25:02 抓竞价 Stage 2', { label: stages.stage2 ? stages.stage2.state : '—', tone: STAGE_COLOR[stages.stage2 && stages.stage2.state] || 'neutral' }, `${stages.stage2 ? stages.stage2.detail : ''} · 纯 Python 读取 ${Object.keys(samples).length} 只成员的竞价价量额`),
      item(3, '09:25 截面固化', { label: '同刻快照', tone: 'accent' }, Object.keys(samples).map((code) => `${code} ${fmtPct(samples[code].open_pct)} / 竞价 ${fmtNum(samples[code].auction_amt, 0)}万`).join('；') || '未取得竞价快照'),
      item(4, '数据口径与可复现性', { label: '真实数据', tone: 'ok' }, `${historySource.window_start || '—'} 至 ${historySource.window_end || '—'} · ${snap.source ? snap.source.method || snap.source.replay || snap.source.live : '—'} · 结果哈希 ${String(active.status && active.status.baseline ? active.status.baseline.result_sha256 : '').slice(0, 12)}…`),
    )
  }

  function PlaceholderTab({ title, phase, description, bullets, palette }) {
    return h('div', { style: { maxWidth: 880, margin: '16px auto', background: palette.panel, border: `1px solid ${palette.border}`, borderRadius: 12, padding: 22 } },
      h('div', { style: { display: 'flex', alignItems: 'center', gap: 10, marginBottom: 8 } }, h('h3', { style: { margin: 0, fontSize: 17 } }, title), h(Badge, { tone: 'warn', palette }, phase)),
      h('p', { style: { margin: '0 0 14px', fontSize: 13, color: palette.muted, lineHeight: 1.7 } }, description),
      h('div', { style: { display: 'grid', gap: 8 } }, bullets.map((line) => h('div', { key: line, style: { padding: '9px 11px', borderRadius: 8, background: palette.panelAlt, border: `1px solid ${palette.borderSoft}`, fontSize: 12, color: palette.text } }, line))),
    )
  }

  function SandboxDrawer({ open, palette, draft, baseline, result, busy, error, onChange, onReset, onRun, onClose }) {
    if (!open) return null
    const setField = (key, value) => onChange(Object.assign({}, draft, { [key]: Number(value) }))
    const setRange = (key, index, value) => {
      const next = Array.isArray(draft[key]) ? draft[key].slice() : [0, 0]
      next[index] = Number(value)
      onChange(Object.assign({}, draft, { [key]: next }))
    }
    const scalar = (field) => {
      const value = Number(draft[field.key] !== undefined ? draft[field.key] : baseline[field.key])
      return h('div', { key: field.key, style: { padding: '8px 0', borderBottom: `1px solid ${palette.borderSoft}` } },
        h('div', { style: { display: 'flex', justifyContent: 'space-between', gap: 8, marginBottom: 5 } },
          h('label', { style: { fontSize: 12, fontWeight: 600 } }, field.label),
          h('span', { style: { fontSize: 11, color: palette.muted, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace' } }, `${fmtNum(value, field.step < 0.1 ? 3 : 2)} ${field.hint}`),
        ),
        h('input', { type: 'range', min: field.min, max: field.max, step: field.step, value, disabled: busy, style: { width: '100%', accentColor: palette.accent }, onChange: (e) => setField(field.key, e.target.value) }),
      )
    }
    const rangeEditor = (key, label) => {
      const arr = Array.isArray(draft[key]) ? draft[key] : baseline[key] || [0, 0]
      return h('div', { key, style: { padding: '9px 0', borderBottom: `1px solid ${palette.borderSoft}` } },
        h('div', { style: { fontSize: 12, fontWeight: 600, marginBottom: 6 } }, label),
        h('div', { style: { display: 'flex', alignItems: 'center', gap: 7 } },
          h('input', { type: 'number', step: 0.1, value: arr[0], disabled: busy, style: { width: 76, padding: '5px 7px', borderRadius: 6, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text }, onChange: (e) => setRange(key, 0, e.target.value) }),
          h('span', { style: { color: palette.muted, fontSize: 11 } }, '至'),
          h('input', { type: 'number', step: 0.1, value: arr[1], disabled: busy, style: { width: 76, padding: '5px 7px', borderRadius: 6, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text }, onChange: (e) => setRange(key, 1, e.target.value) }),
          h('span', { style: { color: palette.muted, fontSize: 11 } }, '% 高开区间'),
        ),
      )
    }
    const sandboxAction = result && result.result ? result.result.action : null
    return h('div', { style: { position: 'absolute', inset: 0, zIndex: 20, display: 'flex', justifyContent: 'flex-end' } },
      h('div', { onClick: onClose, style: { position: 'absolute', inset: 0, background: palette.overlay } }),
      h('aside', { role: 'dialog', 'aria-label': '沙盒调参', style: { position: 'relative', width: 390, maxWidth: '94%', height: '100%', background: palette.panel, borderLeft: `1px solid ${palette.border}`, boxShadow: palette.shadow, display: 'flex', flexDirection: 'column' } },
        h('div', { style: { padding: '13px 15px', borderBottom: `1px solid ${palette.border}`, display: 'flex', justifyContent: 'space-between', alignItems: 'center' } },
          h('div', null, h('div', { style: { display: 'flex', alignItems: 'center', gap: 7 } }, h('strong', { style: { fontSize: 14 } }, '沙盒调参'), h(Badge, { tone: 'warn', palette }, '不改基线')), h('div', { style: { fontSize: 11, color: palette.muted, marginTop: 3 } }, '只重算当前冻结快照，关闭抽屉可退出对照')),
          h('button', { type: 'button', onClick: onClose, style: { border: 'none', background: 'transparent', color: palette.muted, fontSize: 20, cursor: 'pointer' } }, '×'),
        ),
        h('div', { style: { padding: '10px 15px', overflowY: 'auto', flex: 1 } },
          result && sandboxAction ? h('div', { style: { marginBottom: 10, padding: '8px 10px', borderRadius: 8, background: palette.accentSoft, border: `1px solid ${palette.border}`, fontSize: 12 } }, `沙盒结果：${(ACTION_COPY[sandboxAction] || [sandboxAction])[0]} · 池内诊断 ${((result.result.candidate_diagnostics || []).length)} 只`) : null,
          error ? h('div', { style: { marginBottom: 10, padding: '8px 10px', borderRadius: 8, background: palette.dangerSoft, color: palette.danger, fontSize: 12 } }, error) : null,
          FIELDS.map(scalar),
          rangeEditor('elastic_20cm_open_range', '20cm 弹性先锋舒适区'),
          rangeEditor('core_10cm_open_range', '10cm 龙头 / 中军舒适区'),
          h('div', { style: { fontSize: 10, color: palette.faint, lineHeight: 1.6, paddingTop: 10 } }, '参数会整体传给 EngineConfig；区间外的竞价、量能与筹码门槛保持不变。沙盒结论仅用于观察参数敏感性。'),
        ),
        h('div', { style: { padding: '11px 15px', borderTop: `1px solid ${palette.border}`, display: 'flex', alignItems: 'center', gap: 8 } },
          h('button', { type: 'button', onClick: onReset, disabled: busy, style: { padding: '7px 11px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text, fontSize: 12, cursor: 'pointer' } }, '恢复基线'),
          h('div', { style: { flex: 1 } }),
          h('button', { type: 'button', onClick: onRun, disabled: busy, style: { padding: '8px 15px', borderRadius: 7, border: 'none', background: palette.accent, color: '#fff', fontSize: 12, fontWeight: 700, cursor: busy ? 'wait' : 'pointer', opacity: busy ? 0.65 : 1 } }, busy ? '重算中…' : '沙盒重算'),
        ),
      ),
    )
  }

  const ACTION_TAG_COPY = {
    zero_out: '老仓剔除', NEW_ENTRY: '新增开仓', KEEP: '老仓保留',
    WATCH: '候选观察', FILTERED: '过滤拦截',
  }
  const STRATEGY_COPY = {
    theme_catalyst: '题材催化', stock_momentum: '个股动量',
    etf_rotation: 'ETF 轮动', futures_cta: '期货CTA', manual_value: '人工价值',
  }
  const emptyPanelStyle = (palette) => ({
    padding: '20px 22px', background: palette.panel, border: `1px solid ${palette.border}`,
    borderRadius: 10, color: palette.muted, fontSize: 12, lineHeight: 1.75,
  })
  const tableShell = (palette) => ({
    border: `1px solid ${palette.border}`, borderRadius: 10, background: palette.panel, overflow: 'hidden',
  })
  const tableWrap = { width: '100%', overflowX: 'auto', whiteSpace: 'nowrap' }

  function StrategySandboxDrawer({ open, palette, title, draft, fields, result, busy, error, onChange, onRun, onClose }) {
    if (!open) return null
    const update = (key, value) => onChange(Object.assign({}, draft, { [key]: value }))
    return h('div', { style: { position: 'absolute', inset: 0, zIndex: 30, display: 'flex', justifyContent: 'flex-end' } },
      h('div', { onClick: onClose, style: { position: 'absolute', inset: 0, background: palette.overlay } }),
      h('aside', { role: 'dialog', style: { position: 'relative', width: 380, maxWidth: '94%', background: palette.panel, borderLeft: `1px solid ${palette.border}`, boxShadow: palette.shadow, display: 'flex', flexDirection: 'column' } },
        h('div', { style: { padding: '13px 15px', borderBottom: `1px solid ${palette.border}`, display: 'flex', justifyContent: 'space-between' } },
          h('div', null, h('strong', { style: { fontSize: 14 } }, title), h('div', { style: { fontSize: 11, color: palette.muted, marginTop: 3 } }, '只读沙盒重算 · 不写正式 state.json')),
          h('button', { type: 'button', onClick: onClose, style: { border: 0, background: 'transparent', color: palette.muted, fontSize: 20, cursor: 'pointer' } }, '×')),
        h('div', { style: { padding: 15, overflowY: 'auto', flex: 1 } },
          result ? h('div', { style: { marginBottom: 10, padding: '8px 10px', borderRadius: 8, background: palette.accentSoft, fontSize: 12 } }, `沙盒已重算：${result.label || '结果已返回'}`) : null,
          error ? h('div', { style: { marginBottom: 10, padding: '8px 10px', borderRadius: 8, background: palette.dangerSoft, color: palette.danger, fontSize: 12 } }, error) : null,
          fields.map((field) => h('div', { key: field.key, style: { padding: '9px 0', borderBottom: `1px solid ${palette.borderSoft}` } },
            h('label', { style: { display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 6 } }, field.label),
            field.type === 'select'
              ? h('select', { value: draft[field.key], onChange: (e) => update(field.key, e.target.value), style: { width: '100%', padding: '7px 8px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text } }, (field.options || []).map((opt) => h('option', { key: opt.value, value: opt.value }, opt.label)))
              : field.type === 'bool'
                ? h('select', { value: String(Boolean(draft[field.key])), onChange: (e) => update(field.key, e.target.value === 'true'), style: { width: '100%', padding: '7px 8px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text } }, h('option', { value: 'true' }, '开启'), h('option', { value: 'false' }, '关闭'))
                : h('input', { type: 'number', value: draft[field.key], step: field.step || 'any', onChange: (e) => update(field.key, Number(e.target.value)), style: { width: '100%', padding: '7px 8px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text } }),
            field.hint ? h('span', { style: { display: 'block', fontSize: 10, color: palette.faint, marginTop: 4 } }, field.hint) : null)),
        ),
        h('div', { style: { padding: '11px 15px', borderTop: `1px solid ${palette.border}`, display: 'flex', justifyContent: 'flex-end' } },
          h('button', { type: 'button', onClick: onRun, disabled: busy, style: { padding: '8px 16px', borderRadius: 7, border: 0, background: palette.accent, color: '#fff', fontWeight: 700, cursor: 'pointer' } }, busy ? '重算中…' : '沙盒重算')),
      ),
    )
  }

  function MomentumView({ data, palette, sub, setSub, busy, onRefresh, onSandbox, onReplay }) {
    const stock = (data && data.stock_momentum) || {}
    const etf = (data && data.etf_rotation) || {}
    const th = { padding: '7px 10px', textAlign: 'left', fontSize: 11, color: palette.muted, background: palette.tableHead, borderBottom: `1px solid ${palette.border}`, whiteSpace: 'nowrap' }
    const td = { padding: '8px 10px', fontSize: 12, borderBottom: `1px solid ${palette.borderSoft}`, whiteSpace: 'nowrap' }
    const pill = (active) => ({ border: `1px solid ${active ? palette.accent : palette.border}`, background: active ? palette.accentSoft : palette.panelAlt, color: active ? palette.accentText : palette.muted, padding: '5px 10px', borderRadius: 99, fontSize: 11, cursor: 'pointer', fontWeight: active ? 700 : 500 })
    const btn = { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text, fontSize: 12, cursor: 'pointer', fontWeight: 600 }
    if (!data || data.status === 'empty' || data.source_mode === 'empty') {
      return h('div', { style: emptyPanelStyle(palette) },
        h('strong', { style: { color: palette.text, fontSize: 14 } }, '尚无真实动量快照'),
        (data && data.gaps || []).map((gap) => h('div', { key: gap, style: { marginTop: 6 } }, `• ${gap}`)),
        h('div', { style: { marginTop: 10 } }, (data && data.guidance) || '先初始化观察仓 / ETF 池并刷新共享行情库。'),
        h('div', { style: { display: 'flex', gap: 8, marginTop: 12 } },
          h('button', { type: 'button', onClick: () => onRefresh(true), style: btn }, '刷库并预览 (--dry-run)'),
          h('button', { type: 'button', onClick: onReplay, style: Object.assign({}, btn, { color: palette.accentText, borderColor: palette.accent }) }, '查看内置回放夹具')))
    }
    const stockRows = (stock.decisions || []).slice().sort((a, b) => {
      const order = { zero_out: 0, NEW_ENTRY: 1, KEEP: 2, WATCH: 3, FILTERED: 4 }
      const ao = order[a.action_tag] ?? 9; const bo = order[b.action_tag] ?? 9
      if (ao !== bo) return ao - bo
      return Math.min(a.rank_fast || 999, a.rank_slow || 999) - Math.min(b.rank_fast || 999, b.rank_slow || 999)
    })
    const etfRows = etf.decisions || []
    const cards = h('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 } },
      h('div', { style: { padding: '11px 13px', borderRadius: 10, background: palette.panel, border: `1px solid ${palette.border}` } },
        h('div', { style: { display: 'flex', justifyContent: 'space-between', marginBottom: 7 } }, h('strong', { style: { fontSize: 13 } }, '观察仓个股 · 周频双榜'), h(Badge, { tone: stock.status === 'ok' ? 'ok' : 'danger', palette }, stock.status === 'ok' ? `目标 ${(stock.diff && stock.diff.kept || []).length + (stock.diff && stock.diff.added || []).length} / 16` : '暂无')),
        stock.status === 'ok' ? h('div', { style: { fontSize: 11, color: palette.muted, lineHeight: 1.8, whiteSpace: 'nowrap', overflowX: 'auto' } },
          h('div', null, `市场状态 ${stock.regime || '—'} · mom60 中位 ${fmtPct((stock.regime_median_mom60 || 0) * 100)} · 大盘状态关 ${stock.market_guard_enabled ? '开' : '关'}`),
          h('div', null, `21日实现波动 ${fmtPct((((stock.vol_target || {}).realized_vol) || 0) * 100)} · vol_scale ${fmtNum((stock.vol_target || {}).vol_scale, 3)} · 有效单票 ${fmtPct((((stock.vol_target || {}).effective_single_weight) || 0) * 100)}`),
          h('div', null, `保留 ${((stock.diff || {}).kept || []).length} · 新增 ${((stock.diff || {}).added || []).length} · 剔除 ${((stock.diff || {}).removed || []).length} · buffer24`),
        ) : h('div', { style: { fontSize: 11, color: palette.danger } }, stock.error || stock.gap || '暂无数据'),
      ),
      h('div', { style: { padding: '11px 13px', borderRadius: 10, background: palette.panel, border: `1px solid ${palette.border}` } },
        h('div', { style: { display: 'flex', justifyContent: 'space-between', marginBottom: 7 } }, h('strong', { style: { fontSize: 13 } }, 'ETF 截面轮动 · K=4'), h(Badge, { tone: etf.status === 'ok' ? 'ok' : 'danger', palette }, etf.status === 'ok' ? `权益 ${etf.target_holdings ? etf.target_holdings.length : 0} / ${etf.k || 4}` : '暂无')),
        etf.status === 'ok' ? h('div', { style: { fontSize: 11, color: palette.muted, lineHeight: 1.8 } },
          h('div', null, `防御槽 ${(etf.defensive || {}).ts_code || '511880.SH'} × ${(etf.defensive || {}).slots || 0} 份 · 权重 ${fmtPct((((etf.defensive || {}).weight) || 0) * 100)} · 缓冲前 ${etf.buffer || '—'} 名`),
          (etf.qdii_warnings || []).length ? h('div', { style: { color: palette.warn, marginTop: 4 } }, `QDII 人工核溢价：${(etf.qdii_warnings || []).join('；')}`) : h('div', null, 'QDII：本期入选持仓无跨境溢价提示'),
        ) : h('div', { style: { fontSize: 11, color: palette.danger } }, etf.error || etf.gap || '暂无数据'),
      ),
    )
    const stockTable = stock.status === 'ok' ? h('div', { style: tableShell(palette) },
      h('div', { style: { padding: '9px 12px', fontSize: 12, fontWeight: 650, borderBottom: `1px solid ${palette.borderSoft}` } }, `观察仓个股诊断 · 全池 ${stockRows.length} 只 · 老仓剔除置顶`),
      h('div', { style: tableWrap },
        h('table', { style: { width: '100%', minWidth: 1500, borderCollapse: 'collapse', whiteSpace: 'nowrap' } },
          h('thead', null, h('tr', null, ['状态动作', '代码', '名称', '观察仓来源/标签', '入选通道', '快榜(mom20)', '慢榜(mom120)', '现价', 'MA120趋势关', '偏离MA20(≤28%)', '近5日(≤24%)', '20日均额(≥3000万)', '目标权重', '过滤/剔除原因'].map((x) => h('th', { key: x, style: th }, x)))),
          h('tbody', null, stockRows.map((d) => {
            const trendOk = d.close >= d.ma120
            const devOk = d.dev_ma20 <= 0.28
            const rushOk = d.rush5 <= 0.24
            const cells = [
              h('td', { key: 'a', style: Object.assign({}, td, { fontWeight: 700, color: d.action_tag === 'zero_out' ? palette.danger : (d.action_tag === 'NEW_ENTRY' ? palette.ok : palette.accentText) }) }, ACTION_TAG_COPY[d.action_tag] || d.action_tag),
              h('td', { key: 'b', style: td }, d.ts_code), h('td', { key: 'c', style: Object.assign({}, td, { fontWeight: 650 }) }, d.name),
              h('td', { key: 'd', style: td }, `${(d.watch_meta || {}).PS || (d.watch_meta || {}).source || '—'}${(d.watch_meta || {}).added_at ? ` · ${(d.watch_meta || {}).added_at}` : ''}`),
              h('td', { key: 'e', style: td }, d.slot_source || '—'), h('td', { key: 'f', style: td }, d.rank_fast || '—'), h('td', { key: 'g', style: td }, d.rank_slow || '—'),
              h('td', { key: 'h', style: td }, fmtNum(d.close, 2)),
              h('td', { key: 'i', style: Object.assign({}, td, { color: trendOk ? palette.ok : palette.danger }) }, `${trendOk ? '✓' : '✗'} ${fmtNum(d.ma120, 2)}`),
              h('td', { key: 'j', style: Object.assign({}, td, { color: devOk ? palette.ok : palette.danger }) }, fmtPct((d.dev_ma20 || 0) * 100)),
              h('td', { key: 'k', style: Object.assign({}, td, { color: rushOk ? palette.ok : palette.danger }) }, fmtPct((d.rush5 || 0) * 100)),
              h('td', { key: 'l', style: td }, fmtNum((d.avg_amount20 || 0) / 1e8, 2) + '亿'), h('td', { key: 'm', style: td }, fmtPct((d.target_weight || 0) * 100)),
              h('td', { key: 'n', style: Object.assign({}, td, { color: d.action_tag === 'FILTERED' || d.action_tag === 'zero_out' ? palette.danger : palette.muted }) }, d.remove_reason || (d.filter_reasons || []).join('；') || '—'),
            ]
            return h('tr', { key: d.ts_code }, ...cells)
          })),
        ),
      ),
    ) : null
    const etfTable = etf.status === 'ok' ? h('div', { style: tableShell(palette) },
      h('div', { style: { padding: '9px 12px', fontSize: 12, fontWeight: 650, borderBottom: `1px solid ${palette.borderSoft}` } }, `ETF 截面轮动排位 · 全池 ${etfRows.length} 只`),
      h('div', { style: tableWrap },
        h('table', { style: { width: '100%', minWidth: 1320, borderCollapse: 'collapse', whiteSpace: 'nowrap' } },
          h('thead', null, h('tr', null, ['状态动作', '排名', '代码', '名称', '综合得分(0~5)', '24日年化斜率', '拟合度 R²(≥0.40)', '近3日最弱单日(≥-3.5%)', '现价', 'QDII标记', '目标权重', '过滤/轮出原因'].map((x) => h('th', { key: x, style: th }, x)))),
          h('tbody', null, etfRows.map((d) => h('tr', { key: d.ts_code },
            h('td', { style: Object.assign({}, td, { fontWeight: 700, color: d.action_tag === 'zero_out' ? palette.danger : (d.action_tag === 'NEW_ENTRY' ? palette.ok : palette.accentText) }) }, ACTION_TAG_COPY[d.action_tag] || d.action_tag),
            h('td', { style: td }, d.rank || '—'), h('td', { style: td }, d.ts_code), h('td', { style: Object.assign({}, td, { fontWeight: 650 }) }, d.name),
            h('td', { style: td }, fmtNum(d.score, 4)), h('td', { style: td }, fmtPct((d.slope_ann || 0) * 100)), h('td', { style: td }, fmtNum(d.r2, 4)),
            h('td', { style: td }, fmtPct(((d.min_day3 || 0) - 1) * 100)), h('td', { style: td }, fmtNum(d.close, 3)),
            h('td', { style: Object.assign({}, td, { color: d.qdii ? palette.warn : palette.muted }) }, d.qdii ? 'QDII · 核溢价' : '—'),
            h('td', { style: td }, fmtPct((d.target_weight || 0) * 100)), h('td', { style: Object.assign({}, td, { color: d.filter_reasons && d.filter_reasons.length ? palette.danger : palette.muted }) }, (d.filter_reasons || []).join('；') || '—'),
          ))),
        ),
      ),
    ) : null
    return h('div', { style: { display: 'grid', gap: 11 } },
      h('div', { style: { display: 'flex', alignItems: 'center', gap: 7, overflowX: 'auto' } },
        h('button', { type: 'button', onClick: () => setSub('overview'), style: pill(sub === 'overview') }, '双轨总览'),
        h('button', { type: 'button', onClick: () => setSub('stock'), style: pill(sub === 'stock') }, '观察仓个股（周频 16 仓）'),
        h('button', { type: 'button', onClick: () => setSub('etf'), style: pill(sub === 'etf') }, 'ETF 截面轮动（K=4）'),
        h('div', { style: { flex: 1 } }),
        (data.rt_bar_count || 0) > 0 ? h(Badge, { tone: 'warn', palette }, `盘中临时K线 (rt=1) × ${data.rt_bar_count} · 建议收盘后复核`) : null,
        stock.weekly_guard_triggered ? h(Badge, { tone: 'warn', palette }, `距上次调仓 ${stock.days_since_prev_rebalance} 日 · 周中只读预览（不洗老仓）`) : null,
        h('button', { type: 'button', disabled: busy, onClick: () => onRefresh(false), style: btn }, busy ? '重算中…' : '本地重算'),
        h('button', { type: 'button', disabled: busy, onClick: () => onRefresh(true), style: btn }, '刷库并预览 (--dry-run)'),
        h('button', { type: 'button', onClick: onSandbox, style: Object.assign({}, btn, { background: palette.accentSoft, borderColor: palette.accent, color: palette.accentText }) }, '沙盒调参'),
      ),
      cards,
      (sub === 'overview' || sub === 'stock') ? stockTable : null,
      (sub === 'overview' || sub === 'etf') ? etfTable : null,
    )
  }

  function FuturesView({ data, palette, busy, onRefresh, onSandbox, onReplay }) {
    const [sector, setSector] = useState('')
    const [filter, setFilter] = useState('all')
    if (!data || data.status === 'empty' || data.status === 'error') {
      return h('div', { style: emptyPanelStyle(palette) },
        h('strong', { style: { color: palette.text, fontSize: 14 } }, '尚无期货 CTA 快照'),
        (data && data.gaps || []).map((gap) => h('div', { key: gap, style: { marginTop: 6 } }, `• ${gap}`)),
        h('div', { style: { marginTop: 10 } }, (data && (data.guidance || data.error)) || '先刷新单合约缓存。'),
        h('div', { style: { display: 'flex', gap: 8, marginTop: 12 } },
          h('button', { type: 'button', onClick: onReplay, style: { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.accent}`, background: palette.accentSoft, color: palette.accentText, fontWeight: 600 } }, '查看内置回放夹具'),
          h('button', { type: 'button', onClick: () => onRefresh(true), style: { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text } }, '刷库并预览 (--dry-run)')))
    }
    const items = data.items || []
    const summary = data.summary || {}
    const exp = summary.exposure || {}
    const counts = summary.buffer_counts || data.params.buffer_counts || {}
    const risk = summary.risk || {}
    const filtered = items.filter((item) => {
      if (sector && item.sector !== sector) return false
      if (filter === 'rebalance') return /需调仓|换月/.test(item.rebalance_action || '')
      if (filter === 'resonance') return /三期共振/.test(item.bucket || '')
      if (filter === 'divergence') return Boolean(item.mid_divergence)
      return true
    })
    const card = { padding: '11px 13px', borderRadius: 10, background: palette.panel, border: `1px solid ${palette.border}` }
    const th = { padding: '7px 10px', textAlign: 'left', fontSize: 11, color: palette.muted, background: palette.tableHead, borderBottom: `1px solid ${palette.border}`, whiteSpace: 'nowrap' }
    const td = { padding: '8px 10px', fontSize: 12, borderBottom: `1px solid ${palette.borderSoft}`, whiteSpace: 'nowrap' }
    const chip = (active) => ({ padding: '5px 10px', borderRadius: 99, border: `1px solid ${active ? palette.accent : palette.border}`, background: active ? palette.accentSoft : palette.panelAlt, color: active ? palette.accentText : palette.muted, fontSize: 11, cursor: 'pointer' })
    return h('div', { style: { display: 'grid', gap: 11 } },
      h('div', { style: { display: 'flex', alignItems: 'center', gap: 8, overflowX: 'auto' } },
        h(Badge, { tone: 'accent', palette }, data.profile_label || data.profile || 'core2_rp'),
        h(Badge, { tone: 'neutral', palette }, `波动目标 ${fmtPct((data.params.portfolio_vol_target || 0) * 100, 1)} · 基础 ${fmtPct((data.params.portfolio_base_vol || 0) * 100, 1)} → ${fmtNum(data.params.portfolio_vol_multiplier, 2)}x`),
        h('div', { style: { flex: 1 } }),
        h('button', { type: 'button', disabled: busy, onClick: () => onRefresh(false), style: { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text } }, busy ? '重算中…' : '本地重算'),
        h('button', { type: 'button', disabled: busy, onClick: () => onRefresh(true), style: { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text } }, '刷库并预览 (--dry-run)'),
        h('button', { type: 'button', onClick: onSandbox, style: { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.accent}`, background: palette.accentSoft, color: palette.accentText, fontWeight: 600 } }, '沙盒调参')),
      h('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1fr 1.3fr', gap: 11 } },
        h('div', { style: card }, h('strong', { style: { fontSize: 13 } }, '组合敞口与二阶波控'), h('div', { style: { fontSize: 11, color: palette.muted, lineHeight: 1.8, marginTop: 6 } }, `多头 +${fmtNum(exp.long_pct, 2)}% · 空头 ${fmtNum(exp.short_pct, 2)}% · 净敞口 ${fmtNum(exp.net_pct, 2)}%`, h('br'), `总敞口 ${fmtNum(exp.gross_pct, 2)}% · 样本 ${data.params.portfolio_vol_samples || '—'} 日`)),
        h('div', { style: card }, h('strong', { style: { fontSize: 13 } }, 'Carver 20% 换手缓冲带'), h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(4,1fr)', gap: 6, marginTop: 8 } },
          [['需调仓', counts.rebalance || 0, palette.warn], ['换月移仓', counts.roll || 0, palette.accent], ['缓冲免动', counts.hold || 0, palette.ok], ['首建/观望', counts.init || 0, palette.muted]].map(([label, value, color]) => h('div', { key: label, style: { padding: '6px', borderRadius: 6, background: palette.panelAlt, textAlign: 'center' } }, h('strong', { style: { fontSize: 15, color } }, String(value)), h('div', { style: { fontSize: 9, color: palette.muted } }, label))))),
        h('div', { style: card }, h('strong', { style: { fontSize: 13 } }, '风控预警'), h('div', { style: { fontSize: 11, color: palette.muted, lineHeight: 1.7, marginTop: 6, whiteSpace: 'nowrap', overflowX: 'auto' } },
          `换月/交割：${(risk.roll_alerts || []).map((x) => `${x.name}(${x.alert})`).join('；') || '无'}；高波动≥35%：${(risk.high_volatility || []).map((x) => x.name).join('、') || '无'}；季节性禁 Carry：${(risk.seasonal_no_carry || []).map((x) => x.code.split('.')[0]).join('、') || '无'}`)),
      ),
      h('div', { style: { display: 'flex', gap: 7, overflowX: 'auto', alignItems: 'center' } },
        h('button', { type: 'button', onClick: () => setSector(''), style: chip(!sector) }, '七大板块'),
        (data.sector_summary || []).map((row) => h('button', { key: row.sector, type: 'button', onClick: () => setSector(row.sector), style: chip(sector === row.sector) }, `${row.sector} ${fmtNum(row.mean_composite, 2)} · Carry ${fmtNum(row.mean_carry_ema20, 1)}% · 多${row.long_count}/空${row.short_count}`))),
      h('div', { style: { display: 'flex', gap: 7, overflowX: 'auto' } },
        [['all', `全部 (${items.length})`], ['rebalance', '今日需调仓/换月'], ['resonance', '三期共振强多/强空'], ['divergence', '趋势/Carry背离(*)']].map(([key, label]) => h('button', { key, type: 'button', onClick: () => setFilter(key), style: chip(filter === key) }, label)),
        h('div', { style: { flex: 1 } }), h('span', { style: { fontSize: 11, color: palette.faint } }, `展示 ${filtered.length} / ${items.length} · 数据 ${data.as_of || '—'}`)),
      h('div', { style: tableShell(palette) }, h('div', { style: tableWrap }, h('table', { style: { width: '100%', minWidth: 2180, borderCollapse: 'collapse', whiteSpace: 'nowrap' } },
        h('thead', null, h('tr', null, ['调仓动作', '品种代码', '名称', '板块', '主力合约', '现价(日涨跌)', '近期(Donchian+KAMA)', '中期(Goulding+Carry)', '远期(Baltas)', 'Carry_EMA20', '近/远月配对', '综合分', '理论目标权%', '缓冲后执行权%', '3年价分位/20日波动', '共振分桶与风控提醒'].map((x) => h('th', { key: x, style: th }, x)))),
        h('tbody', null, filtered.map((it) => h('tr', { key: it.code },
          h('td', { style: Object.assign({}, td, { fontWeight: 700, color: /需调仓|换月/.test(it.rebalance_action || '') ? palette.warn : palette.accentText }) }, it.rebalance_action || '—'),
          h('td', { style: td }, it.code), h('td', { style: Object.assign({}, td, { fontWeight: 650 }) }, it.name), h('td', { style: td }, it.sector),
          h('td', { style: td }, it.contract || '—'), h('td', { style: td }, `${fmtNum(it.raw_close, 2)} (${fmtPct(it.ret1_pct)})`),
          h('td', { style: { padding: '8px 10px', fontSize: 12, whiteSpace: 'nowrap', color: it.short_dir === '多' ? palette.ok : (it.short_dir === '空' ? palette.danger : palette.muted) } }, `${it.short_dir} ${fmtNum(it.short_score, 2)}`),
          h('td', { style: { padding: '8px 10px', fontSize: 12, whiteSpace: 'nowrap', color: it.mid_dir === '多' ? palette.ok : (it.mid_dir === '空' ? palette.danger : palette.muted) } }, `${it.mid_dir} ${fmtNum(it.mid_score, 2)}${it.mid_divergence ? ' *' : ''}`),
          h('td', { style: { padding: '8px 10px', fontSize: 12, whiteSpace: 'nowrap', color: it.long_dir === '多' ? palette.ok : (it.long_dir === '空' ? palette.danger : palette.muted) } }, `${it.long_dir} ${fmtNum(it.long_score, 2)}`),
          h('td', { style: { padding: '8px 10px', fontSize: 12, whiteSpace: 'nowrap', color: (it.carry_ema20_pct || 0) > 0 ? palette.ok : palette.danger } }, `${fmtNum(it.carry_ema20_pct, 2)}% ${it.carry_seasonal_excluded ? '· 季节性禁入' : ''}`),
          h('td', { style: td }, `${it.carry_near || '—'} / ${it.carry_far || '—'}`), h('td', { style: Object.assign({}, td, { fontWeight: 700 }) }, fmtNum(it.composite, 3)),
          h('td', { style: td }, fmtNum(it.target_weight_pct, 2)), h('td', { style: td }, fmtNum(it.exec_weight_pct, 2)),
          h('td', { style: td }, `${fmtNum(it.price_pct, 1)}% / ${fmtNum(it.vol20_pct, 1)}%`),
          h('td', { style: Object.assign({}, td, { color: palette.muted }) }, `${it.bucket || '—'}${it.roll_alert ? ' · ' + it.roll_alert : ''}${it.wsr && it.wsr.delta ? ` · 仓单${it.wsr.delta > 0 ? '+' : ''}${it.wsr.delta}` : ''}`),
        ))))))
    )
  }

  function LedgerView({ data, palette, busy, dryRun, onRefresh, onReplay, onAction, onClear }) {
    const [sub, setSub] = useState('positions')
    const [drawer, setDrawer] = useState(false)
    const [draft, setDraft] = useState({ trade_date: '', strategy_source: 'theme_catalyst', symbol: '', name: '', direction: 'LONG', action: 'OPEN', price: '', quantity: '', multiplier: 1, fee: 0, signal_ref: '', signal_ref_price: '', note: '' })
    const [formError, setFormError] = useState('')
    const [metaDraft, setMetaDraft] = useState({ equity_capital: ((data || {}).meta || {}).equity_capital || 0, futures_capital: ((data || {}).meta || {}).futures_capital || 0 })
    useEffect(() => {
      const meta = (data || {}).meta || {}
      setMetaDraft({ equity_capital: meta.equity_capital || 0, futures_capital: meta.futures_capital || 0 })
    }, [data && data.meta && data.meta.equity_capital, data && data.meta && data.meta.futures_capital, data && data.source_mode])
    const btn = { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text, fontSize: 12, cursor: 'pointer' }
    const th = { padding: '7px 10px', textAlign: 'left', fontSize: 11, color: palette.muted, background: palette.tableHead, borderBottom: `1px solid ${palette.border}`, whiteSpace: 'nowrap' }
    const td = { padding: '8px 10px', fontSize: 12, borderBottom: `1px solid ${palette.borderSoft}`, whiteSpace: 'nowrap' }
    const input = { padding: '7px 8px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text, fontSize: 12 }
    const totals = (data && data.totals) || {}
    const submitFill = async () => {
      setFormError('')
      const payload = Object.assign({}, draft)
      for (const key of ['price', 'quantity', 'multiplier', 'fee']) payload[key] = Number(payload[key])
      if (payload.signal_ref_price === '') payload.signal_ref_price = null; else payload.signal_ref_price = Number(payload.signal_ref_price)
      try { await onAction('record_fill', payload); setDrawer(false) } catch (e) { setFormError(e.message || String(e)) }
    }
    const voidOne = async (fillId) => {
      const reason = window.prompt('请输入冲正原因（将追加一条不可变作废记录）', '人工核验错录')
      if (!reason) return
      try { await onAction('void_fill', { fill_id: fillId, note: reason }) } catch (e) { window.alert(e.message || String(e)) }
    }
    const cards = h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(4,1fr)', gap: 10 } },
      [['持仓总览与净浮盈', `${totals.positions_count || 0} 笔持仓 · 净浮盈 ${fmtNum(totals.total_pnl, 2)}`, palette.accentText],
       ['分策略盈亏归因', `已实现 ${fmtNum(totals.realized_pnl, 2)} · 未实现 ${fmtNum(totals.unrealized_pnl, 2)}`, palette.ok],
       ['portfolio-tracker 到期复核', `DUE ${totals.due_count || 0} / 底账 ${totals.holdings_count || 0}`, (totals.due_count || 0) > 0 ? palette.warn : palette.muted],
       ['快速记一笔成交', '人工确认后追加不可变流水', palette.accentText]].map(([title, value, color], idx) => h('div', { key: title, style: { padding: '11px 13px', borderRadius: 10, background: palette.panel, border: `1px solid ${palette.border}` } },
        h('div', { style: { fontSize: 11, color: palette.muted } }, title), h('div', { style: { fontSize: 13, fontWeight: 700, color, marginTop: 7, whiteSpace: 'nowrap' } }, value),
        idx === 3 ? h('button', { type: 'button', onClick: () => { setDraft(Object.assign({}, draft, { trade_date: (data.as_of || new Date().toISOString().slice(0, 10)) })); setDrawer(true) }, style: Object.assign({}, btn, { marginTop: 8, borderColor: palette.accent, background: palette.accentSoft }) }, '记一笔成交') : null)))
    const subbar = h('div', { style: { display: 'flex', gap: 7, overflowX: 'auto', alignItems: 'center' } },
      [['positions', '跨策略实盘持仓 & 归因'], ['holdings', 'portfolio-tracker 估值复核清单'], ['audit', '成交流水审计日志 (不可变)']].map(([key, label]) => h('button', { key, type: 'button', onClick: () => setSub(key), style: Object.assign({}, btn, { background: sub === key ? palette.accentSoft : palette.panelAlt, borderColor: sub === key ? palette.accent : palette.border, color: sub === key ? palette.accentText : palette.muted }) }, label)),
      h('div', { style: { flex: 1 } }),
      dryRun ? h('button', { type: 'button', disabled: busy, onClick: onClear, style: Object.assign({}, btn, { color: palette.danger, borderColor: palette.danger }) }, '清空演练数据') : null,
      h('button', { type: 'button', disabled: busy, onClick: () => onRefresh(false), style: btn }, busy ? '读取中…' : '本地重算'))
    let body
    if (sub === 'positions') {
      body = h('div', { style: tableShell(palette) }, h('div', { style: tableWrap }, h('table', { style: { width: '100%', minWidth: 1280, borderCollapse: 'collapse', whiteSpace: 'nowrap' } },
        h('thead', null, h('tr', null, ['策略来源', '资产', '代码', '名称', '方向', '数量', '移动均价', '乘数', '标记价', '市值', '已实现', '未实现', '手续费', '总盈亏'].map((x) => h('th', { key: x, style: th }, x)))),
        h('tbody', null, ((data || {}).positions || []).map((p) => h('tr', { key: `${p.strategy_source}:${p.symbol}` },
          h('td', { style: td }, STRATEGY_COPY[p.strategy_source] || p.strategy_source), h('td', { style: td }, p.asset_class), h('td', { style: td }, p.symbol), h('td', { style: td }, p.name), h('td', { style: Object.assign({}, td, { color: p.direction === 'LONG' ? palette.ok : palette.danger, fontWeight: 700 }) }, p.direction),
          h('td', { style: td }, fmtNum(p.quantity, 2)), h('td', { style: td }, fmtNum(p.avg_cost, 3)), h('td', { style: td }, fmtNum(p.multiplier, 0)), h('td', { style: td }, fmtNum(p.market_price, 3)), h('td', { style: td }, fmtNum(p.market_value, 2)), h('td', { style: td }, fmtNum(p.realized_pnl, 2)), h('td', { style: td }, fmtNum(p.unrealized_pnl, 2)), h('td', { style: td }, fmtNum(p.fees, 2)), h('td', { style: Object.assign({}, td, { fontWeight: 700, color: p.total_pnl >= 0 ? palette.ok : palette.danger }) }, fmtNum(p.total_pnl, 2)),
        ))))))
    } else if (sub === 'holdings') {
      body = h('div', { style: tableShell(palette) }, h('div', { style: tableWrap }, h('table', { style: { width: '100%', minWidth: 1500, borderCollapse: 'collapse', whiteSpace: 'nowrap' } },
        h('thead', null, h('tr', null, ['复核状态', '代码', '名称', '类型', 'cadence', 'last_update', '估值方式', '估值价格', '最新价/来源', '数量', '建仓价', '市值', '浮盈', '现价偏离估值', '结论/纪律提醒'].map((x) => h('th', { key: x, style: th }, x)))),
        h('tbody', null, (((data || {}).holdings || {}).items || []).map((hitem) => h('tr', { key: hitem.code },
          h('td', { style: Object.assign({}, td, { color: hitem.due ? palette.warn : palette.ok, fontWeight: 700 }) }, hitem.status), h('td', { style: td }, hitem.code), h('td', { style: td }, hitem.name), h('td', { style: td }, hitem.investment_type || '—'), h('td', { style: td }, hitem.cadence), h('td', { style: td }, hitem.last_update || '—'), h('td', { style: td }, hitem.valuation_method || '—'), h('td', { style: td }, String(hitem.valuation_price ?? '—')), h('td', { style: td }, `${fmtNum(hitem.market_price, 3)} / ${hitem.price_source || '—'}`),
          h('td', { style: td }, fmtNum(hitem.quantity, 2)), h('td', { style: td }, fmtNum(hitem.cost_price, 3)), h('td', { style: td }, fmtNum(hitem.market_value, 2)), h('td', { style: td }, fmtNum(hitem.unrealized_pnl, 2)), h('td', { style: Object.assign({}, td, { color: hitem.valuation_gap_pct > 0 ? palette.warn : palette.muted }) }, hitem.valuation_gap_pct == null ? '—' : fmtPct(hitem.valuation_gap_pct)),
          h('td', { style: Object.assign({}, td, { color: hitem.discipline_warning ? palette.warn : palette.muted }) }, hitem.discipline_warning || hitem.conclusion || '—'),
        ))))))
    } else {
      body = h('div', { style: { display: 'grid', gap: 10 } },
        h('div', { style: tableShell(palette) }, h('div', { style: tableWrap }, h('table', { style: { width: '100%', minWidth: 1500, borderCollapse: 'collapse', whiteSpace: 'nowrap' } },
          h('thead', null, h('tr', null, ['状态', 'fill_id', '记录时间', '交易日', '策略', '代码', '名称', '方向', '动作', '价格', '数量', '乘数', '费用', '信号价', '滑点(bps)', '备注', '审计操作'].map((x) => h('th', { key: x, style: th }, x)))),
          h('tbody', null, ((data || {}).audit || []).map((a) => h('tr', { key: a.fill_id, style: a.voided ? { opacity: 0.55 } : null },
            h('td', { style: Object.assign({}, td, { color: a.voided ? palette.danger : palette.ok }) }, a.void_record ? '冲正记录' : (a.voided ? '已作废' : '有效')), h('td', { style: td }, a.fill_id), h('td', { style: td }, fmtTime(a.recorded_at)), h('td', { style: td }, a.trade_date), h('td', { style: td }, STRATEGY_COPY[a.strategy_source] || a.strategy_source), h('td', { style: td }, a.symbol), h('td', { style: td }, a.name), h('td', { style: td }, a.direction), h('td', { style: td }, a.action), h('td', { style: td }, fmtNum(a.price, 3)), h('td', { style: td }, fmtNum(a.quantity, 2)), h('td', { style: td }, fmtNum(a.multiplier, 0)), h('td', { style: td }, fmtNum(a.fee, 2)), h('td', { style: td }, a.signal_ref_price == null ? '—' : fmtNum(a.signal_ref_price, 3)), h('td', { style: td }, fmtNum(a.slippage_bps, 2)), h('td', { style: td }, a.note || '—'),
            h('td', { style: td }, (!a.voided && !a.void_record) ? h('button', { type: 'button', onClick: () => voidOne(a.fill_id), style: Object.assign({}, btn, { padding: '3px 7px', fontSize: 10, color: palette.danger }) }, '冲正作废') : '—'),
          )))))),
        h('div', { style: { display: 'flex', alignItems: 'center', gap: 8, padding: '10px 12px', background: palette.panel, border: `1px solid ${palette.border}`, borderRadius: 10, whiteSpace: 'nowrap', overflowX: 'auto' } },
          h('strong', { style: { fontSize: 12 } }, '策略参考本金'), h('span', { style: { fontSize: 11, color: palette.muted } }, '权益'), h('input', { type: 'number', value: metaDraft.equity_capital, onChange: (e) => setMetaDraft(Object.assign({}, metaDraft, { equity_capital: Number(e.target.value) })), style: Object.assign({}, input, { width: 120 }) }),
          h('span', { style: { fontSize: 11, color: palette.muted } }, '期货'), h('input', { type: 'number', value: metaDraft.futures_capital, onChange: (e) => setMetaDraft(Object.assign({}, metaDraft, { futures_capital: Number(e.target.value) })), style: Object.assign({}, input, { width: 120 }) }),
          h('button', { type: 'button', onClick: () => onAction('update_meta', metaDraft), style: btn }, '保存本金配置')),
      )
    }
    const drawerEl = drawer ? h('div', { style: { position: 'fixed', inset: 0, zIndex: 40, display: 'flex', justifyContent: 'flex-end' } },
      h('div', { onClick: () => setDrawer(false), style: { position: 'absolute', inset: 0, background: palette.overlay } }),
      h('aside', { style: { position: 'relative', width: 390, maxWidth: '94%', background: palette.panel, borderLeft: `1px solid ${palette.border}`, padding: 15, overflowY: 'auto' } },
        h('div', { style: { display: 'flex', justifyContent: 'space-between', marginBottom: 12 } }, h('strong', null, '人工确认录入成交'), h('button', { type: 'button', onClick: () => setDrawer(false), style: { border: 0, background: 'transparent', color: palette.muted, fontSize: 20 } }, '×')),
        [['trade_date', '交易日'], ['strategy_source', '策略来源'], ['symbol', '代码'], ['name', '名称'], ['direction', '方向 LONG/SHORT'], ['action', '动作 OPEN/ADD/CLOSE/REDUCE'], ['price', '成交价'], ['quantity', '数量'], ['multiplier', '合约乘数'], ['fee', '费用'], ['signal_ref', '信号引用'], ['signal_ref_price', '信号参考价（可空）'], ['note', '备注']].map(([key, label]) => h('div', { key, style: { marginBottom: 9 } }, h('label', { style: { display: 'block', fontSize: 11, color: palette.muted, marginBottom: 4 } }, label),
          key === 'strategy_source' || key === 'direction' || key === 'action' ? h('select', { value: draft[key], onChange: (e) => setDraft(Object.assign({}, draft, { [key]: e.target.value })), style: Object.assign({}, input, { width: '100%' }) }, (key === 'strategy_source' ? Object.keys(STRATEGY_COPY) : key === 'direction' ? ['LONG', 'SHORT'] : ['OPEN', 'ADD', 'CLOSE', 'REDUCE']).map((value) => h('option', { key: value, value }, value)))
            : h('input', { value: draft[key], onChange: (e) => setDraft(Object.assign({}, draft, { [key]: e.target.value })), style: Object.assign({}, input, { width: '100%', boxSizing: 'border-box' }) }))),
        formError ? h('div', { style: { color: palette.danger, fontSize: 12, marginBottom: 8 } }, formError) : null,
        h('button', { type: 'button', onClick: submitFill, style: Object.assign({}, btn, { width: '100%', background: palette.accent, color: '#fff', border: 0, fontWeight: 700 }) }, '确认并追加到不可变流水'),
        h('div', { style: { fontSize: 10, color: palette.faint, marginTop: 9, lineHeight: 1.6 } }, '本面板只登记已发生成交并做研究对账，不生成或发送任何券商/期货委托。错录只能追加冲正记录，原始行永久保留。'),
      )) : null
    if (!data || data.status === 'empty') {
      return h('div', { style: emptyPanelStyle(palette) },
        h('strong', { style: { color: palette.text, fontSize: 14 } }, '实盘账本尚无持仓底账与流水'),
        (data && data.gaps || []).map((gap) => h('div', { key: gap, style: { marginTop: 6 } }, `• ${gap}`)),
        h('div', { style: { marginTop: 10 } }, '可用 portfolio-tracker 维护底账，或人工确认录入真实成交；也可查看内置回放夹具。'),
        h('div', { style: { display: 'flex', gap: 8, marginTop: 12 } }, h('button', { type: 'button', onClick: onReplay, style: btn }, '查看内置回放夹具'), h('button', { type: 'button', onClick: () => setDrawer(true), style: btn }, '记一笔成交'), dryRun ? h('button', { type: 'button', onClick: onClear, style: Object.assign({}, btn, { color: palette.danger }) }, '清空演练数据') : null), drawerEl)
    }
    return h('div', { style: { display: 'grid', gap: 11 } }, cards, subbar,
      ((data || {}).gaps || []).length ? h('div', { style: { padding: '7px 10px', borderRadius: 8, background: palette.warnSoft, color: palette.warn, fontSize: 11 } }, `数据缺口：${((data || {}).gaps || []).join('；')}`) : null,
      body, drawerEl)
  }

  function ResearchHubPanel() {
    const [theme, setTheme] = useState(nowTheme)
    const [tab, setTab] = useState(nowTab)
    const [workspaceRoot, setWorkspaceRoot] = useState('')
    const [state, setState] = useState(null)
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')
    const [selectedDate, setSelectedDate] = useState('')
    const [sandboxOpen, setSandboxOpen] = useState(false)
    const [sandboxDraft, setSandboxDraft] = useState({})
    const [sandboxApplied, setSandboxApplied] = useState(null)
    const [sandboxBusy, setSandboxBusy] = useState(false)
    const [sandboxError, setSandboxError] = useState('')
    const [busyAction, setBusyAction] = useState('')
    const [momentumSub, setMomentumSub] = useState('overview')
    const [workspaces, setWorkspaces] = useState([])
    const [stageBusy, setStageBusy] = useState('')
    const [feedback, setFeedback] = useState('')
    const [dryRun, setDryRun] = useState(nowDry)
    const autoBound = useRef(false)
    const palette = PALETTES[theme]

    const baselineConfig = useMemo(() => {
      const cfg = state && state.active && state.active.result && state.active.result.config_snapshot
      return cfg ? JSON.parse(JSON.stringify(cfg)) : {}
    }, [state])

    useEffect(() => {
      const boot = async () => {
        let wsItems = []
        try { wsItems = (runtime.workspaces && runtime.workspaces.list && runtime.workspaces.list.getSnapshot().items) || [] } catch {}
        setWorkspaces(wsItems)
        let cfg = {}
        try { cfg = await readConfig() } catch {}
        let root = cfg.researchHubWorkspace || ''
        if (!root && wsItems.length && !autoBound.current) {
          autoBound.current = true
          let activeSessionId = ''
          try {
            const sel = runtime.uiWorkspace && runtime.uiWorkspace.selection && runtime.uiWorkspace.selection.getSnapshot()
            activeSessionId = (sel && sel.sessionId) || (runtime.sessions && runtime.sessions.list && runtime.sessions.list.getSnapshot().current) || ''
          } catch {}
          const owner = activeSessionId ? wsItems.find((w) => Array.isArray(w.sessionIds) && w.sessionIds.indexOf(activeSessionId) !== -1) : null
          if (owner && owner.path) root = owner.path
          if (!root) {
            try {
              const probe = await hubRequest('/probe-workspaces', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ paths: wsItems.map((w) => w.path).filter(Boolean) }) })
              const score = (item) => (item.hasThemeCatalyst ? 4 : 0) + (item.hasQuotesStore ? 2 : 0) + (item.hasPortfolio ? 1 : 0) + (item.hasOutput ? 1 : 0)
              const best = (probe.items || []).filter((item) => item.hasOutput).sort((a, b) => score(b) - score(a))[0]
              if (best) root = best.path
            } catch {}
          }
          if (!root) { try { root = typeof resolveCurrentWorkspacePath === 'function' ? resolveCurrentWorkspacePath() : '' } catch {} }
          if (root) { try { await writeConfig({ researchHubWorkspace: root }) } catch {} }
        }
        if (!root && wsItems.length > 0) {
          const fallback = wsItems.find((w) => typeof w.path === 'string' && w.path.trim())
          if (fallback) root = fallback.path
        }
        if (root) setWorkspaceRoot(root)
        await loadState('', root, false, dryRun)
      }
      void boot()
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [])

    useEffect(() => {
      try { localStorage.setItem(THEME_KEY, theme) } catch {}
    }, [theme])
    useEffect(() => {
      try { localStorage.setItem(TAB_KEY, tab) } catch {}
    }, [tab])

    async function loadState(date, rootOverride, replayFlag, dryRunFlag) {
      setLoading(true)
      setError('')
      try {
        const root = rootOverride !== undefined ? rootOverride : workspaceRoot
        const params = new URLSearchParams()
        if (root) params.set('workspaceRoot', root)
        if (date) params.set('date', date)
        if (replayFlag === true) params.set('replay', '1')
        if (dryRunFlag === true) params.set('dryRun', '1')
        const query = params.toString()
        const data = await hubRequest(`/state${query ? `?${query}` : ''}`)
        setState(data)
        setSelectedDate(data.selected_date || date || '')
        setSandboxApplied(null)
        setSandboxError('')
      } catch (e) {
        setError(e && e.message ? e.message : String(e))
      } finally {
        setLoading(false)
      }
    }

    async function handleReplay() {
      if (!workspaceRoot || !selectedDate) return
      setLoading(true)
      setError('')
      try {
        await hubRequest('/replay', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ workspaceRoot, date: selectedDate }) })
        await loadState(selectedDate, workspaceRoot, false, dryRun)
      } catch (e) {
        setError(e && e.message ? e.message : String(e))
        setLoading(false)
      }
    }

    async function viewReplay() {
      setLoading(true)
      setError('')
      try {
        await loadState((state && state.phase2_replay_date) || selectedDate || '2026-12-21', workspaceRoot, true, dryRun)
      } catch (e) {
        setError(e && e.message ? e.message : String(e))
        setLoading(false)
      }
    }

    async function runRefresh(target, fetchRemote) {
      if (!workspaceRoot) return
      setBusyAction(target)
      setError('')
      try {
        const data = await hubRequest('/refresh', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ workspaceRoot, target, fetchRemote: dryRun ? false : Boolean(fetchRemote), dryRun }) })
        if (dryRun) {
          setState((prev) => Object.assign({}, prev, { [target]: data.data }))
          setFeedback('演练刷新完成：仅读取本地缓存并写入隔离目录，正式 latest/state/行情库均未改动。')
        } else {
          await loadState(selectedDate, workspaceRoot, false, dryRun)
        }
        if (data && data.ok === false) setError('本地行情或缓存不完整，已保留缺口提示；查看各 Track 的失败原因。')
      } catch (e) {
        setError(e && e.message ? e.message : String(e))
      } finally {
        setBusyAction('')
      }
    }

    async function ledgerAction(action, payload) {
      setBusyAction('ledger')
      try {
        const data = await hubRequest('/ledger', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ workspaceRoot, action, payload, dryRun }) })
        setState((prev) => Object.assign({}, prev, { ledger: data.ledger }))
        return data
      } finally {
        setBusyAction('')
      }
    }

    async function clearDryRunLedger() {
      setBusyAction('ledger')
      try {
        const data = await hubRequest('/ledger', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ workspaceRoot, action: 'clear_dryrun', payload: {}, dryRun: true }) })
        setState((prev) => Object.assign({}, prev, { ledger: data.ledger }))
        setFeedback('演练账本流水与参考本金已清空，正式账本未改动。')
      } catch (e) {
        setError(e && e.message ? e.message : String(e))
      } finally {
        setBusyAction('')
      }
    }

    async function switchWorkspace(path) {
      setWorkspaceRoot(path)
      setError('')
      setLoading(true)
      try {
        await writeConfig({ researchHubWorkspace: path })
        await loadState(selectedDate, path, false, dryRun)
      } catch (e) {
        setError(e && e.message ? e.message : String(e))
        setLoading(false)
      }
    }

    async function runStage(stage) {
      if (!workspaceRoot) return
      setStageBusy(stage)
      setError('')
      setFeedback('')
      try {
        const date = selectedDate || '2026-12-21'
        const data = await hubRequest('/stage', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ workspaceRoot, date, stage, dryRun }) })
        const action = data && data.result ? data.result.action : ''
        setFeedback(dryRun ? `演练完成：输出仅写入 output/research-hub/_dryrun/，未覆盖正式 runs/ 或 overlay。${action ? ` 结果 ${action}` : ''}` : (stage === 'stage1' ? 'Stage 1 已冻结盘前计划与 T-1 历史。' : (stage === 'stage2' ? 'Stage 2 已抓取实时竞价并完成路由。' : '已用东财分时首条回补 09:25 竞价（post_open_backfill）。')))
        await loadState(date, workspaceRoot, false, dryRun)
      } catch (e) {
        setError(e && e.message ? e.message : String(e))
      } finally {
        setStageBusy('')
      }
    }

    async function generateTodayPlan() {
      if (!workspaceRoot) return
      setStageBusy('generate')
      setError('')
      setFeedback('')
      try {
        const date = selectedDate || '2026-12-21'
        const planDir = dryRun ? 'output/research-hub/_dryrun/plans' : 'output/research-hub/plans'
        const instruction = [
          `请完成 ${date} 的题材催化盘前准备（Stage 1），服务于 Research Hub：`,
          '1. 阅读已预置的 scripts/theme_catalyst/SKILL.md 与 themes_registry.json，检索并核验当日 09:15 前已公开的盘前热点、公告与催化（精确发布时间 pub_time），不把 09:15 后信息混入当日 09:25 决策。',
          dryRun ? '2. 当前为 Dry-Run 演练：只读现有 themes_registry.overlay.json 选题，严禁修改 output/theme-catalyst/themes_registry.overlay.json、正式 runs/ 或任何 state.json。' : '2. 将新热点按完整对象合并写入 output/theme-catalyst/themes_registry.overlay.json（保留旧题材；同名 theme_id 才更新），成员必须可核验并给出 tier/board_limit/purity/note。',
          `3. 写入 ${planDir}/${date}.json：必须含 trade_date、event（theme_id/catalyst_level/pub_time/decision_time="${date}T09:25:00"/summary）、theme_meta（name/keywords/members/blacklist）、macro_sentiment_quantile、config。`,
          `4. 计划写完后运行：python -m scripts.theme_catalyst.hub_cli stage1 --root . --date ${date}${dryRun ? ` --dryrun --plan ${planDir}/${date}.json` : ''}`,
          '5. 汇报写入/更新的 theme_id、成员数量、pub_time 与 Stage 1 是否成功；证据不足的候选单列未入池原因，不编造。',
        ].join('\n')
        await submitInstruction(instruction, 'new', { id: 'theme-catalyst' }, { date }, { workspaceRoot })
        setFeedback('已向绑定工作区新开会话投递「搜热点生成今日计划」指令。')
      } catch (e) {
        setError(e && e.message ? e.message : String(e))
      } finally {
        setStageBusy('')
      }
    }

    async function importLegacy() {
      if (!workspaceRoot) return
      if (dryRun) {
        setFeedback('演练模式：旧面板 payload 仅只读适配展示，不导入正式基线；关闭 Dry-Run 后再导入。')
        return
      }
      setStageBusy('legacy')
      setError('')
      try {
        await hubRequest('/import-legacy', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ workspaceRoot, date: selectedDate }) })
        setFeedback('旧面板 payload 已导入为当日 Research Hub 基线。')
        await loadState(selectedDate, workspaceRoot, false, dryRun)
      } catch (e) {
        setError(e && e.message ? e.message : String(e))
      } finally {
        setStageBusy('')
      }
    }

    function nowShanghai() {
      const d = new Date(Date.now() + 8 * 3600 * 1000)
      return { date: d.toISOString().slice(0, 10), minutes: d.getUTCHours() * 60 + d.getUTCMinutes() }
    }

    async function stage2Click() {
      const now = nowShanghai()
      const date = selectedDate || now.date
      const live = date === now.date && now.minutes < 570
      await runStage(live ? 'stage2' : 'stage2_backfill')
    }

    function toggleDryRun() {
      const next = !dryRun
      setDryRun(next)
      try { localStorage.setItem(DRY_KEY, next ? 'on' : 'off') } catch {}
      setFeedback(next ? '已开启 Dry-Run 演练：写操作进入隔离目录，正式真源只读。' : '已关闭 Dry-Run：后续手动操作恢复正式通道。')
      void loadState(selectedDate, workspaceRoot, false, next)
    }

    function defaultSandboxDraft() {
      if (tab === 'theme') return JSON.parse(JSON.stringify(baselineConfig))
      if (tab === 'momentum') {
        const mom = state && state.momentum ? state.momentum : {}
        if (momentumSub === 'etf') {
          const p = (mom.etf_rotation || {}).params || {}
          return { track: 'etf', k: p.k || 4, buffer_ratio: p.buffer_ratio || 1.5, r2_min: p.r2_min || 0.4, loss_limit: p.loss_limit || 0.965 }
        }
        const p = (mom.stock_momentum || {}).params || {}
        return { track: 'stock', max_positions: p.max_positions || 16, fast_top: p.fast_top || 8, slow_top: p.slow_top || 8, buffer_rank: p.buffer_rank || 24, ma_dev_max: p.ma_dev_max || 0.28, rush_max: p.rush_max || 0.24, use_vol_target: p.use_vol_target !== false, vol_target: p.vol_target || 0.25, market_guard: Boolean(p.market_guard) }
      }
      const fut = state && state.futures ? state.futures : {}
      const p = fut.params || {}
      return { profile: fut.profile || 'core2_rp', universe: p.universe || 'standard', vol_target: p.vol_target || 0.15, portfolio_vol_target: p.portfolio_vol_target == null ? 0.1 : p.portfolio_vol_target, rebalance_buffer: p.rebalance_buffer == null ? 0.2 : p.rebalance_buffer, seasonal_carry_filter: p.seasonal_carry_filter !== false }
    }

    function openSandbox() {
      setSandboxDraft(defaultSandboxDraft())
      setSandboxError('')
      setSandboxOpen(true)
    }
    function resetSandbox() {
      setSandboxDraft(defaultSandboxDraft())
      setSandboxError('')
    }
    async function runSandbox() {
      setSandboxBusy(true)
      setSandboxError('')
      try {
        const data = await hubRequest('/sandbox', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ workspaceRoot, date: selectedDate || '2026-12-21', tab, config: sandboxDraft, dryRun }) })
        setSandboxApplied(data)
      } catch (e) {
        setSandboxError(e && e.message ? e.message : String(e))
      } finally {
        setSandboxBusy(false)
      }
    }

    const active = state && state.active
    const baselineResult = active && active.result
    const shownResult = sandboxApplied && sandboxApplied.tab === 'theme' && sandboxApplied.result ? sandboxApplied.result : baselineResult
    const stages = active && active.status && active.status.stages ? active.status.stages : {}
    const actionInfo = shownResult ? (ACTION_COPY[shownResult.action] || [shownResult.action, '', 'neutral']) : null
    const scheduler = state && state.scheduler ? state.scheduler : {}
    const tabs = [
      { id: 'theme', label: '题材催化' },
      { id: 'momentum', label: '动量' },
      { id: 'futures', label: '期货CTA' },
      { id: 'ledger', label: '实盘账本' },
    ]
    const tabStyle = (id) => ({
      position: 'relative', border: 'none', background: 'transparent', color: tab === id ? palette.text : palette.muted,
      padding: '9px 14px 10px', fontSize: 13, fontWeight: tab === id ? 700 : 500, cursor: 'pointer', whiteSpace: 'nowrap',
      borderBottom: `2px solid ${tab === id ? palette.accent : 'transparent'}`,
    })
    const iconButton = { border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text, borderRadius: 7, padding: '6px 10px', fontSize: 12, cursor: 'pointer', whiteSpace: 'nowrap', fontWeight: 600 }
    const rootStyle = { position: 'relative', height: '100%', minHeight: 0, background: palette.bg, color: palette.text, display: 'flex', flexDirection: 'column', overflow: 'hidden', fontFamily: '-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif' }
    const momentumData = sandboxApplied && sandboxApplied.tab === 'momentum' ? sandboxApplied.result : (state && state.momentum)
    const futuresData = sandboxApplied && sandboxApplied.tab === 'futures' ? sandboxApplied.result : (state && state.futures)
    const strategySandboxFields = tab === 'futures'
      ? [
          { key: 'profile', label: '仓位引擎档位', type: 'select', options: ['core2_rp', 'core2_eq', 'core3', 'full'].map((v) => ({ value: v, label: v })) },
          { key: 'universe', label: '品种池', type: 'select', options: ['standard', 'core20', 'emerging', 'all_active'].map((v) => ({ value: v, label: v })) },
          { key: 'vol_target', label: '单品种波动率目标', type: 'number', step: 0.01 },
          { key: 'portfolio_vol_target', label: '组合二阶波动率目标', type: 'number', step: 0.01, hint: '0 关闭二阶缩放' },
          { key: 'rebalance_buffer', label: '换手缓冲带', type: 'number', step: 0.05, hint: '0.20 = 20%；0 关闭' },
          { key: 'seasonal_carry_filter', label: '季节性禁 Carry', type: 'bool' },
        ]
      : (sandboxDraft.track === 'etf'
        ? [
            { key: 'k', label: '目标持仓数 K', type: 'number', step: 1 },
            { key: 'buffer_ratio', label: '老仓缓冲倍数', type: 'number', step: 0.1 },
            { key: 'r2_min', label: 'R² 下限', type: 'number', step: 0.05 },
            { key: 'loss_limit', label: '近3日跌幅下限', type: 'number', step: 0.005 },
          ]
        : [
            { key: 'max_positions', label: '最大持仓数', type: 'number', step: 1 },
            { key: 'fast_top', label: '快榜前 N', type: 'number', step: 1 },
            { key: 'slow_top', label: '慢榜前 N', type: 'number', step: 1 },
            { key: 'buffer_rank', label: '老仓 buffer 名次', type: 'number', step: 1 },
            { key: 'ma_dev_max', label: '偏离 MA20 上限', type: 'number', step: 0.01 },
            { key: 'rush_max', label: '近5日涨幅上限', type: 'number', step: 0.01 },
            { key: 'use_vol_target', label: '波动率目标', type: 'bool' },
            { key: 'vol_target', label: '股票腿目标波动', type: 'number', step: 0.01 },
            { key: 'market_guard', label: '大盘状态关', type: 'bool' },
          ])

    return h('div', { style: rootStyle, 'data-theme': theme, 'data-testid': 'research-hub-window' },
      h('header', { style: { display: 'flex', alignItems: 'center', gap: 10, padding: '10px 14px', background: palette.panel, borderBottom: `1px solid ${palette.border}`, whiteSpace: 'nowrap', flexShrink: 0, overflowX: 'auto' } },
        h('div', { style: { display: 'flex', alignItems: 'center', gap: 9, marginRight: 4 } },
          h('div', { style: { width: 28, height: 28, borderRadius: 8, background: palette.accent, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: 13 } }, 'R'),
          h('div', null, h('div', { style: { fontSize: 15, fontWeight: 760, letterSpacing: '.2px' } }, 'Research Hub'), h('div', { style: { fontSize: 10, color: palette.faint, marginTop: 1 } }, '题材催化 · 双轨动量 · 期货CTA · 实盘账本')),
        ),
        state && state.builtin_replay ? h(Badge, { tone: 'warn', palette }, '内置回放夹具') : null,
        h('select', {
          'aria-label': '目标工作区', value: workspaceRoot,
          onChange: (e) => void switchWorkspace(e.target.value),
          disabled: loading || stageBusy !== '',
          style: { maxWidth: 250, padding: '6px 8px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text, fontSize: 11, whiteSpace: 'nowrap' },
        }, workspaces.length ? workspaces.map((w) => {
          const path = w.path || ''
          const name = w.name || w.title || w.label || w.workspaceName || path.split(/[\\/]/).filter(Boolean).pop() || path
          return h('option', { key: w.workspaceId || path, value: path }, `${name} · ${path}`)
        }) : h('option', { value: workspaceRoot }, workspaceRoot || '未绑定工作区')),
        h('button', { type: 'button', onClick: toggleDryRun, 'data-testid': 'research-hub-dryrun-toggle', title: 'Dry-Run 演练模式：所有手动写入走隔离目录', style: Object.assign({}, iconButton, dryRun ? { background: palette.warnSoft, borderColor: palette.warn, color: palette.warn } : {}) }, dryRun ? '🧪 Dry-Run：开' : '🧪 Dry-Run：关'),
        h('select', {
          'aria-label': '回放交易日', value: selectedDate || '', disabled: loading || !(state && state.available_dates && state.available_dates.length),
          onChange: (e) => { setSelectedDate(e.target.value); void loadState(e.target.value, workspaceRoot, false, dryRun) },
          style: { padding: '6px 8px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text, fontSize: 12, whiteSpace: 'nowrap' },
        }, (state && state.available_dates || []).map((d) => h('option', { key: d, value: d }, d))),
        h('button', { type: 'button', onClick: handleReplay, disabled: loading || !active || !selectedDate, style: Object.assign({}, iconButton, { opacity: loading || !active ? 0.55 : 1 }) }, loading ? '读取中…' : '载入回放'),
        h('button', { type: 'button', disabled: stageBusy !== '' || !workspaceRoot, onClick: () => runStage('stage1'), 'data-testid': 'research-hub-stage1-button', style: iconButton }, stageBusy === 'stage1' ? '冻结中…' : '▶ 盘前准备 (Stage 1)'),
        h('button', { type: 'button', disabled: stageBusy !== '' || !workspaceRoot, onClick: generateTodayPlan, style: iconButton }, stageBusy === 'generate' ? '投递中…' : '搜热点生成今日计划'),
        h('button', { type: 'button', disabled: stageBusy !== '' || !workspaceRoot, onClick: stage2Click, 'data-testid': 'research-hub-stage2-button', style: iconButton }, stageBusy === 'stage2' || stageBusy === 'stage2_backfill' ? '抓取中…' : '⚡ 抓竞价 / 复盘回补 (Stage 2)'),
        h('div', { style: { flex: 1 } }),
        h(StageLight, { stageKey: 'stage1', fallbackLabel: '08:00 冻结', stage: stages.stage1, palette }),
        h(StageLight, { stageKey: 'stage2', fallbackLabel: '09:25:02 竞价', stage: stages.stage2, palette }),
        h('button', { type: 'button', onClick: () => setTheme(theme === 'dark' ? 'light' : 'dark'), 'aria-label': '切换亮暗主题', style: iconButton }, theme === 'dark' ? '☀ 亮色' : '☾ 暗色'),
        h('button', { type: 'button', onClick: openSandbox, disabled: !state || tab === 'ledger', style: Object.assign({}, iconButton, { color: palette.accentText, borderColor: palette.accent, background: palette.accentSoft, opacity: (!state || tab === 'ledger') ? 0.5 : 1 }) }, '沙盒调参'),
      ),
      dryRun ? h('div', { 'data-testid': 'research-hub-dryrun-banner', style: { padding: '7px 14px', background: palette.warnSoft, borderBottom: `1px solid ${palette.warn}66`, color: palette.warn, fontSize: 12, fontWeight: 700, whiteSpace: 'nowrap', overflowX: 'auto', flexShrink: 0 } }, '演练模式：不改动任何正式基线、老仓 state.json、行情缓存与正式账本') : null,
      h('nav', { style: { display: 'flex', alignItems: 'center', gap: 2, padding: '0 14px', background: palette.panel, borderBottom: `1px solid ${palette.border}`, flexShrink: 0 } },
        tabs.map((item) => h('button', { key: item.id, type: 'button', onClick: () => setTab(item.id), style: tabStyle(item.id) }, item.label)),
        h('div', { style: { flex: 1 } }),
        h('span', { style: { fontSize: 10, color: palette.faint, whiteSpace: 'nowrap' } }, `Phase 2 · 时区 ${scheduler.timezone || 'Asia/Shanghai'} · 调度 ${scheduler.enabled ? '已挂载' : '未挂载'}`),
      ),
      h('div', { style: { flex: 1, minHeight: 0, overflowY: 'auto', padding: '12px 14px 18px' } },
        error ? h('div', { role: 'alert', style: { marginBottom: 10, padding: '9px 11px', border: `1px solid ${palette.danger}55`, background: palette.dangerSoft, color: palette.danger, borderRadius: 8, fontSize: 12 } }, error) : null,
        feedback ? h('div', { role: 'status', style: { marginBottom: 10, padding: '8px 11px', borderRadius: 8, background: palette.okSoft, color: palette.ok, fontSize: 12 } }, feedback) : null,
        tab === 'momentum' ? h(MomentumView, {
          data: momentumData, palette, sub: momentumSub, setSub: setMomentumSub,
          busy: busyAction === 'momentum', onReplay: viewReplay, onSandbox: openSandbox,
          onRefresh: (fetchRemote) => runRefresh('momentum', fetchRemote),
        }) : tab === 'futures' ? h(FuturesView, {
          data: futuresData, palette, busy: busyAction === 'futures', onReplay: viewReplay, onSandbox: openSandbox,
          onRefresh: (fetchRemote) => runRefresh('futures', fetchRemote),
        }) : tab === 'ledger' ? h(LedgerView, {
          data: state && state.ledger, palette, busy: busyAction === 'ledger', dryRun, onReplay: viewReplay,
          onRefresh: () => runRefresh('ledger', false), onAction: ledgerAction, onClear: clearDryRunLedger,
        }) : !active && !loading ? (
          h('div', { style: { maxWidth: 620, margin: '28px auto', padding: '20px 22px', background: palette.panel, border: `1px solid ${palette.border}`, borderRadius: 12 } },
            h('h3', { style: { margin: '0 0 8px', fontSize: 16 } }, '还没有可用回放'),
            h('p', { style: { margin: 0, color: palette.muted, fontSize: 12, lineHeight: 1.7 } }, '宿主会在交易日 08:00:00 冻结盘前计划、09:25:02 抓竞价；也可在此载入已固化的 2026-12-21 真实截面。'),
          )
        ) : shownResult ? h('div', { style: { display: 'grid', gap: 11, minWidth: 0 } },
          active.mode === 'legacy_panel' ? h('div', { style: { padding: '8px 11px', borderRadius: 8, background: palette.warnSoft, border: `1px solid ${palette.warn}55`, color: palette.warn, fontSize: 12, display: 'flex', alignItems: 'center', gap: 10, whiteSpace: 'nowrap', overflowX: 'auto' } },
            h('span', { style: { flex: 1 } }, '检测到旧「投研工具 → 题材催化」的 panel_payload.json 与工作区 overlay，当前为只读适配展示；尚未写入 Research Hub 基线。'),
            h('button', { type: 'button', disabled: stageBusy !== '', onClick: importLegacy, style: Object.assign({}, iconButton, { borderColor: palette.warn, color: palette.warn, background: 'transparent' }) }, stageBusy === 'legacy' ? '导入中…' : '导入为当日基线')) : null,
          h('section', { style: { background: palette.panel, border: `1px solid ${palette.border}`, borderRadius: 10, padding: '10px 12px', display: 'flex', alignItems: 'center', gap: 12, whiteSpace: 'nowrap', overflowX: 'auto' } },
            h('span', { style: { display: 'flex', alignItems: 'center', gap: 8 } },
              h('strong', { style: { fontSize: 17 } }, actionInfo[0]),
              h(Badge, { tone: actionInfo[2], palette }, actionInfo[1]),
            ),
            h('div', { style: { width: 1, height: 24, background: palette.border, flexShrink: 0 } }),
            h('span', { style: { fontSize: 12, color: palette.muted, flex: 1, minWidth: 180, whiteSpace: 'normal', lineHeight: 1.5 } }, shownResult.reason || ''),
            h(Badge, { tone: 'accent', palette }, active.mode === 'live' ? '实时' : active.mode === 'legacy_panel' ? '旧面板只读适配' : active.mode === 'post_open_backfill' ? '盘后回补' : active.mode === 'legacy_import' ? '旧面板导入基线' : '真实截面回放'),
            h(Badge, { tone: 'neutral', palette }, `池 ${((shownResult.diagnostic_summary || {}).pool_size) || (shownResult.candidate_diagnostics || []).length}`),
            h(Badge, { tone: 'ok', palette }, `诊断 ${((shownResult.diagnostic_summary || {}).diagnosed) || (shownResult.candidate_diagnostics || []).length}`),
            h(Badge, { tone: (shownResult.picks || []).length ? 'ok' : 'neutral', palette }, `可买 ${(shownResult.picks || []).length}`),
            sandboxApplied ? h('button', { type: 'button', onClick: () => setSandboxApplied(null), style: Object.assign({}, iconButton, { padding: '4px 8px', fontSize: 11 }) }, '退出沙盒') : null,
          ),
          sandboxApplied ? h('div', { style: { padding: '7px 10px', borderRadius: 8, background: palette.warnSoft, border: `1px solid ${palette.warn}55`, color: palette.warn, fontSize: 11, whiteSpace: 'nowrap' } }, '沙盒模式：下面是参数覆盖后的重算结果，冻结基线没有被修改；点击「退出沙盒」恢复。') : null,
          stageSummary(scheduler, active, palette),
          h(ResultCards, { result: shownResult, palette }),
          h(DiagnosticsTable, { result: shownResult, palette }),
          h(ReviewTimeline, { active, palette }),
          h('details', { style: { background: palette.panel, border: `1px solid ${palette.border}`, borderRadius: 10, padding: '9px 12px' } },
            h('summary', { style: { cursor: 'pointer', fontSize: 12, color: palette.muted, fontWeight: 600 } }, '查看原始引擎结果 JSON（可复制复盘）'),
            h('pre', { style: { margin: '9px 0 0', padding: 10, maxHeight: 300, overflow: 'auto', borderRadius: 8, background: palette.panelAlt, color: palette.text, fontSize: 10, lineHeight: 1.5, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace' } }, JSON.stringify(shownResult, null, 2)),
          ),
        ) : h('div', { style: { padding: 24, color: palette.muted, fontSize: 12 } }, loading ? '正在读取 Research Hub…' : '尚未产出结果'),
      ),
      tab === 'theme' ? h(SandboxDrawer, {
        open: sandboxOpen, palette, draft: sandboxDraft, baseline: baselineConfig, result: sandboxApplied,
        busy: sandboxBusy, error: sandboxError, onChange: setSandboxDraft, onReset: resetSandbox,
        onRun: runSandbox, onClose: () => setSandboxOpen(false),
      }) : h(StrategySandboxDrawer, {
        open: sandboxOpen, palette, title: tab === 'futures' ? '期货CTA 沙盒调参' : (sandboxDraft.track === 'etf' ? 'ETF 轮动沙盒调参' : '观察仓动量沙盒调参'),
        draft: sandboxDraft, fields: strategySandboxFields,
        result: sandboxApplied && sandboxApplied.tab === tab ? { label: tab === 'futures' ? `${(sandboxApplied.result || {}).profile || ''} · ${((sandboxApplied.result || {}).items || []).length} 品种` : `${(sandboxApplied.result || {}).track || ''} 已重算` } : null,
        busy: sandboxBusy, error: sandboxError, onChange: setSandboxDraft, onRun: runSandbox,
        onClose: () => setSandboxOpen(false),
      }),
    )
  }

  function stageSummary(scheduler, active, palette) {
    const bound = scheduler.workspaceBound
    const next1 = scheduler.next && scheduler.next.stage1 ? fmtTime(scheduler.next.stage1) : '—'
    const detail = bound
      ? `定时工作区已绑定；下一次 Stage 1 ${next1}（Asia/Shanghai）`
      : '当前为回放模式；首次打开会尝试把当前工作区绑定给后台定时任务'
    return h('div', { style: { display: 'flex', alignItems: 'center', gap: 8, fontSize: 10, color: palette.faint, whiteSpace: 'nowrap', overflowX: 'auto' } },
      h('span', { style: { width: 6, height: 6, borderRadius: 99, background: bound ? palette.ok : palette.warn } }),
      h('span', null, detail),
      h('span', null, '·'),
      h('span', null, `Stage 2 固定 09:25:02，错过不迟到补跑`),
      h('span', null, '·'),
      h('span', null, `运行时间 ${active && active.status ? fmtTime(active.status.updated_at) : '—'}`),
    )
  }

  function ResearchHubLauncher(props) {
    const size = props && typeof props.size === 'number' ? props.size : 20
    return h('svg', { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.75, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-hidden': true },
      h('rect', { x: 3, y: 4, width: 18, height: 16, rx: 2.5 }),
      h('path', { d: 'M7 15.5V11M11.5 15.5V7.5M16 15.5v-6' }),
      h('path', { d: 'M6.5 17.5h11' }),
    )
  }

  return { ResearchHubPanel, ResearchHubLauncher }
}
