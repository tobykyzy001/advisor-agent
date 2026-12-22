// Research Hub Phase 1 前端真源。由 scripts/build_research_hub_client.mjs 内嵌进 lib/client.js。
// 依赖外层 lib/client.js 词法环境：React 传入本工厂；请求路径/配置/主题变量由工厂内部自带。
function createResearchHub(React) {
  const { useEffect, useMemo, useRef, useState } = React
  const HUB_BASE = '/plugins/advisor-agent/research-hub'
  const THEME_KEY = 'advisor-agent.research-hub.theme'
  const TAB_KEY = 'advisor-agent.research-hub.tab'
  const DRY_KEY = 'advisor-agent.research-hub.dryrun'
  const WORKSPACE_KEY = 'advisor-agent.research-hub.workspace'
  const GENERAL_AGENT_SKILL_IDS = ['macro-regime', 'stock-valuation', 'feishen-trading-logic', 'report-reading', 'bili-video-summary', 'copy-trade', 'watchlist-manager', 'workspace-init']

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
  const nowWorkspace = () => {
    try { return (localStorage.getItem(WORKSPACE_KEY) || '').trim() } catch { return '' }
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
    if (mode === 'volume') text = actual === null || actual === undefined ? '—' : `${passed ? '✓' : '✗'} ${typeof actual === 'string' ? actual : fmtRatioPct(actual)}`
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
            ['排名', '代码', '名称', '所属题材', '角色', '综合分', '记忆分', '竞价高开', '竞价量比', '锚点共识', '可买性', '筹码冷却', '量能门槛', '舒适区间', '阻塞原因'].map((label) => h('th', { key: label, style: th }, label)),
          )),
          h('tbody', null, rows.map((item, index) => h('tr', { key: item.ts_code, style: index === 0 ? { background: palette.rowAlt } : null },
            h('td', { style: Object.assign({}, td, { fontWeight: 700, color: palette.accent }) }, String(item.rank).padStart(2, '0')),
            h('td', { style: Object.assign({}, td, { fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: 11 }) }, item.ts_code),
            h('td', { style: Object.assign({}, td, { fontWeight: 650 }) }, item.name),
            h('td', { style: td }, h('span', { title: (item.also_in_themes || []).map((t) => t.theme_name).join('、') }, `${item.theme_name || '—'}${item.catalyst_level ? ` · ${item.catalyst_level}` : ''}`), (item.also_in_themes || []).length ? h('span', { style: { fontSize: 10, color: palette.faint, marginLeft: 5 } }, `+${item.also_in_themes.length}`) : null),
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
    const holdingExits = result.holding_exits || []
    const card = { background: palette.panel, border: `1px solid ${palette.border}`, borderRadius: 10, padding: '10px 12px', minHeight: 94 }
    return h('div', { style: { display: 'grid', gap: 10 } },
      holdingExits.length ? h('div', { 'data-testid': 'research-hub-holding-exits', style: { border: `1px solid ${palette.danger}`, borderRadius: 10, background: palette.dangerSoft, padding: '10px 12px' } },
        h('div', { style: { fontSize: 12, fontWeight: 700, color: palette.danger, marginBottom: 6 } }, '在途持仓 / 昨日入选 T+1 早盘去留体检'),
        holdingExits.map((it) => h('div', { key: it.ts_code, style: { display: 'flex', gap: 8, flexWrap: 'wrap', fontSize: 12, color: palette.text, marginTop: 4 } },
          h('strong', { style: { color: it.action === 'EXIT_NOW' ? palette.danger : palette.text } }, it.action === 'EXIT_NOW' ? '立即卖出 EXIT_NOW' : it.action),
          h('span', null, `${it.name || ''} ${it.ts_code} · 来源 ${it.source || '—'} · 竞价 ${fmtPct(it.open_pct)}`),
          h('span', { style: { color: palette.muted } }, it.reason || ''),
        )),
        result.intraday_discipline ? h('div', { style: { fontSize: 11, color: palette.danger, marginTop: 7 } }, result.intraday_discipline) : null,
      ) : null,
      result.reason ? h('div', { style: { padding: '8px 11px', borderRadius: 8, background: result.action === 'ANCHOR_OK_NO_COMFORT_TARGET' ? palette.warnSoft : palette.panelAlt, border: `1px solid ${result.action === 'ANCHOR_OK_NO_COMFORT_TARGET' ? palette.warn : palette.borderSoft}55`, color: result.action === 'ANCHOR_OK_NO_COMFORT_TARGET' ? palette.warn : palette.muted, fontSize: 12, lineHeight: 1.6 } }, result.reason) : null,
      h('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 } },
        h('div', { style: card },
          h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 } },
            h('strong', { style: { fontSize: 12 } }, '锚点共识（三路径）'), h(Badge, { tone: anchors.length ? 'ok' : 'danger', palette }, anchors.length ? `${anchors.length} 只确认` : '未确认')),
          anchors.length === 0
            ? h('div', { style: { fontSize: 12, color: palette.muted, lineHeight: 1.55 } }, '10cm龙头、20cm先锋与梯队协同均未达到锚点门槛；今日不把次级跟随当成锚点。')
            : anchors.map((a) => h('div', { key: `${a.theme_id || ''}:${a.ts_code}`, style: { display: 'flex', gap: 9, fontSize: 12, color: palette.text, whiteSpace: 'nowrap' } }, `[${a.theme_name || '题材'}] ${a.name} ${fmtPct(a.open_pct)} · ${a.anchor_type || 'anchor'} · 稳健量比 ${fmtRatioPct(a.robust_auc_ratio)} · 竞价 ${fmtNum(a.auction_amt, 0)}万`)),
        ),
        h('div', { style: card },
          h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 } },
            h('strong', { style: { fontSize: 12 } }, '可买跟随标的'), h(Badge, { tone: picks.length ? 'ok' : 'neutral', palette }, picks.length ? `${picks.length} 只` : 'picks = []')),
          picks.length === 0
            ? h('div', { style: { fontSize: 12, color: palette.muted, lineHeight: 1.55 } }, '未形成入场结论；排序分只用于解释“谁更接近门槛”，不改变空仓语义。')
            : picks.map((p) => h('div', { key: `${p.theme_id || ''}:${p.ts_code}`, style: { display: 'flex', gap: 10, fontSize: 12, whiteSpace: 'nowrap' } }, `#${p.rank} [${p.theme_name || '题材'}] ${p.name} · 综合 ${fmtNum(p.composite_score, 4)} · 仓位系数 ${p.position_scale}`)),
        ),
      ),
    )
  }

  function ThemeRaceOverview({ summaries, selected, onSelect, palette }) {
    if (!summaries || !summaries.length) return null
    return h('div', { 'data-testid': 'research-hub-theme-race', style: { display: 'flex', alignItems: 'stretch', gap: 8, overflowX: 'auto', whiteSpace: 'nowrap' } },
      h('button', { type: 'button', onClick: () => onSelect(''), style: { padding: '7px 10px', borderRadius: 8, border: `1px solid ${!selected ? palette.accent : palette.border}`, background: !selected ? palette.accentSoft : palette.panel, color: !selected ? palette.accentText : palette.muted, fontSize: 11, cursor: 'pointer' } }, `全部热点 (${summaries.length})`),
      summaries.map((s) => {
        const active = selected === s.theme_id
        const tone = s.anchor_confirmed ? palette.ok : palette.warn
        return h('button', { key: s.theme_id, type: 'button', title: s.summary || s.reason || '', onClick: () => onSelect(active ? '' : s.theme_id), style: { textAlign: 'left', padding: '7px 10px', borderRadius: 8, border: `1px solid ${active ? palette.accent : palette.border}`, background: active ? palette.accentSoft : palette.panel, cursor: 'pointer', color: palette.text } },
          h('div', { style: { fontSize: 12, fontWeight: 650 } }, `${s.theme_name || s.theme_id} · ${s.catalyst_level || '—'}级`, h('span', { style: { marginLeft: 7, fontSize: 11, color: tone } }, s.anchor_confirmed ? '锚点确认' : '无锚点'), h('span', { style: { marginLeft: 7, fontSize: 11, color: palette.muted } }, `可买 ${s.pick_count || 0} / 池 ${s.pool_size || 0}`)),
          s.summary ? h('div', { style: { fontSize: 10, color: palette.faint, marginTop: 3, maxWidth: 360, overflow: 'hidden', textOverflow: 'ellipsis' } }, s.summary) : null,
        )
      }),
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
      item(1, '09:00 冻结 Stage 1', { label: stages.stage1 ? stages.stage1.state : '—', tone: STAGE_COLOR[stages.stage1 && stages.stage1.state] || 'neutral' }, `${stages.stage1 ? stages.stage1.detail : ''} · 仅含 T-1 及以前历史，payload ${String(meta.payload_sha256 || '').slice(0, 12)}…`),
      item(2, '09:25:02 抓竞价 Stage 2', { label: stages.stage2 ? stages.stage2.state : '—', tone: STAGE_COLOR[stages.stage2 && stages.stage2.state] || 'neutral' }, `${stages.stage2 ? stages.stage2.detail : ''} · 纯 Python 读取 ${Object.keys(samples).length} 只成员的竞价价量额`),
      item(3, '09:25 截面固化', { label: '同刻快照', tone: 'accent' }, Object.keys(samples).map((code) => `${code} ${fmtPct(samples[code].open_pct)} / 竞价 ${fmtNum(samples[code].auction_amt, 0)}万`).join('；') || '未取得竞价快照'),
      item(4, '数据口径与可复现性', { label: '真实数据', tone: 'ok' }, `${historySource.window_start || '—'} 至 ${historySource.window_end || '—'} · ${(snap.source && (snap.source.method || snap.source.replay || snap.source.live || snap.source.backfill || snap.source.legacy_panel)) || '已固化截面'} · 结果哈希 ${String(active.status && active.status.baseline ? active.status.baseline.result_sha256 : '').slice(0, 12)}…`),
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

  function GeneralAgentDrawer({ open, palette, skills, skill, values, onSkill, onChange, onSubmit, onClose, busy, error, dryRun }) {
    if (!open || !skill) return null
    const inputStyle = { width: '100%', boxSizing: 'border-box', padding: '7px 8px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text, fontSize: 12 }
    const params = skill.params || {}
    return h('div', { style: { position: 'absolute', inset: 0, zIndex: 35, display: 'flex', justifyContent: 'flex-end' } },
      h('div', { onClick: onClose, style: { position: 'absolute', inset: 0, background: palette.overlay } }),
      h('aside', { role: 'dialog', 'aria-label': '宏观与通用投研', 'data-testid': 'research-hub-agent-drawer', style: { position: 'relative', width: 410, maxWidth: '94%', height: '100%', background: palette.panel, borderLeft: `1px solid ${palette.border}`, boxShadow: palette.shadow, display: 'flex', flexDirection: 'column' } },
        h('div', { style: { padding: '13px 15px', borderBottom: `1px solid ${palette.border}`, display: 'flex', justifyContent: 'space-between', alignItems: 'center' } },
          h('div', null, h('strong', { style: { fontSize: 14 } }, '宏观与通用投研'), h('div', { style: { fontSize: 11, color: palette.muted, marginTop: 3 } }, '复用外层投顾技能，自动定向到当前 Research Hub 目标工作区')),
          h('button', { type: 'button', onClick: onClose, style: { border: 0, background: 'transparent', color: palette.muted, fontSize: 20, cursor: 'pointer' } }, '×')),
        h('div', { style: { padding: 15, overflowY: 'auto', flex: 1, display: 'grid', gap: 10, alignContent: 'start' } },
          dryRun ? h('div', { style: { padding: '7px 9px', borderRadius: 8, background: palette.warnSoft, color: palette.warn, fontSize: 11, lineHeight: 1.6 } }, 'Dry-Run 开启：本次仅输出研究报告与对话结论，禁止回写正式 state / watchlist / pool / holdings。') : null,
          h('div', null, h('label', { style: { display: 'block', fontSize: 11, color: palette.muted, marginBottom: 4 } }, '选择投研技能'),
            h('select', { value: skill.id, onChange: (e) => onSkill(e.target.value), style: inputStyle }, skills.map((item) => h('option', { key: item.id, value: item.id }, `${item.label}（${item.id}）`)))),
          skill.description ? h('div', { style: { fontSize: 11, color: palette.muted, lineHeight: 1.65 } }, skill.description) : null,
          Object.keys(params).map((key) => {
            const spec = params[key] || {}
            const fallback = spec.default === '__today_cn__' ? new Date().toISOString().slice(0, 10) : (spec.default !== undefined ? spec.default : '')
            const value = values[key] !== undefined ? values[key] : fallback
            let control
            if (spec.type === 'select') {
              control = h('select', { value, onChange: (e) => onChange(key, e.target.value), style: inputStyle }, (spec.options || []).map((opt) => h('option', { key: opt.value, value: opt.value }, opt.label || opt.value)))
            } else if (spec.type === 'textarea') {
              control = h('textarea', { value, rows: spec.rows || 4, onChange: (e) => onChange(key, e.target.value), placeholder: spec.placeholder || '', style: Object.assign({}, inputStyle, { resize: 'vertical', fontFamily: 'inherit' }) })
            } else {
              control = h('input', { type: spec.type === 'number' ? 'number' : 'text', value, onChange: (e) => onChange(key, e.target.value), placeholder: spec.placeholder || '', style: inputStyle })
            }
            return h('div', { key }, h('label', { style: { display: 'block', fontSize: 11, color: palette.muted, marginBottom: 4 } }, spec.label || key, spec.required ? ' *' : ''), control, spec.hint ? h('div', { style: { fontSize: 10, color: palette.faint, lineHeight: 1.5, marginTop: 3 } }, spec.hint) : null)
          }),
          error ? h('div', { style: { padding: '8px 10px', borderRadius: 8, background: palette.dangerSoft, color: palette.danger, fontSize: 12 } }, error) : null),
        h('div', { style: { padding: '11px 15px', borderTop: `1px solid ${palette.border}`, display: 'flex', justifyContent: 'flex-end', gap: 8 } },
          h('button', { type: 'button', onClick: onClose, style: { padding: '7px 12px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text, cursor: 'pointer' } }, '取消'),
          h('button', { type: 'button', disabled: busy || !skill, onClick: onSubmit, style: { padding: '8px 15px', borderRadius: 7, border: 0, background: palette.accent, color: '#fff', fontWeight: 700, cursor: busy ? 'wait' : 'pointer', opacity: busy ? 0.65 : 1 } }, busy ? '投递中…' : `投递 ${skill.label || skill.id}`)),
      ))
  }

  function MomentumView({ data, palette, sub, setSub, busy, dryRun, sandboxActive, onExitSandbox, onAgent, onRefresh, onSandbox, onReplay }) {
    const [psFilter, setPsFilter] = useState('')
    const [poolFilter, setPoolFilter] = useState('all')
    const [search, setSearch] = useState('')
    const stock = (data && data.stock_momentum) || {}
    const etf = (data && data.etf_rotation) || {}
    const confirmed = (data && data.confirmed) || {}
    const stockConfirmed = confirmed.stock || null
    const etfConfirmed = confirmed.etf || null
    const pool = (data && data.watchlist_pool) || { count: 0, items: [], ps_groups: {}, ps_group_rows: [] }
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
    const previewStockMap = {}
    stockRows.forEach((d) => { previewStockMap[d.ts_code] = d })
    const previewEtfMap = {}
    etfRows.forEach((d) => { previewEtfMap[d.ts_code] = d })
    const watchItems = (pool.items || []).filter((item) => {
      if (psFilter && (item.ps || '未分组') !== psFilter) return false
      if (poolFilter === 'confirmed' && !item.in_confirmed_stock) return false
      if (poolFilter === 'candidate' && item.in_confirmed_stock) return false
      if (search.trim()) {
        const text = `${item.ts_code} ${item.name} ${item.ps} ${item.note} ${item.source}`.toLowerCase()
        if (!text.includes(search.trim().toLowerCase())) return false
      }
      return true
    })
    const rowAgentButtons = (item) => h('div', { style: { display: 'flex', gap: 5 } },
      h('button', { type: 'button', onClick: () => onAgent('stock-valuation', { symbol: item.ts_code }), style: Object.assign({}, btn, { padding: '3px 7px', fontSize: 10 }) }, '估值'),
      h('button', { type: 'button', onClick: () => onAgent('feishen-trading-logic', { question: `单股诊断：${item.name || ''} ${item.ts_code}`.trim(), mode: 'stock', symbols: `${item.ts_code} ${item.name || ''}`.trim() }), style: Object.assign({}, btn, { padding: '3px 7px', fontSize: 10 }) }, '飞神'))
    const cards = h('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 } },
      h('div', { style: { padding: '11px 13px', borderRadius: 10, background: palette.panel, border: `1px solid ${palette.border}` } },
        h('div', { style: { display: 'flex', justifyContent: 'space-between', marginBottom: 7 } }, h('strong', { style: { fontSize: 13 } }, '观察仓个股 · 周频双榜'), h(Badge, { tone: stock.status === 'ok' ? 'ok' : 'warn', palette }, stock.status === 'ok' ? `目标 ${((stock.diff || {}).kept || []).length + ((stock.diff || {}).added || []).length} / 16` : '基线可读 / 预览待补')),
        stock.status === 'ok' ? h('div', { style: { fontSize: 11, color: palette.muted, lineHeight: 1.8, whiteSpace: 'nowrap', overflowX: 'auto' } },
          h('div', null, `市场状态 ${stock.regime || '—'} · mom60 中位 ${fmtPct((stock.regime_median_mom60 || 0) * 100)} · 大盘状态关 ${stock.market_guard_enabled ? '开' : '关'}`),
          h('div', null, `21日实现波动 ${fmtPct((((stock.vol_target || {}).realized_vol) || 0) * 100)} · vol_scale ${fmtNum((stock.vol_target || {}).vol_scale, 3)} · 有效单票 ${fmtPct((((stock.vol_target || {}).effective_single_weight) || 0) * 100)}`),
          h('div', null, `保留 ${((stock.diff || {}).kept || []).length} · 新增 ${((stock.diff || {}).added || []).length} · 剔除 ${((stock.diff || {}).removed || []).length} · buffer24`),
        ) : h('div', { style: { fontSize: 11, color: palette.warn, lineHeight: 1.7 } }, stock.gap || stock.error || '尚无最新排名预览；仍可只读查看下方已定组合与观察仓。'),
      ),
      h('div', { style: { padding: '11px 13px', borderRadius: 10, background: palette.panel, border: `1px solid ${palette.border}` } },
        h('div', { style: { display: 'flex', justifyContent: 'space-between', marginBottom: 7 } }, h('strong', { style: { fontSize: 13 } }, 'ETF 截面轮动 · K=4'), h(Badge, { tone: etf.status === 'ok' ? 'ok' : 'warn', palette }, etf.status === 'ok' ? `权益 ${(etf.target_holdings || []).length} / ${etf.k || 4}` : '基线可读 / 预览待补')),
        etf.status === 'ok' ? h('div', { style: { fontSize: 11, color: palette.muted, lineHeight: 1.8 } },
          h('div', null, `防御槽 ${(etf.defensive || {}).ts_code || '511880.SH'} × ${(etf.defensive || {}).slots || 0} 份 · 权重 ${fmtPct((((etf.defensive || {}).weight) || 0) * 100)} · 缓冲前 ${etf.buffer || '—'} 名`),
          (etf.qdii_warnings || []).length ? h('div', { style: { color: palette.warn, marginTop: 4 } }, `QDII 人工核溢价：${(etf.qdii_warnings || []).join('；')}`) : h('div', null, 'QDII：本期入选持仓无跨境溢价提示'),
        ) : h('div', { style: { fontSize: 11, color: palette.warn, lineHeight: 1.7 } }, etf.gap || etf.error || '尚无最新排名预览；仍可只读查看已定 ETF 持仓与防御槽。'),
      ),
    )
    const confirmedView = h('div', { style: { display: 'grid', gap: 11 } },
      h('div', { style: tableShell(palette) },
        h('div', { style: { padding: '9px 12px', display: 'flex', alignItems: 'center', gap: 9, borderBottom: `1px solid ${palette.borderSoft}`, whiteSpace: 'nowrap', overflowX: 'auto' } },
          h('strong', { style: { fontSize: 13 } }, '个股动量已定持仓'),
          h('span', { style: { fontSize: 11, color: palette.muted } }, `output/momentum/state.json · 上次调仓 ${(stockConfirmed && stockConfirmed.as_of) || '—'} · 仓位缩放 ${fmtNum(stockConfirmed && stockConfirmed.vol_scale, 3)} · 实现波动 ${fmtPct(((stockConfirmed && stockConfirmed.realized_vol) || 0) * 100)} · 股票腿 ${fmtPct(((stockConfirmed && stockConfirmed.equity_pct) || 0) * 100)} · 现金 ${fmtPct(((stockConfirmed && stockConfirmed.cash_pct) || 0) * 100)}`),
          stockConfirmed && stockConfirmed.regime ? h(Badge, { tone: 'neutral', palette }, `市场状态 ${stockConfirmed.regime}`) : null),
        !stockConfirmed ? h('div', { style: { padding: 14, fontSize: 12, color: palette.muted } }, '尚无 output/momentum/state.json 正式组合。') : h('div', { style: tableWrap }, h('table', { style: { width: '100%', minWidth: 1180, borderCollapse: 'collapse', whiteSpace: 'nowrap' } },
          h('thead', null, h('tr', null, ['代码', '名称', '权重', '库内最新价', '行情日', '景气板块 PS', '跟踪备注', '最新截面动作', 'Agent'].map((x) => h('th', { key: x, style: th }, x)))),
          h('tbody', null, (stockConfirmed.positions || []).map((pos) => {
            const preview = previewStockMap[pos.ts_code]
            const action = preview ? (ACTION_TAG_COPY[preview.action_tag] || preview.action_tag) : '—'
            return h('tr', { key: pos.ts_code },
              h('td', { style: td }, pos.ts_code), h('td', { style: Object.assign({}, td, { fontWeight: 650 }) }, pos.name || '—'), h('td', { style: Object.assign({}, td, { fontWeight: 700, color: palette.accentText }) }, fmtPct((pos.weight || 0) * 100)), h('td', { style: td }, fmtNum(pos.latest_close, 3)), h('td', { style: td }, pos.latest_date || '—'), h('td', { style: td }, pos.ps || '—'), h('td', { style: Object.assign({}, td, { color: palette.muted }) }, pos.note || '—'), h('td', { style: Object.assign({}, td, { color: preview && preview.action_tag === 'zero_out' ? palette.danger : palette.ok }) }, action), h('td', { style: td }, rowAgentButtons(pos)))
          })))),
        stock.status === 'ok' && (stock.diff || {}).added && (stock.diff || {}).added.length ? h('div', { style: { padding: '8px 12px', fontSize: 11, color: palette.ok, borderTop: `1px solid ${palette.borderSoft}` } }, `最新截面拟新增：${(stock.diff.added || []).join('、')}`) : null,
      ),
      h('div', { style: tableShell(palette) },
        h('div', { style: { padding: '9px 12px', display: 'flex', alignItems: 'center', gap: 9, borderBottom: `1px solid ${palette.borderSoft}`, whiteSpace: 'nowrap', overflowX: 'auto' } },
          h('strong', { style: { fontSize: 13 } }, 'ETF 轮动已定持仓'),
          h('span', { style: { fontSize: 11, color: palette.muted } }, `output/etf-rotation/state.json · 上次调仓 ${(etfConfirmed && etfConfirmed.as_of) || '—'} · 权益 ${fmtPct(((etfConfirmed && etfConfirmed.equity_pct) || 0) * 100)} · 现金 ${fmtPct(((etfConfirmed && etfConfirmed.cash_pct) || 0) * 100)}`),
          etfConfirmed && etfConfirmed.defensive ? h(Badge, { tone: 'neutral', palette }, `防御槽 ${etfConfirmed.defensive.ts_code || '511880.SH'} × ${etfConfirmed.defensive.slots || 0} · ${fmtPct((etfConfirmed.defensive.weight || 0) * 100)}`) : null),
        !etfConfirmed ? h('div', { style: { padding: 14, fontSize: 12, color: palette.muted } }, '尚无 output/etf-rotation/state.json 正式组合。') : h('div', { style: tableWrap }, h('table', { style: { width: '100%', minWidth: 900, borderCollapse: 'collapse', whiteSpace: 'nowrap' } },
          h('thead', null, h('tr', null, ['代码', '名称', '权重', '库内最新价', '行情日', '备注', '最新截面动作'].map((x) => h('th', { key: x, style: th }, x)))),
          h('tbody', null, (etfConfirmed.positions || []).map((pos) => {
            const preview = previewEtfMap[pos.ts_code]
            return h('tr', { key: pos.ts_code },
              h('td', { style: td }, pos.ts_code), h('td', { style: Object.assign({}, td, { fontWeight: 650 }) }, pos.name || '—'), h('td', { style: Object.assign({}, td, { fontWeight: 700, color: palette.accentText }) }, fmtPct((pos.weight || 0) * 100)), h('td', { style: td }, fmtNum(pos.latest_close, 3)), h('td', { style: td }, pos.latest_date || '—'), h('td', { style: Object.assign({}, td, { color: palette.muted }) }, pos.note || '—'), h('td', { style: Object.assign({}, td, { color: preview && preview.action_tag === 'zero_out' ? palette.danger : palette.ok }) }, preview ? (ACTION_TAG_COPY[preview.action_tag] || preview.action_tag) : '—'))
          })))),
        etf.status === 'ok' && (etf.diff || {}).added && (etf.diff || {}).added.length ? h('div', { style: { padding: '8px 12px', fontSize: 11, color: palette.ok, borderTop: `1px solid ${palette.borderSoft}` } }, `最新截面拟新增：${(etf.diff.added || []).join('、')}`) : null,
      ),
    )
    const psRows = pool.ps_group_rows && pool.ps_group_rows.length ? pool.ps_group_rows : Object.keys(pool.ps_groups || {}).map((key) => ({ ps: key, count: pool.ps_groups[key] }))
    const watchlistView = h('div', { style: { display: 'grid', gap: 9 } },
      h('div', { style: { display: 'flex', alignItems: 'center', gap: 7, overflowX: 'auto' } },
        h('button', { type: 'button', onClick: () => setPsFilter(''), style: pill(!psFilter) }, `全部 PS (${pool.count || 0})`),
        psRows.map((row) => h('button', { key: row.ps, type: 'button', onClick: () => setPsFilter(row.ps), style: pill(psFilter === row.ps) }, `${row.ps} (${row.count})`)),
        h('div', { style: { flex: 1 } }),
        h('input', { value: search, onChange: (e) => setSearch(e.target.value), placeholder: '搜索代码 / 名称 / 备注', style: { padding: '6px 9px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text, fontSize: 12, width: 190 } })),
      h('div', { style: { display: 'flex', gap: 7, alignItems: 'center' } },
        [['all', '全部观察仓'], ['confirmed', '已在动量正式仓内'], ['candidate', '观察候选中']].map(([key, label]) => h('button', { key, type: 'button', onClick: () => setPoolFilter(key), style: pill(poolFilter === key) }, label)),
        h('span', { style: { fontSize: 11, color: palette.faint } }, `展示 ${watchItems.length} / ${pool.count || 0} · 来自 output/watchlist/watchlist.yaml 只读扫描`)),
      h('div', { style: tableShell(palette) }, h('div', { style: tableWrap }, h('table', { style: { width: '100%', minWidth: 1480, borderCollapse: 'collapse', whiteSpace: 'nowrap' } },
        h('thead', null, h('tr', null, ['代码', '名称', '景气板块 PS', '来源', '正式仓状态', '最新价(行情日)', '近20日涨幅', '跟踪逻辑与备注 note', '入池日期', 'Agent'].map((x) => h('th', { key: x, style: th }, x)))),
        h('tbody', null, watchItems.map((item) => h('tr', { key: item.ts_code },
          h('td', { style: td }, item.ts_code), h('td', { style: Object.assign({}, td, { fontWeight: 650 }) }, item.name), h('td', { style: td }, item.ps || '—'), h('td', { style: td }, item.source || '—'),
          h('td', { style: Object.assign({}, td, { color: item.in_confirmed_stock ? palette.ok : palette.muted }) }, item.in_confirmed_stock ? '已在动量正式仓内' : '观察候选中'),
          h('td', { style: Object.assign({}, td, { color: item.quote_status === 'ok' ? palette.text : palette.warn }) }, `${fmtNum(item.latest_close, 3)}${item.latest_date ? ` (${item.latest_date})` : ''}`),
          h('td', { style: td }, item.mom20 === null || item.mom20 === undefined ? '—' : fmtPct(item.mom20 * 100)),
          h('td', { style: Object.assign({}, td, { color: palette.muted, whiteSpace: 'normal', minWidth: 280, maxWidth: 520 }) }, item.note || '—'), h('td', { style: td }, item.added_at || '—'), h('td', { style: td }, rowAgentButtons(item)),
        )))))),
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
      h('div', { style: { display: 'flex', alignItems: 'center', gap: 7, overflowX: 'auto', padding: '6px 8px', borderRadius: 8, background: palette.panelAlt, border: `1px solid ${palette.borderSoft}` } },
        h('strong', { style: { fontSize: 11, color: palette.muted, whiteSpace: 'nowrap' } }, 'Agent 投研协同'),
        h('button', { type: 'button', onClick: () => onAgent('prosperity-picking', { action: 'screen', scope: 'new' }), style: btn }, '景气板块复核 (screen)'),
        h('button', { type: 'button', onClick: () => onAgent('prosperity-picking', { action: 'pick', scope: 'all' }), style: btn }, '景气选股入池 (pick)'),
        h('button', { type: 'button', onClick: () => onAgent('w-bottom-screener', {}), style: btn }, '观察仓 W底筛查'),
        h('button', { type: 'button', onClick: () => onAgent('etf-rotation', { action: 'pool-build' }), style: btn }, '重建 ETF 池 (pool-build)'),
        h('button', { type: 'button', title: dryRun ? '关闭 Dry-Run 后可执行正式回写 state.json' : '按当前子视图投递正式调仓会话', onClick: () => sub === 'etf' ? onAgent('etf-rotation', { action: 'run' }) : onAgent('momentum-rotation', { mode: dryRun ? 'snapshot' : 'rebalance' }), style: Object.assign({}, btn, { borderColor: dryRun ? palette.warn : palette.accent, color: dryRun ? palette.warn : palette.accentText }) }, dryRun ? '动量/ETF 投研复盘 (只读)' : '正式调仓会话')),
      h('div', { style: { display: 'flex', alignItems: 'center', gap: 7, overflowX: 'auto' } },
        [['confirmed', '当前已定组合'], ['watchlist', '观察仓池 (watchlist)'], ['stock', '个股周频双榜预览 (16仓)'], ['etf', 'ETF 截面轮动预览 (K=4)']].map(([key, label]) => h('button', { key, type: 'button', onClick: () => setSub(key), style: pill(sub === key) }, label)),
        h('div', { style: { flex: 1 } }),
        (data.rt_bar_count || 0) > 0 ? h(Badge, { tone: 'warn', palette }, `盘中临时K线 (rt=1) × ${data.rt_bar_count} · 建议收盘后复核`) : null,
        stock.weekly_guard_triggered ? h(Badge, { tone: 'warn', palette }, `距上次调仓 ${stock.days_since_prev_rebalance} 日 · 周中只读预览（不洗老仓）`) : null,
        h('button', { type: 'button', disabled: busy, onClick: () => onRefresh(false), style: btn }, busy ? '重算中…' : '本地重算'),
        h('button', { type: 'button', disabled: busy, onClick: () => onRefresh(true), style: btn }, '刷库并预览 (--dry-run)'),
        h('button', { type: 'button', onClick: onSandbox, style: Object.assign({}, btn, { background: palette.accentSoft, borderColor: palette.accent, color: palette.accentText }) }, '沙盒调参'),
        sandboxActive ? h('button', { type: 'button', onClick: onExitSandbox, style: Object.assign({}, btn, { color: palette.warn, borderColor: palette.warn }) }, '退出沙盒') : null,
      ),
      data.status === 'baseline_only' ? h('div', { style: { padding: '8px 11px', borderRadius: 8, background: palette.warnSoft, border: `1px solid ${palette.warn}55`, color: palette.warn, fontSize: 12, whiteSpace: 'nowrap', overflowX: 'auto' } }, `只读基线已加载；待刷库/重算补齐排名预览：${(data.gaps || []).slice(0, 2).join('；') || '个别标的缺行情'}`) : null,
      cards,
      sub === 'confirmed' ? confirmedView : sub === 'watchlist' ? watchlistView : (sub === 'stock' || sub === 'etf') ? h('div', { style: { display: 'grid', gap: 11 } }, sub === 'stock' ? stockTable : etfTable) : confirmedView,
    )
  }

  function FuturesView({ data, palette, busy, dryRun, onAgent, onRefresh, onSandbox, onReplay }) {
    const [sector, setSector] = useState('')
    const [filter, setFilter] = useState('all')
    const [sortBy, setSortBy] = useState('focus')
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
    const topN = Number(data.top_n || (data.params && data.params.top_n) || 0)
    const summary = data.summary || {}
    const exp = summary.exposure || {}
    const counts = summary.action_counts || {
      rebalance: items.filter((item) => /^需调仓/.test(item.rebalance_action || '')).length,
      roll: items.filter((item) => item.rebalance_action === '换月移仓').length,
      buffered: items.filter((item) => item.rebalance_action === '缓冲带免动').length,
      aligned: items.filter((item) => item.rebalance_action === '持仓一致').length,
      flat: items.filter((item) => item.rebalance_action === '空仓观望').length,
      init: items.filter((item) => item.rebalance_action === '首建').length,
    }
    const risk = summary.risk || {}
    const absWeight = (item) => Math.abs(Number(item.exec_weight_pct ?? item.weight_pct ?? 0))
    const absTarget = (item) => Math.abs(Number(item.target_weight_pct ?? 0))
    const absComp = (item) => Math.abs(Number(item.composite ?? 0))
    const isUrgent = (item) => /需调仓|换月|首建/.test(item.rebalance_action || '')
    const conclusionOrder = (a, b) => (
      Number(isUrgent(b)) - Number(isUrgent(a))
      || absWeight(b) - absWeight(a)
      || absComp(b) - absComp(a)
    )
    const strongLong = items.filter((item) => item.bucket === '三期共振强多').slice().sort(conclusionOrder)
    const strongShort = items.filter((item) => item.bucket === '三期共振强空').slice().sort(conclusionOrder)
    const watchWindow = items.filter((item) => /顺大逆小|回调窗|反弹窗|多头回调|空头反弹/.test(item.bucket || '')).slice().sort(conclusionOrder)
    const focusItems = items.filter((item) => /周期错配/.test(item.bucket || '') || /需调仓|换月/.test(item.rebalance_action || '') || item.mid_divergence).slice().sort(conclusionOrder)
    const filtered = items.filter((item) => {
      if (sector && item.sector !== sector) return false
      if (filter === 'strong_long') return item.bucket === '三期共振强多'
      if (filter === 'strong_short') return item.bucket === '三期共振强空'
      if (filter === 'watch_window') return /顺大逆小|回调窗|反弹窗|多头回调|空头反弹/.test(item.bucket || '')
      if (filter === 'focus') return /周期错配/.test(item.bucket || '') || /需调仓|换月/.test(item.rebalance_action || '') || item.mid_divergence
      if (filter === 'selected') return Boolean(item.selected_in_top_n)
      return true
    }).slice().sort((a, b) => {
      if (sortBy === 'sector') return String(a.sector).localeCompare(String(b.sector)) || Math.abs(b.composite || 0) - Math.abs(a.composite || 0)
      if (sortBy === 'composite') return (b.composite || 0) - (a.composite || 0)
      if (sortBy === 'rebalance') return Number(/需调仓|换月/.test(b.rebalance_action || '')) - Number(/需调仓|换月/.test(a.rebalance_action || '')) || Math.abs(b.composite || 0) - Math.abs(a.composite || 0)
      if (sortBy === 'weight') return absWeight(b) - absWeight(a) || absTarget(b) - absTarget(a) || absComp(b) - absComp(a)
      return Number(isUrgent(b)) - Number(isUrgent(a))
        || Number(/三期共振强/.test(b.bucket || '')) - Number(/三期共振强/.test(a.bucket || ''))
        || absWeight(b) - absWeight(a)
        || absTarget(b) - absTarget(a)
        || absComp(b) - absComp(a)
    })
    const th = { padding: '7px 10px', textAlign: 'left', fontSize: 11, color: palette.muted, background: palette.tableHead, borderBottom: `1px solid ${palette.border}`, whiteSpace: 'nowrap' }
    const td = { padding: '8px 10px', fontSize: 12, borderBottom: `1px solid ${palette.borderSoft}`, whiteSpace: 'nowrap' }
    const chip = (active) => ({ padding: '5px 10px', borderRadius: 99, border: `1px solid ${active ? palette.accent : palette.border}`, background: active ? palette.accentSoft : palette.panelAlt, color: active ? palette.accentText : palette.muted, fontSize: 11, cursor: 'pointer' })
    const dirColor = (value) => value === '多' ? palette.ok : (value === '空' ? palette.danger : palette.muted)
    const actionColor = (action) => /^需调仓/.test(action || '') ? palette.danger : (action === '换月移仓' ? palette.accent : (action === '缓冲带免动' ? palette.warn : palette.muted))
    const conclusionCard = (title, rows, tone, key, tint) => h('button', { type: 'button', onClick: () => setFilter(filter === key ? 'all' : key), style: { textAlign: 'left', padding: '10px 12px', borderRadius: 10, background: filter === key ? tint : palette.panel, border: `1px solid ${filter === key ? tone : palette.border}`, cursor: 'pointer', color: palette.text, minWidth: 0 } },
      h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 } }, h('strong', { style: { fontSize: 12, color: tone } }, title), h('span', { style: { fontSize: 11, color: palette.muted } }, `${rows.length} 个`)),
      h('div', { style: { fontSize: 11, color: palette.muted, lineHeight: 1.65, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' } }, rows.length ? rows.slice(0, 6).map((it) => `${it.name} ${fmtNum(it.composite, 2)} / ${fmtNum(it.exec_weight_pct, 1)}%`).join(' · ') + (rows.length > 6 ? ` · 等 ${rows.length} 个` : '') : '暂无'))
    const metric = (label, value, color) => h('span', { style: { display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11, color: palette.muted } }, h('span', null, label), h('strong', { style: { color: color || palette.text } }, value))
    const threeCycle = (it) => h('div', { style: { display: 'flex', alignItems: 'center', gap: 5, fontSize: 11 } },
      h('span', { style: { color: dirColor(it.short_dir) } }, `近 ${it.short_dir}`), h('span', { style: { color: palette.faint } }, '/'),
      h('span', { style: { color: dirColor(it.mid_dir) } }, `中 ${it.mid_dir}${it.mid_divergence ? '*' : ''}`), h('span', { style: { color: palette.faint } }, '/'),
      h('span', { style: { color: dirColor(it.long_dir) } }, `远 ${it.long_dir}`))
    return h('div', { style: { display: 'grid', gap: 11 } },
      h('div', { style: { display: 'flex', alignItems: 'center', gap: 8, overflowX: 'auto' } },
        h('strong', { style: { fontSize: 13, whiteSpace: 'nowrap' } }, '三周期共振结论总览'), h('span', { style: { fontSize: 10, color: palette.faint, whiteSpace: 'nowrap' } }, '先看结论，点击卡片筛选下方明细'),
        h('div', { style: { flex: 1 } }),
        h('button', { type: 'button', onClick: () => onAgent('futures-signal', { mode: 'hybrid', profile: data.profile || 'core2_rp', universe: data.params.universe || 'standard', top_n: topN, write_state: 'snapshot', review_top: '3' }), style: { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.accent}`, background: palette.accentSoft, color: palette.accentText, fontWeight: 600 } }, '重点共振基本面复核'),
        h('button', { type: 'button', disabled: dryRun, title: dryRun ? '先关闭 Dry-Run 演练模式' : '正式回写 output/futures-signal/state.json', onClick: () => onAgent('futures-signal', { mode: 'quant', profile: data.profile || 'core2_rp', universe: data.params.universe || 'standard', top_n: topN, write_state: 'update' }), style: { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: dryRun ? palette.faint : palette.text, opacity: dryRun ? 0.55 : 1 } }, '正式更新状态'),
        h('button', { type: 'button', disabled: busy, onClick: () => onRefresh(false), style: { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text } }, busy ? '重算中…' : '本地重算'),
        h('button', { type: 'button', disabled: busy, onClick: () => onRefresh(true), style: { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text } }, '刷库并预览 (--dry-run)'),
        h('button', { type: 'button', onClick: onSandbox, style: { padding: '6px 10px', borderRadius: 7, border: `1px solid ${palette.accent}`, background: palette.accentSoft, color: palette.accentText, fontWeight: 600 } }, '沙盒调参')),
      h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(4,1fr)', gap: 10 } },
        conclusionCard('三期共振强多', strongLong, palette.ok, 'strong_long', palette.okSoft),
        conclusionCard('三期共振强空', strongShort, palette.danger, 'strong_short', palette.dangerSoft),
        conclusionCard('顺大逆小观察窗', watchWindow, palette.warn, 'watch_window', palette.warnSoft),
        conclusionCard('周期错配 & 调仓/换月关注', focusItems, palette.accent, 'focus', palette.accentSoft)),
      h('div', { style: { display: 'flex', alignItems: 'center', gap: 13, padding: '8px 11px', borderRadius: 9, background: palette.panel, border: `1px solid ${palette.border}`, overflowX: 'auto', whiteSpace: 'nowrap' } },
        h(Badge, { tone: 'accent', palette }, data.profile_label || data.profile || 'core2_rp'),
        topN > 0 ? h(Badge, { tone: 'ok', palette }, `精选 Top-${topN}`) : null,
        metric('多头/空头/净', `+${fmtNum(exp.long_pct, 1)}% / ${fmtNum(exp.short_pct, 1)}% / ${fmtNum(exp.net_pct, 1)}%`, palette.accentText),
        metric('二阶波控', `${fmtPct((data.params.portfolio_vol_target || 0) * 100, 1)} / ${fmtPct((data.params.portfolio_base_vol || 0) * 100, 1)} → ${fmtNum(data.params.portfolio_vol_multiplier, 2)}x`),
        metric('需调仓', String(counts.rebalance || 0), palette.danger), metric('换月', String(counts.roll || 0), palette.accent),
        metric('缓冲免动', String(counts.buffered || 0), palette.warn), metric('持仓一致', String(counts.aligned || 0), palette.muted),
        metric('空仓观望', String(counts.flat || 0), palette.muted), metric('首建', String(counts.init || 0), palette.ok),
        metric('风险', `换月 ${(risk.roll_alerts || []).length} · 高波 ${(risk.high_volatility || []).length} · 禁Carry ${(risk.seasonal_no_carry || []).length}`, palette.warn)),
      h('div', { style: { display: 'flex', gap: 7, overflowX: 'auto', alignItems: 'center' } },
        h('button', { type: 'button', onClick: () => setSector(''), style: chip(!sector) }, '七大板块'),
        (data.sector_summary || []).map((row) => h('button', { key: row.sector, type: 'button', onClick: () => setSector(row.sector), style: chip(sector === row.sector) }, `${row.sector} ${fmtNum(row.mean_composite, 2)} · Carry ${fmtNum(row.mean_carry_ema20, 1)}% · 多${row.long_count}/空${row.short_count}`))),
      h('div', { style: { display: 'flex', gap: 7, overflowX: 'auto', alignItems: 'center' } },
        [['all', `全部 (${items.length})`], ['strong_long', '共振强多'], ['strong_short', '共振强空'], ['watch_window', '顺大逆小'], ['focus', '调仓/背离关注'], ...(topN > 0 ? [['selected', `仅看入选持仓 (${items.filter((item) => item.selected_in_top_n).length})`]] : [])].map(([key, label]) => h('button', { key, type: 'button', onClick: () => setFilter(key), style: chip(filter === key) }, label)),
        h('select', { value: sortBy, onChange: (e) => setSortBy(e.target.value), style: { padding: '5px 8px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text, fontSize: 11 } },
          h('option', { value: 'focus' }, '排序：重点/仓位优先'), h('option', { value: 'weight' }, '排序：按仓位绝对值'), h('option', { value: 'composite' }, '排序：综合分从高到低'), h('option', { value: 'rebalance' }, '排序：需调仓优先'), h('option', { value: 'sector' }, '排序：按板块')),
        h('div', { style: { flex: 1 } }), h('span', { style: { fontSize: 11, color: palette.faint, whiteSpace: 'nowrap' } }, `展示 ${filtered.length} / ${items.length} · 数据 ${data.as_of || '—'}`)),
      h('div', { style: tableShell(palette) }, h('div', { style: tableWrap }, h('table', { 'data-testid': 'research-hub-futures-table', style: { width: '100%', minWidth: 1960, borderCollapse: 'collapse', whiteSpace: 'nowrap' } },
        h('thead', null, h('tr', null, ['品种', '板块', '共振结论', '综合分', '三周期 (近 / 中 / 远)', '执行权%', '调仓状态', 'Carry_EMA20 & 近/远月配对', '主力合约 & 现价(日涨跌)', '3年分位 / 20日波动', '仓单变动 & 交割提醒', 'Agent'].map((x) => h('th', { key: x, style: th }, x)))),
        h('tbody', null, filtered.map((it) => h('tr', { key: it.code },
          h('td', { style: td }, h('strong', { style: { fontSize: 12 } }, it.name), h('div', { style: { fontSize: 10, color: palette.faint, marginTop: 2 } }, `${it.code}${topN > 0 && it.selection_rank ? ` · #${it.selection_rank} ${it.selection_source || ''}` : ''}`)),
          h('td', { style: td }, it.sector),
          h('td', { style: Object.assign({}, td, { whiteSpace: 'normal', minWidth: 260, maxWidth: 360 }) }, h(Badge, { tone: /强多/.test(it.bucket || '') ? 'ok' : (/强空/.test(it.bucket || '') ? 'danger' : (/顺大逆小|回调窗|反弹窗/.test(it.bucket || '') ? 'warn' : 'neutral')), palette }, it.bucket || '—'), h('div', { style: { fontSize: 10, color: palette.muted, marginTop: 3 } }, String(it.advice || '').split('，')[0])),
          h('td', { style: Object.assign({}, td, { fontWeight: 760, fontSize: 13, color: (it.composite || 0) >= 0.2 ? palette.ok : ((it.composite || 0) <= -0.2 ? palette.danger : palette.muted) }) }, fmtNum(it.composite, 3)),
          h('td', { style: td }, threeCycle(it)),
          h('td', { style: td }, h('strong', { style: { color: palette.accentText } }, `${fmtNum(it.exec_weight_pct, 2)}%`), Math.abs((it.target_weight_pct || 0) - (it.exec_weight_pct || 0)) > 1e-4 ? h('div', { style: { fontSize: 10, color: palette.faint } }, `理论 ${fmtNum(it.target_weight_pct, 2)}%`) : null),
          h('td', { style: Object.assign({}, td, { color: actionColor(it.rebalance_action), fontWeight: /需调仓|换月/.test(it.rebalance_action || '') ? 750 : 550 }) }, it.rebalance_action || '—', it.rebalance_action === '缓冲带免动' ? h('div', { style: { fontSize: 10, color: palette.warn } }, `真实漂移 ${fmtNum(Math.abs((it.target_weight_pct || 0) - (it.exec_weight_pct || 0)), 2)}pp`) : null),
          h('td', { style: td }, `${fmtNum(it.carry_ema20_pct, 2)}% ${it.carry_seasonal_excluded ? '· 季节性禁入' : ''}`, h('div', { style: { fontSize: 10, color: palette.faint } }, `${it.carry_near || '—'} / ${it.carry_far || '—'}`)),
          h('td', { style: td }, `${it.contract || '—'} · ${fmtNum(it.raw_close, 2)} (${fmtPct(it.ret1_pct)})`),
          h('td', { style: td }, `${fmtNum(it.price_pct, 1)}% / ${fmtNum(it.vol20_pct, 1)}%`),
          h('td', { style: Object.assign({}, td, { color: palette.muted }) }, `${it.wsr && it.wsr.delta ? `仓单${it.wsr.delta > 0 ? '+' : ''}${it.wsr.delta}` : '仓单 —'}${it.roll_alert ? ` · ${it.roll_alert}` : ''}`),
          h('td', { style: td }, h('button', { type: 'button', onClick: () => onAgent('futures-signal', { codes: it.code, mode: 'hybrid', write_state: 'snapshot', profile: data.profile || 'core2_rp', top_n: topN }), style: { padding: '3px 7px', borderRadius: 6, border: `1px solid ${palette.border}`, background: palette.panelAlt, color: palette.text, fontSize: 10, cursor: 'pointer' } }, '基本面')),
        ))))))
    )
  }

  function LedgerView({ data, palette, busy, dryRun, onRefresh, onReplay, onAction, onClear, onAgent }) {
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
    const reviewHoldings = (items, scopeLabel) => {
      const codes = items.map((item) => item.code).filter(Boolean)
      if (!codes.length) return
      const modeText = dryRun
        ? '当前为 Dry-Run：仅输出每只持仓的重估报告与结论，严禁修改或回写 output/portfolio/holdings.yaml，不调用 manage_holdings.py set/mark。'
        : 'Dry-Run 已关闭：完成逐只重估后，允许调用 python scripts/manage_holdings.py set <code> 更新现价/结论/投资类型等，并用 mark <code> 回写本轮复核周期；严禁手改 YAML。'
      const instruction = [
        `请复核 portfolio-tracker 的${scopeLabel}：${codes.join('、')}。`,
        '所需 scripts/manage_holdings.py、scripts/portfolio-tracker/SKILL.md、scripts/fetch_quotes.py、scripts/fetch_forecast.py 与 stock-valuation 方法论文档已由面板预置到当前工作区 scripts/。',
        '先读取 output/portfolio/holdings.yaml 与持仓周期状态，结合行情快照、机构一致预期和估值方法逐只判断现价 vs 估值价格、投资/投机类型与 DUE 复核；给出条件化结论与关键证据。',
        modeText,
      ].join('\n')
      onAgent('portfolio-tracker', {}, { instruction, skill: { id: 'portfolio-tracker', label: 'portfolio-tracker 持仓复核', params: {} } })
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
        h('thead', null, h('tr', null, ['复核状态', '代码', '名称', '类型', 'cadence', 'last_update', '估值方式', '估值价格', '最新价/来源', '数量', '建仓价', '市值', '浮盈', '现价偏离估值', '结论/纪律提醒', 'Agent'].map((x) => h('th', { key: x, style: th }, x)))),
        h('tbody', null, (((data || {}).holdings || {}).items || []).map((hitem) => h('tr', { key: hitem.code },
          h('td', { style: Object.assign({}, td, { color: hitem.due ? palette.warn : palette.ok, fontWeight: 700 }) }, hitem.status), h('td', { style: td }, hitem.code), h('td', { style: td }, hitem.name), h('td', { style: td }, hitem.investment_type || '—'), h('td', { style: td }, hitem.cadence), h('td', { style: td }, hitem.last_update || '—'), h('td', { style: td }, hitem.valuation_method || '—'), h('td', { style: td }, String(hitem.valuation_price ?? '—')), h('td', { style: td }, `${fmtNum(hitem.market_price, 3)} / ${hitem.price_source || '—'}`),
          h('td', { style: td }, fmtNum(hitem.quantity, 2)), h('td', { style: td }, fmtNum(hitem.cost_price, 3)), h('td', { style: td }, fmtNum(hitem.market_value, 2)), h('td', { style: td }, fmtNum(hitem.unrealized_pnl, 2)), h('td', { style: Object.assign({}, td, { color: hitem.valuation_gap_pct > 0 ? palette.warn : palette.muted }) }, hitem.valuation_gap_pct == null ? '—' : fmtPct(hitem.valuation_gap_pct)),
          h('td', { style: Object.assign({}, td, { color: hitem.discipline_warning ? palette.warn : palette.muted }) }, hitem.discipline_warning || hitem.conclusion || '—'),
          h('td', { style: td }, h('button', { type: 'button', onClick: () => reviewHoldings([hitem], '单票重估'), style: Object.assign({}, btn, { padding: '3px 7px', fontSize: 10 }) }, '重估')),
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
    const dueReviewItems = ((((data || {}).holdings || {}).items) || []).filter((item) => item.due === true || item.discipline_warning)
    const holdingsBar = sub === 'holdings' ? h('div', { style: { display: 'flex', alignItems: 'center', gap: 8, padding: '8px 10px', borderRadius: 9, background: palette.panelAlt, border: `1px solid ${palette.borderSoft}` } },
      h('strong', { style: { fontSize: 11, color: palette.muted } }, 'Agent 复核'),
      h('button', { type: 'button', disabled: !dueReviewItems.length, onClick: () => reviewHoldings(dueReviewItems, '到期或触发纪律提醒的持仓'), style: Object.assign({}, btn, { color: palette.accentText, borderColor: palette.accent }) }, `Agent 复核到期持仓 (DUE) · ${dueReviewItems.length} 只`),
      h('span', { style: { fontSize: 10, color: palette.faint } }, dryRun ? 'Dry-Run：只读重估报告，不改写 holdings.yaml' : '允许复核后通过 manage_holdings.py set/mark 回写')) : null
    return h('div', { style: { display: 'grid', gap: 11 } }, cards, subbar,
      holdingsBar,
      ((data || {}).gaps || []).length ? h('div', { style: { padding: '7px 10px', borderRadius: 8, background: palette.warnSoft, color: palette.warn, fontSize: 11 } }, `数据缺口：${((data || {}).gaps || []).join('；')}`) : null,
      body, drawerEl)
  }

  function ResearchHubPanel() {
    const [theme, setTheme] = useState(nowTheme)
    const [tab, setTab] = useState(nowTab)
    const [workspaceRoot, setWorkspaceRoot] = useState(nowWorkspace)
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
    const [momentumSub, setMomentumSub] = useState('confirmed')
    const [workspaces, setWorkspaces] = useState([])
    const [stageBusy, setStageBusy] = useState('')
    const [feedback, setFeedback] = useState('')
    const [dryRun, setDryRun] = useState(nowDry)
    const [agentDrawerOpen, setAgentDrawerOpen] = useState(false)
    const [agentSkillId, setAgentSkillId] = useState('macro-regime')
    const [agentValues, setAgentValues] = useState({})
    const [agentBusy, setAgentBusy] = useState(false)
    const [agentError, setAgentError] = useState('')
    const [planExtraOpen, setPlanExtraOpen] = useState(false)
    const [planFocus, setPlanFocus] = useState('')
    const [planNews, setPlanNews] = useState('')
    const [themeFilter, setThemeFilter] = useState('')
    const autoBound = useRef(false)
    const palette = PALETTES[theme]

    const baselineConfig = useMemo(() => {
      const cfg = state && state.active && state.active.result && state.active.result.config_snapshot
      return cfg ? JSON.parse(JSON.stringify(cfg)) : {}
    }, [state])

    useEffect(() => {
      const boot = async () => {
        let snap = {}
        try { snap = (runtime.workspaces && runtime.workspaces.list && runtime.workspaces.list.getSnapshot()) || {} } catch {}
        const wsItems = Array.isArray(snap.items) ? snap.items : []
        setWorkspaces(wsItems)
        let cfg = {}
        try { cfg = await readConfig() } catch {}
        const norm = (value) => String(value || '').trim().replace(/[\\/]+$/, '')
        const savedWorkspace = nowWorkspace()
        let root = savedWorkspace || cfg.researchHubWorkspace || ''
        const syncBinding = async () => {
          if (!root) return
          try { localStorage.setItem(WORKSPACE_KEY, root) } catch {}
          if (norm(cfg.researchHubWorkspace) !== norm(root)) {
            try { await writeConfig({ researchHubWorkspace: root }) } catch (e) {
              if (console && console.warn) console.warn('[advisor-agent] 同步工作区到后端配置失败，仅保留本地记忆:', e)
            }
          }
        }
        if (root) {
          await syncBinding()
        } else {
          if (wsItems.length > 0) {
            try {
              const probe = await hubRequest('/probe-workspaces', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ paths: wsItems.map((w) => w.path).filter(Boolean) }) })
              const score = (item) => (item.hasResearchHub ? 5 : 0) + (item.hasThemeCatalyst ? 4 : 0) + (item.hasMomentum ? 3 : 0) + (item.hasFutures ? 3 : 0) + (item.hasWatchlist ? 2 : 0) + (item.hasQuotesStore ? 2 : 0) + (item.hasPortfolio ? 2 : 0)
              const best = (probe.items || []).filter((item) => score(item) > 0).sort((a, b) => score(b) - score(a))[0]
              if (best && best.path) root = best.path
            } catch {}
          }
          if (!root) {
            let activeSessionId = ''
            try {
              const sel = runtime.uiWorkspace && runtime.uiWorkspace.selection && runtime.uiWorkspace.selection.getSnapshot()
              activeSessionId = (sel && sel.sessionId) || (runtime.sessions && runtime.sessions.list && runtime.sessions.list.getSnapshot().current) || ''
            } catch {}
            const owner = activeSessionId ? wsItems.find((w) => Array.isArray(w.sessionIds) && w.sessionIds.indexOf(activeSessionId) !== -1) : null
            if (owner && owner.path) root = owner.path
            if (!root && snap.recentWorkspaceId) {
              const recent = wsItems.find((w) => w.workspaceId === snap.recentWorkspaceId)
              if (recent && recent.path) root = recent.path
            }
            if (!root) {
              const first = wsItems.find((w) => typeof w.path === 'string' && w.path.trim())
              if (first) root = first.path
            }
          }
          if (root) await syncBinding()
        }
        if (!root) {
          setWorkspaceRoot('')
          setLoading(false)
          setError('尚未找到可用工作区：请先打开或创建一个工作区，再回到 Research Hub。')
          return
        }
        setWorkspaceRoot(root)
        await loadState('', root, false, dryRun)
      }
      void boot()
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [])

    useEffect(() => {
      const list = runtime.workspaces && runtime.workspaces.list
      if (!list) return undefined
      const syncWorkspaces = () => {
        try {
          const snap = list.getSnapshot ? list.getSnapshot() : {}
          setWorkspaces(Array.isArray(snap.items) ? snap.items : [])
        } catch {}
      }
      syncWorkspaces()
      let unsubscribe = () => {}
      try {
        if (typeof list.subscribe === 'function') unsubscribe = list.subscribe(syncWorkspaces) || unsubscribe
      } catch {}
      return () => { try { unsubscribe() } catch {} }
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
      try { localStorage.setItem(WORKSPACE_KEY, path) } catch {}
      setError('')
      setLoading(true)
      try {
        await writeConfig({ researchHubWorkspace: path })
      } catch (e) {
        if (console && console.warn) console.warn('[advisor-agent] 保存工作区配置失败，继续用本地记忆读取:', e)
      }
      await loadState(selectedDate, path, false, dryRun)
    }

    async function runStage(stage, dateOverride) {
      if (!workspaceRoot) return
      setStageBusy(stage)
      setError('')
      setFeedback('')
      try {
        const date = dateOverride || nowShanghai().date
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

    function defaultAgentValues(skill) {
      const values = {}
      Object.entries((skill && skill.params) || {}).forEach(([key, spec]) => {
        if (spec && spec.default !== undefined) {
          values[key] = spec.default === '__today_cn__' ? new Date().toISOString().slice(0, 10) : spec.default
        }
      })
      if (skill && skill.id === 'workspace-init') values.target = workspaceRoot
      if (skill && skill.id === 'macro-regime') values.write_state = 'snapshot'
      if (skill && skill.id === 'futures-signal') values.write_state = 'snapshot'
      return values
    }

    const generalAgentSkills = GENERAL_AGENT_SKILL_IDS.map((id) => ADVISOR_SKILLS.find((skill) => skill.id === id)).filter(Boolean)

    function openAgentDrawer() {
      const first = generalAgentSkills[0]
      if (!first) return
      setAgentSkillId(first.id)
      setAgentValues(defaultAgentValues(first))
      setAgentError('')
      setAgentDrawerOpen(true)
    }

    function changeAgentSkill(skillId) {
      const skill = generalAgentSkills.find((item) => item.id === skillId)
      setAgentSkillId(skillId)
      setAgentValues(defaultAgentValues(skill))
      setAgentError('')
    }

    async function dispatchAgent(skillId, rawValues, extra) {
      if (!workspaceRoot) { setError('尚未绑定目标工作区，无法投递 Agent 任务。'); return }
      setAgentBusy(true)
      setError('')
      setFeedback('')
      try {
        const skill = (extra && extra.skill) || ADVISOR_SKILLS.find((item) => item.id === skillId)
        if (!skill) throw new Error(`未找到投递技能：${skillId}`)
        const values = Object.assign(defaultAgentValues(skill), rawValues || {})
        if (skill.id === 'workspace-init' && !values.target) values.target = workspaceRoot
        if (dryRun) {
          if (skill.params && skill.params.write_state) values.write_state = 'snapshot'
          if (skill.id === 'momentum-rotation') values.mode = 'snapshot'
        }
        let instruction
        if (extra && extra.instruction) {
          instruction = extra.instruction
        } else {
          const cfg = await readConfig()
          instruction = buildInstruction(skill, values, cfg)
        }
        if (dryRun) {
          instruction = '【当前 Research Hub 处于 Dry-Run 演练模式】本次仅输出研究报告与对话结论，严禁修改或回写任何正式 state.json、watchlist.yaml、pool.yaml、prosperity/state.yaml 或 holdings.yaml\n\n' + instruction
        }
        await submitInstruction(instruction, 'new', skill, values, { workspaceRoot })
        setFeedback(`已向目标工作区新开会话投递「${skill.label || skill.id}」任务。`)
        if (agentDrawerOpen) setAgentDrawerOpen(false)
      } catch (e) {
        const message = e && e.message ? e.message : String(e)
        if (agentDrawerOpen) setAgentError(message)
        else setError(message)
      } finally {
        setAgentBusy(false)
      }
    }

    async function generateTodayPlan() {
      if (!workspaceRoot) return
      setStageBusy('generate')
      setError('')
      setFeedback('')
      try {
        const date = nowShanghai().date
        const planDir = dryRun ? 'output/research-hub/_dryrun/plans' : 'output/research-hub/plans'
        const instruction = [
          `请完成 ${date} 的题材催化 09:00 盘前建池与 Stage 1 冻结，服务于 Research Hub：`,
          `1. 阅读 scripts/theme_catalyst/SKILL.md，以工作区唯一动态题材记忆库 output/theme-catalyst/themes_registry.overlay.json 为活跃真源（不再读取或合并静态种子库）。从 ${date} 前一交易日 15:00 至 ${date} 09:15 的隔夜新闻公告与 08:00–09:00 晨报/早间电报中，筛选当日最强的 1～3 个可核验 S/A 级热点题材（pub_time <= ${date}T09:15:00），不再盘前盲押单一题材。`,
          planFocus.trim() ? `用户关注/排除方向：${planFocus.trim()}` : '',
          planNews.trim() ? `用户提供的快讯/公告原文或链接：\n${planNews.trim()}` : '',
          dryRun ? `2. 当前为 Dry-Run 演练：严禁修改正式 overlay、正式 runs/ 或任何 state.json；但必须完整检索当日最强新热点，直接在隔离计划 ${planDir}/${date}.json 的 theme_meta 中构建 3–8 只可核验核心 A 股的新题材成员池（ts_code/name/tier/board_limit/purity/note/last_verified_at/active=true）。逐只核查 T-1 晚间澄清/风险提示：成员写 risk_flag（clarification_deny / cooling_warning / null），event 写 cooling_notice_count。` : '2. 维护并换血工作区动态题材记忆库：新热点核验 3–8 只核心 A 股（leader_10cm/elastic_20cm/capacity_core）写入；命中已有题材时逐只复核辨识度与相关性，补入新晋前排龙头/20cm先锋，将明显掉队旧成员标为 active:false（note 注明原因与日期）。更新题材 updated_at/summary 与成员 last_verified_at，保留其他无关题材。逐只核查 T-1 晚间澄清/风险提示：明确澄清无业务/无订单写 risk_flag=clarification_deny；刚发风险提示/异动降温写 cooling_warning；event 写 cooling_notice_count，让引擎同步排雷。',
          `3. 写入 ${planDir}/${date}.json：使用多热点数组 themes: [{event, theme_meta}, ...]（1～3 个，每个 3～6 只核心票，总池 6～15 只），同时可保留首题材 event/theme_meta 兼容字段；含 trade_date、macro_sentiment_quantile、config。09:25:02 将逐题材独立判锚并跨题材赛马。`,
          `4. 计划写完后运行：python -m scripts.theme_catalyst.hub_cli stage1 --root . --date ${date}${dryRun ? ` --dryrun --plan ${planDir}/${date}.json` : ''}`,
          '5. 汇报写入/更新的 theme_id、成员数量、pub_time 与 Stage 1 是否成功；证据不足的候选单列未入池原因，不编造。',
        ].filter(Boolean).join('\n')
        await submitInstruction(instruction, 'new', { id: 'theme-catalyst' }, { date }, { workspaceRoot })
        setFeedback('已向绑定工作区新开会话投递「搜热点生成计划」指令。')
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
      const live = now.minutes < 570
      await runStage(live ? 'stage2' : 'stage2_backfill', now.date)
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
      return { profile: fut.profile || 'core2_rp', top_n: fut.top_n || p.top_n || 0, universe: p.universe || 'standard', vol_target: p.vol_target || 0.15, portfolio_vol_target: p.portfolio_vol_target == null ? 0.1 : p.portfolio_vol_target, rebalance_buffer: p.rebalance_buffer == null ? 0.2 : p.rebalance_buffer, seasonal_carry_filter: p.seasonal_carry_filter !== false }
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
        if (data && data.tab === 'momentum') {
          const track = data.track || (data.result && data.result.track) || 'stock'
          setMomentumSub(track === 'etf' ? 'etf' : 'stock')
        }
      } catch (e) {
        setSandboxError(e && e.message ? e.message : String(e))
      } finally {
        setSandboxBusy(false)
      }
    }

    const active = state && state.active
    const baselineResult = active && active.result
    const shownResult = sandboxApplied && sandboxApplied.tab === 'theme' && sandboxApplied.result ? sandboxApplied.result : baselineResult
    const themeSummaries = shownResult
      ? (shownResult.theme_summaries && shownResult.theme_summaries.length
        ? shownResult.theme_summaries
        : [{
            theme_id: 'main', theme_name: shownResult.theme_name || '题材催化',
            catalyst_level: shownResult.catalyst_level || '', summary: '',
            action: shownResult.action, reason: shownResult.reason || '',
            anchor_confirmed: Boolean((shownResult.anchors || []).length),
            anchors: shownResult.anchors || [], pool_size: (shownResult.diagnostic_summary || {}).pool_size || 0,
            pick_count: (shownResult.picks || []).length,
          }])
      : []
    const rowThemeId = (row) => row.theme_id || (themeSummaries[0] && themeSummaries[0].theme_id) || 'main'
    const selectedThemeSummary = themeFilter ? themeSummaries.find((s) => s.theme_id === themeFilter) : null
    const viewResult = shownResult && selectedThemeSummary
      ? Object.assign({}, shownResult, {
          action: selectedThemeSummary.action, reason: selectedThemeSummary.reason,
          theme_name: selectedThemeSummary.theme_name, catalyst_level: selectedThemeSummary.catalyst_level,
          anchors: (shownResult.anchors || []).filter((row) => rowThemeId(row) === themeFilter),
          picks: (shownResult.picks || []).filter((row) => rowThemeId(row) === themeFilter),
          candidate_diagnostics: (shownResult.candidate_diagnostics || []).filter((row) => rowThemeId(row) === themeFilter),
        })
      : shownResult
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
    const momentumBaseline = (state && state.momentum) || {}
    let momentumData = momentumBaseline
    if (sandboxApplied && sandboxApplied.tab === 'momentum' && sandboxApplied.result) {
      const track = sandboxApplied.track || sandboxApplied.result.track || 'stock'
      const merged = Object.assign({}, momentumBaseline)
      if (track === 'etf') merged.etf_rotation = sandboxApplied.result
      else merged.stock_momentum = sandboxApplied.result
      merged.status = 'ok'
      merged.source_mode = 'sandbox'
      momentumData = merged
    }
    const futuresData = sandboxApplied && sandboxApplied.tab === 'futures' ? sandboxApplied.result : (state && state.futures)
    const selectedAgentSkill = generalAgentSkills.find((skill) => skill.id === agentSkillId) || generalAgentSkills[0]
    const strategySandboxFields = tab === 'futures'
      ? [
          { key: 'profile', label: '仓位引擎档位', type: 'select', options: ['core2_rp', 'core2_eq', 'core3', 'full'].map((v) => ({ value: v, label: v })) },
          { key: 'top_n', label: '精选品种数 Top-N', type: 'select', options: [
            { value: 0, label: '0 = 全池(38)' }, { value: 6, label: '6 = Top-6 极简' },
            { value: 8, label: '8 = Top-8 甜点' }, { value: 10, label: '10 = Top-10 均衡' },
            { value: 12, label: '12 = Top-12 低回撤' },
          ] },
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
    const autoDispatch = (state && state.scheduled_session) || {}
    const autoSessionLabel = autoDispatch.stage1_session_id
      ? `已关联 ${autoDispatch.stage1_session_id}${autoDispatch.stage2_claim_at ? ' · 09:25 已回推' : ''}`
      : (state && state.scheduled_pending ? `待认领 ${state.scheduled_pending.stage || ''}` : '当日尚未关联')
    const themeToolbar = h('div', { 'data-testid': 'research-hub-theme-toolbar', style: { display: 'flex', flexDirection: 'column', gap: 7, padding: '7px 9px', marginBottom: 10, borderRadius: 9, background: palette.panel, border: `1px solid ${palette.border}` } },
      h('div', { style: { display: 'flex', alignItems: 'center', gap: 7, overflowX: 'auto', whiteSpace: 'nowrap' } },
        h('span', { style: { fontSize: 11, color: palette.muted } }, '交易日'),
        h('select', {
          'aria-label': '回放交易日', value: selectedDate || '', disabled: loading || !(state && state.available_dates && state.available_dates.length),
          onChange: (e) => { setSelectedDate(e.target.value); void loadState(e.target.value, workspaceRoot, false, dryRun) },
          style: { padding: '6px 8px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text, fontSize: 12, whiteSpace: 'nowrap' },
        }, (() => {
          const dates = (state && state.available_dates) || []
          return (selectedDate && !dates.includes(selectedDate) ? [selectedDate, ...dates] : dates).map((d) => h('option', { key: d, value: d }, d))
        })()),
        h('button', { type: 'button', disabled: stageBusy !== '' || !workspaceRoot, onClick: generateTodayPlan, style: iconButton }, stageBusy === 'generate' ? '投递中…' : '搜热点生成计划'),
        h('button', { type: 'button', onClick: () => setPlanExtraOpen(!planExtraOpen), title: '可选填写关注/排除方向与快讯公告', style: Object.assign({}, iconButton, { padding: '6px 7px' }) }, planExtraOpen ? '收起条件' : '可选条件'),
        h('button', { type: 'button', disabled: stageBusy !== '' || !workspaceRoot, onClick: () => runStage('stage1', nowShanghai().date), 'data-testid': 'research-hub-stage1-button', style: iconButton }, stageBusy === 'stage1' ? '冻结中…' : '重跑 T-1 历史冻结 (Stage 1)'),
        h('button', { type: 'button', disabled: stageBusy !== '' || !workspaceRoot, onClick: stage2Click, 'data-testid': 'research-hub-stage2-button', style: iconButton }, stageBusy === 'stage2' || stageBusy === 'stage2_backfill' ? '抓取中…' : '抓竞价 / 复盘回补 (Stage 2)'),
        h('button', { type: 'button', onClick: handleReplay, disabled: loading || !active || !selectedDate, style: Object.assign({}, iconButton, { opacity: loading || !active ? 0.55 : 1 }) }, loading ? '读取中…' : '载入回放'),
        state && state.builtin_replay ? h(Badge, { tone: 'warn', palette }, '内置回放夹具') : null,
        h('div', { style: { flex: 1 } }),
        h(StageLight, { stageKey: 'stage1', fallbackLabel: '09:00 冻结', stage: stages.stage1, palette }),
        h(StageLight, { stageKey: 'stage2', fallbackLabel: '09:25:02 竞价', stage: stages.stage2, palette }),
        h('button', { type: 'button', onClick: openSandbox, disabled: !state, style: Object.assign({}, iconButton, { color: palette.accentText, borderColor: palette.accent, background: palette.accentSoft, opacity: !state ? 0.5 : 1 }) }, '沙盒调参'),
      ),
      planExtraOpen ? h('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1.4fr', gap: 8 } },
        h('input', { value: planFocus, onChange: (e) => setPlanFocus(e.target.value), placeholder: '关注 / 排除方向（可选），如：只看 AI 安全、不碰消费', style: { padding: '7px 9px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text, fontSize: 12 } }),
        h('textarea', { value: planNews, rows: 2, onChange: (e) => setPlanNews(e.target.value), placeholder: '快讯 / 公告原文或链接（可选）', style: { padding: '7px 9px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text, fontSize: 12, fontFamily: 'inherit', resize: 'vertical' } })) : null,
      h('div', { 'data-testid': 'research-hub-auto-session-status', style: { fontSize: 10, color: palette.faint, whiteSpace: 'nowrap', overflowX: 'auto' } }, `自动早盘会话：09:00 盘前搜热点建池 + 09:25:02 秒抓竞价回推同会话（恒正式模式，不受 Dry-Run 影响） · 当日关联：${autoSessionLabel}`),
    )

    return h('div', { style: rootStyle, 'data-theme': theme, 'data-testid': 'research-hub-window' },
      h('header', { style: { display: 'flex', alignItems: 'center', gap: 10, padding: '10px 14px', background: palette.panel, borderBottom: `1px solid ${palette.border}`, whiteSpace: 'nowrap', flexShrink: 0, overflowX: 'auto' } },
        h('div', { style: { display: 'flex', alignItems: 'center', gap: 9, marginRight: 4 } },
          h('div', { style: { width: 28, height: 28, borderRadius: 8, background: palette.accent, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: 13 } }, 'R'),
          h('div', null, h('div', { style: { fontSize: 15, fontWeight: 760, letterSpacing: '.2px' } }, 'Research Hub'), h('div', { style: { fontSize: 10, color: palette.faint, marginTop: 1 } }, '题材催化 · 双轨动量 · 期货CTA · 实盘账本')),
        ),
        h('select', {
          'aria-label': '目标工作区', value: workspaceRoot,
          onChange: (e) => void switchWorkspace(e.target.value),
          disabled: loading || stageBusy !== '',
          style: { maxWidth: 250, padding: '6px 8px', borderRadius: 7, border: `1px solid ${palette.border}`, background: palette.input, color: palette.text, fontSize: 11, whiteSpace: 'nowrap' },
        }, (() => {
          const norm = (value) => String(value || '').trim().replace(/[\\/]+$/, '')
          const list = workspaces.map((w) => {
            const path = w.path || ''
            const name = w.name || w.title || w.label || w.workspaceName || path.split(/[\\/]/).filter(Boolean).pop() || path
            return { key: w.workspaceId || path, path, name }
          })
          if (workspaceRoot && !list.some((item) => norm(item.path) === norm(workspaceRoot))) {
            list.unshift({ key: workspaceRoot, path: workspaceRoot, name: '当前绑定' })
          }
          return list.length
            ? list.map((item) => h('option', { key: item.key, value: item.path }, `${item.name} · ${item.path}`))
            : h('option', { value: workspaceRoot }, workspaceRoot || '未绑定工作区')
        })()),
        h('button', { type: 'button', onClick: toggleDryRun, 'data-testid': 'research-hub-dryrun-toggle', title: 'Dry-Run 演练模式：所有手动写入走隔离目录', style: Object.assign({}, iconButton, dryRun ? { background: palette.warnSoft, borderColor: palette.warn, color: palette.warn } : {}) }, dryRun ? 'Dry-Run：开' : 'Dry-Run：关'),
        h('button', { type: 'button', onClick: openAgentDrawer, 'data-testid': 'research-hub-general-agent-button', style: iconButton }, '宏观与通用投研'),
        h('div', { style: { flex: 1 } }),
        h('span', { style: { fontSize: 10, color: palette.faint, whiteSpace: 'nowrap' } }, `调度时区 ${scheduler.timezone || 'Asia/Shanghai'}`),
        h('button', { type: 'button', onClick: () => setTheme(theme === 'dark' ? 'light' : 'dark'), 'aria-label': '切换亮暗主题', style: iconButton }, theme === 'dark' ? '亮色' : '暗色'),
      ),
      dryRun ? h('div', { 'data-testid': 'research-hub-dryrun-banner', style: { padding: '7px 14px', background: palette.warnSoft, borderBottom: `1px solid ${palette.warn}66`, color: palette.warn, fontSize: 12, fontWeight: 700, whiteSpace: 'nowrap', overflowX: 'auto', flexShrink: 0 } }, '演练模式：不改动任何正式基线、老仓 state.json、行情缓存与正式账本') : null,
      h('nav', { style: { display: 'flex', alignItems: 'center', gap: 2, padding: '0 14px', background: palette.panel, borderBottom: `1px solid ${palette.border}`, flexShrink: 0 } },
        tabs.map((item) => h('button', { key: item.id, type: 'button', onClick: () => setTab(item.id), style: tabStyle(item.id) }, item.label)),
        h('div', { style: { flex: 1 } }),
      ),
      h('div', { style: { flex: 1, minHeight: 0, overflowY: 'auto', padding: '12px 14px 18px' } },
        tab === 'theme' ? themeToolbar : null,
        error ? h('div', { role: 'alert', style: { marginBottom: 10, padding: '9px 11px', border: `1px solid ${palette.danger}55`, background: palette.dangerSoft, color: palette.danger, borderRadius: 8, fontSize: 12 } }, error) : null,
        feedback ? h('div', { role: 'status', style: { marginBottom: 10, padding: '8px 11px', borderRadius: 8, background: palette.okSoft, color: palette.ok, fontSize: 12 } }, feedback) : null,
        tab === 'momentum' ? h(MomentumView, {
          data: momentumData, palette, sub: momentumSub, setSub: setMomentumSub,
          busy: busyAction === 'momentum', dryRun, onReplay: viewReplay, onSandbox: openSandbox,
          sandboxActive: Boolean(sandboxApplied && sandboxApplied.tab === 'momentum'), onExitSandbox: () => setSandboxApplied(null), onAgent: dispatchAgent,
          onRefresh: (fetchRemote) => runRefresh('momentum', fetchRemote),
        }) : tab === 'futures' ? h(FuturesView, {
          data: futuresData, palette, busy: busyAction === 'futures', dryRun, onAgent: dispatchAgent, onReplay: viewReplay, onSandbox: openSandbox,
          onRefresh: (fetchRemote) => runRefresh('futures', fetchRemote),
        }) : tab === 'ledger' ? h(LedgerView, {
          data: state && state.ledger, palette, busy: busyAction === 'ledger', dryRun, onReplay: viewReplay,
          onRefresh: () => runRefresh('ledger', false), onAction: ledgerAction, onClear: clearDryRunLedger, onAgent: dispatchAgent,
        }) : !active && !loading ? (
          h('div', { style: { maxWidth: 620, margin: '28px auto', padding: '20px 22px', background: palette.panel, border: `1px solid ${palette.border}`, borderRadius: 12 } },
            h('h3', { style: { margin: '0 0 8px', fontSize: 16 } }, '还没有可用回放'),
            h('p', { style: { margin: 0, color: palette.muted, fontSize: 12, lineHeight: 1.7 } }, '宿主会在交易日 09:00:00 自动发起盘前建池会话并冻结、09:25:02 秒抓竞价后回推同会话；也可在此载入已固化的 2026-12-21 真实截面。'),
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
          h(ThemeRaceOverview, { summaries: themeSummaries, selected: themeFilter, onSelect: setThemeFilter, palette }),
          stageSummary(scheduler, active, palette),
          h(ResultCards, { result: viewResult, palette }),
          h(DiagnosticsTable, { result: viewResult, palette }),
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
      h(GeneralAgentDrawer, {
        open: agentDrawerOpen, palette, skills: generalAgentSkills, skill: selectedAgentSkill, values: agentValues,
        onSkill: changeAgentSkill, onChange: (key, value) => setAgentValues((prev) => Object.assign({}, prev, { [key]: value })),
        onSubmit: () => dispatchAgent(selectedAgentSkill.id, agentValues), onClose: () => setAgentDrawerOpen(false),
        busy: agentBusy, error: agentError, dryRun,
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
