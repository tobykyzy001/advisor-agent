window.__ModuleLoader__.load({ id: 'advisor-agent', factory: (require) => {
  const module = { exports: {} }
  const exports = module.exports
  const React = require('react')
  const { useEffect, useMemo, useRef, useState } = React

  const CONFIG_ENDPOINT = '/plugins/advisor-agent/config'
  // 预置端点：面板投递指令前，把技能所需脚本/文档直接写进目标工作区 scripts/。
  // 桌面原生外壳下会话 shell 不认识 dsh-app:// 协议、又被宿主门禁拦在 HTTP 之外，
  // 「让 agent 自己下载」恒不可达；预置走渲染器内 fetch（与 /config 同通道），恒可达。
  const PROVISION_ENDPOINT = '/plugins/advisor-agent/provision'
  const SCHEDULED_SESSION_ENDPOINT = '/plugins/advisor-agent/research-hub/scheduled-session'
  const NAMESPACE = 'advisor-agent'

  // ─────────────────────────────────────────────────────────────────────────────
  // 投研技能注册表（单一数据源）。
  //
  // 注意：/plugins/<id>/ 只服务 client.js 这一个 bundle（DSH client-modules 的
  // serveBundle 只认 /client.js 与 /client.js.map），插件包内其它静态文件不会
  // 被静态伺服。因此技能注册表必须内联在本文件，不能走运行时 fetch。
  //
  // 每新增技能，只需往下面数组加一条对象（id/label/description/params），
  // 渲染、校验、指令拼装全部由通用逻辑驱动，无需改任何其它代码。
  // 参数字段：type∈{string|number|select|textarea}, label, required, placeholder, hint, default, options
  // ─────────────────────────────────────────────────────────────────────────────
  const ADVISOR_SKILLS = [
    {
      id: 'stock-valuation',
      label: '个股估值',
      description: '对一只 A股/港股 做估值判断：贵不贵 / 值多少钱 / 目标价 / 何时重估',
      params: {
        symbol: {
          type: 'string',
          label: '股票名或代码',
          required: true,
          placeholder: '如 贵州茅台 / 600519 / 00700',
          hint: '支持股票名称（如 贵州茅台、宁德时代）或代码（A股 6 位、港股 5 位）',
        },
        market: {
          type: 'select',
          label: '市场',
          required: false,
          default: 'A',
          options: [
            { value: 'A', label: 'A股' },
            { value: 'HK', label: '港股' },
          ],
        },
      },
    },
    {
      id: 'report-reading',
      label: '研报阅读',
      description: '读一份卖方研报：抽出主张 → 批判性核查（有证据才证伪）→ 采信账本 → 前瞻PE/PEG/合理价与安全边际',
      params: {
        entry: {
          type: 'string',
          label: '研报入口（文件路径或链接）',
          required: true,
          placeholder: '如 output/research/report.md 或 https://…/rpt.html',
          hint: '本地 .txt/.md/.html 文件路径，或 http(s) 链接；PDF 请先转成文本再喂进来（脚本不解析 PDF，会如实报缺口）。'
            + '入口只有这一个参数：脚本自己抽正文与关键字段，抽不到的会列成缺口，再由会话读正文补齐后重跑',
        },
      },
    },
    {
      id: 'feishen-trading-logic',
      label: '飞神交易逻辑',
      description: '按「市场环境→板块阶段→个股角色→量价触发→周期/成本」给出条件动作、失效条件与观察边界',
      params: {
        question: {
          type: 'string',
          label: '问题/任务',
          required: true,
          placeholder: '如：结合当前市场按飞神逻辑整理观察池；或我比较萝卜、裤裤、哈韩',
          hint: '一句话写清想判断什么；支持飞神别名（如萝卜/裤裤/哈韩/汉子），技能会先解析',
        },
        mode: {
          type: 'select',
          label: '分析模式',
          required: false,
          default: 'auto',
          options: [
            { value: 'auto', label: '自动判断' },
            { value: 'pool', label: '候选池 / 观察池' },
            { value: 'compare', label: '对比（多只/多方向）' },
            { value: 'stock', label: '单股分析' },
            { value: 'portfolio', label: '持仓 / 成本处理' },
            { value: 'review', label: '交易复盘' },
          ],
        },
        symbols: {
          type: 'string',
          label: '标的（可选）',
          required: false,
          placeholder: '如 600519, 罗博特科, 光库科技',
          hint: '逗号或中文顿号分隔；1–3 只会走个股层级，缺少实时证据时不硬编结论',
        },
        theme: {
          type: 'string',
          label: '板块 / 题材（可选）',
          required: false,
          placeholder: '如 人形机器人 / AI 算力 / 证券',
          hint: '候选池和板块阶段判断时使用',
        },
        horizon: {
          type: 'select',
          label: '交易周期',
          required: false,
          default: 'auto',
          options: [
            { value: 'auto', label: '自动判断' },
            { value: 'short', label: '短线' },
            { value: 'swing', label: '波段' },
            { value: 'medium', label: '中期趋势' },
            { value: 'long', label: '长期跟踪' },
          ],
        },
        position_context: {
          type: 'string',
          label: '持仓/成本说明（可选）',
          required: false,
          placeholder: '如：成本 12.5，现有 30%，想判断持有/做T/减仓',
          hint: '只填会实质影响动作的信息；不填则保持观察态',
        },
      },
    },
    {
      id: 'copy-trade',
      label: '抄作业分析',
      description: '抓取群作业链接，还原大佬持仓/换仓路线，轻量回测，「值不值得抄」',
      params: {
        url: {
          type: 'string',
          label: '作业链接',
          required: true,
          placeholder: '如 http://121.41.9.82:4380/dingall?a=…',
          hint: '钉钉/QQ群里「群主贴持仓/买卖信号」的消息流链接（dingall 等）；留空可用本地 HTML 文件',
        },
        html: {
          type: 'string',
          label: '本地 HTML 路径（可选）',
          required: false,
          placeholder: '如 output/copy-trade/local_raw.html',
          hint: '不填则用上面的链接抓取；填了则以本地文件为准（离线分析）',
        },
      },
    },
    {
      id: 'workspace-init',
      label: '初始化工作区',
      description: '在指定目录一键生成三大技能（抄作业 / 个股分析 / W底搜索）的运行目录骨架与清单模板',
      params: {
        target: {
          type: 'string',
          label: '目标目录（绝对路径）',
          required: true,
          placeholder: '如 D:/my-advisor',
          hint: '在此目录生成 output/（作业回测·持仓·观察仓·W底报告）与 knowledge/（个股知识库）骨架；已存在的文件不会被覆盖',
        },
      },
    },
    {
      id: 'w-bottom-screener',
      label: '观察仓 W底筛选',
      description: '筛观察仓里近5日形成 W底（双底）+ 放量确认的标的，出命中清单与形态细节',
      params: {
        lookback: {
          type: 'string',
          label: '回看交易日数（可选）',
          required: false,
          placeholder: '默认 30',
          hint: '在近 N 个交易日内识别双底；留空用默认 30',
        },
        trough_tol: {
          type: 'string',
          label: '双底偏差阈值（可选）',
          required: false,
          placeholder: '默认 3%（填 0.03）',
          hint: '左右两底低点偏差上限（|B1-A|/A）；留空用默认 3%',
        },
      },
    },
    {
      id: 'momentum-rotation',
      label: '中期动量排名（周频）',
      description: '周频策略（建议每周五 14:45–14:50 调仓一次，与聚宽回测一致）：对观察仓做硬清洗（剔北交所/ST/停牌/次新<365日/20日均成交额<3000万）→ mom20/mom120 双榜排名 + buffer24 粘性 → 16 只等权并叠加 21 日 25% 波动率目标缩放（≈70/30总仓18%）',
      params: {
        mode: {
          type: 'select',
          label: '执行模式',
          required: false,
          default: 'rebalance',
          options: [
            { value: 'rebalance', label: '正式调仓（周五用）· 回写 state.json 老仓' },
            { value: 'snapshot', label: '仅看快照（周中用）· 传 --dry-run 不改老仓' },
          ],
          hint: '本策略为周频调仓；工作日随手看排名请选「仅看快照」，避免高频换手误洗老仓',
        },
        max_positions: {
          type: 'string',
          label: '最大持仓数（可选）',
          required: false,
          placeholder: '默认 16',
          hint: '组合最多等权持有几只；留空用默认 16（快8+慢8）',
        },
        top_n: {
          type: 'string',
          label: '排名展示靠前名次（可选）',
          required: false,
          placeholder: '默认 24',
          hint: 'buffer24 缓冲名次；留空用默认 24',
        },
        vol_target: {
          type: 'select',
          label: '21日波动率目标（纯股25%≈总仓18%）',
          required: false,
          default: 'on',
          options: [
            { value: 'on', label: '开（默认）· 对齐聚宽 v2.11/v2.15 连续降波刹车' },
            { value: 'off', label: '关 · 股票腿始终满敞口 100%' },
          ],
          hint: '按股票腿近 21 日实现年化波动率缩放敞口 min(100%, 25%/σ)，约等价 70/30 哑铃总组合 18%：平稳牛市基本满打，暴跌高波期自动减仓',
        },
        market_guard: {
          type: 'select',
          label: '大盘状态关（可选）',
          required: false,
          default: 'off',
          options: [
            { value: 'off', label: '关（默认）· 下行也照常选股' },
            { value: 'on', label: '开 · 大盘下行冻结新增' },
          ],
          hint: '聚宽 v2.15 消融实测该关期望值≈0、方向微弱为负，故默认关闭；大盘状态仍照常计算并展示在报告里供人工判断',
        },
      },
    },
    {
      id: 'etf-rotation',
      label: 'ETF动量轮动',
      description: '两段式：先按景气跟踪状态从 ETF 目录映射构建当期池（常驻层+在跟板块映射），再对当期池算 24 日加权回归斜率×R² 动量排名，出前 K 等权目标组合（默认 K=4，缓冲 1.5K）+ 空槽切货币ETF',
      params: {
        action: {
          type: 'select',
          label: '操作',
          required: true,
          default: 'run',
          options: [
            { value: 'run', label: 'run · 对当期 ETF 池跑轮动排名出持仓' },
            { value: 'pool-build', label: 'pool-build · 按景气研究重建当期 ETF 池' },
          ],
          hint: '平时用 run；池成分一般按季度/景气变化用 pool-build 重建（先刷库不存在的槽位会自动补）',
        },
        k: {
          type: 'string',
          label: '持仓数 K（可选）',
          required: false,
          placeholder: '默认 4',
          hint: '等权持有合格榜前 K 名（老仓缓冲 ceil(1.5K)）；低波端点 10；留空用默认 4',
        },
      },
    },
    {
      id: 'futures-signal',
      label: '商品期货多空信号',
      description: '混合型投研工具：默认 standard 38 品种（覆盖新能源/航运/铂钯/生猪等七大板块），支持 60 根短史新品优雅降级；三周期展示与仓位引擎解耦，默认 core2_rp + 20% 换手缓冲带，并支持四档品种池与重点品种产业基本面复核',
      params: {
        mode: {
          type: 'select',
          label: '研究模式',
          required: false,
          default: 'hybrid',
          options: [
            { value: 'hybrid', label: '混合投研（推荐）· 量化三周期全景表 + 重点/指定品种基本面复核' },
            { value: 'quant', label: '纯量化信号 · 仅跑脚本出近/中/远期多空表与波动率仓位' },
          ],
          hint: '混合模式会在脚本产出客观三周期共振表后，对重点共振或指定品种联网核查产能/成本/库存/基差并补全证伪条件',
        },
        universe: {
          type: 'select',
          label: '品种池档位',
          required: false,
          default: 'standard',
          options: [
            { value: 'standard', label: '扩展主力池（默认·38品种）· 含新能源/航运/铂钯/烧碱/生猪/沪锡' },
            { value: 'core20', label: '经典回测池（20品种）· 2010–2026 长周期基准' },
            { value: 'emerging', label: '新兴品种专扫（16品种）· 新能源/航运/新贵金属/新兴化工/生猪' },
            { value: 'all_active', label: '全市场活跃池（59品种）· 全覆盖研究扫描' },
          ],
          hint: '留空“指定品种”时按此档位运行；填写指定品种则覆盖品种池；新品满 60 根自动短史降级，不足 60 根披露后跳过',
        },
        profile: {
          type: 'select',
          label: '仓位权重档位',
          required: false,
          default: 'core2_rp',
          options: [
            { value: 'core2_rp', label: '两腿等风险（默认）· KAMA35%+Carry65%（夏普1.37 / OOS 1.26 / 17/17正年）' },
            { value: 'core2_eq', label: '两腿资金等权 · KAMA50%+Carry50%（夏普1.32 / OOS 1.19 / Calmar 0.99）' },
            { value: 'core3', label: '精简三腿 · KAMA+Goulding+Carry 等权（夏普1.18 / 17/17正年）' },
            { value: 'full', label: '四维三周期全景 · Donch15+KAMA20+Gould20+Carry25+Baltas20（夏普1.11）' },
          ],
          hint: '无论选哪一档，近/中/远三个周期的方向与共振分桶都会完整展示；此开关仅决定综合分与目标仓位权重',
        },
        write_state: {
          type: 'select',
          label: '状态更新',
          required: false,
          default: 'snapshot',
          options: [
            { value: 'snapshot', label: '只读快照（--dry-run，不覆盖 state.json）' },
            { value: 'update', label: '正式更新（回写 state.json 跟踪变动与缓冲带）' },
          ],
          hint: '推荐日频观察（配合 20% 缓冲带免去频繁小调）或每周五正式更新一次；平时随手查看选只读快照',
        },
        rebalance_buffer: {
          type: 'string',
          label: '换手缓冲带（可选）',
          required: false,
          placeholder: '默认 0.20（变动 <20% 免动；填 0 关闭）',
          hint: 'Carver 降换手缓冲：同向且未换月、目标仓位变动小于阈值时保持原仓不动（实证换手降 25%–30%）',
        },
        portfolio_vol_target: {
          type: 'string',
          label: '组合目标波动率（可选）',
          required: false,
          placeholder: '默认 0.10（组合10%年化波动二次缩放；填 0 关闭）',
          hint: '按前收盘可见的 60 日未缩放基础组合轨迹计算二次乘数（上限 4x）并与 Carver 缓冲带同步缩放；显式 --codes 且有效品种少于 5 个、未填写本项时自动关闭，防止少量品种过度放大',
        },
        seasonal_carry_filter: {
          type: 'select',
          label: '季节性 Carry 过滤',
          required: false,
          default: 'on',
          options: [
            { value: 'on', label: '开（默认）· LH/C/JD/AP/PK/A/RM 禁用 Carry 入仓，仅按趋势定仓' },
            { value: 'off', label: '关 · 所有有效 Carry 均参与入仓（恢复旧行为）' },
          ],
          hint: '仅剔除生鲜/跨作农副品种的仓位与中期合成 Carry 权重；原始 Carry、EMA20 与近远月配对仍在明细中完整展示',
        },
        codes: {
          type: 'string',
          label: '指定品种（可选）',
          required: false,
          placeholder: '留空按品种池档位运行；或填 LC,SI,PS,AO,EC,SH,PT,PD,LH,SN',
          hint: '逗号分隔，支持新兴品种简写或完整代码；留空使用上方品种池（默认38），填写则覆盖品种池',
        },
        review_top: {
          type: 'string',
          label: '混合复核品种数（可选）',
          required: false,
          placeholder: '默认 2（仅混合模式且未指定品种时生效）',
          hint: '在混合模式下，自动挑选综合分最强的三期共振多/空品种前 N 个做产业基本面复核',
        },
        vol_target: {
          type: 'string',
          label: '单品种目标波动率（可选）',
          required: false,
          placeholder: '默认 0.15（15% 年化）',
          hint: '按 20 日实现波动率缩放单品种名义权重；留空用回测默认 0.15',
        },
      },
    },
    {
      id: 'macro-regime',
      label: '宏观风格与攻防档位',
      description: '评估全球风险与流动性、国内流动性与信用、A股估值与 ERP、跨资产风险偏好，输出四维透明打分与进攻/均衡/防御三档哑铃配比建议',
      params: {
        mode: {
          type: 'select',
          label: '研究模式',
          required: false,
          default: 'hybrid',
          options: [
            { value: 'hybrid', label: '混合诊断（推荐）· 量化四维打分 + 联网复核关税/央行/地缘/国内会议外生事件' },
            { value: 'quant', label: '纯量化仪表盘 · 仅跑脚本出四维得分与哑铃档位' },
          ],
          hint: '混合诊断会在客观量化结果上复核四项外生宏观事件，判断是否需要在定量档位基础上手动下调一档',
        },
        write_state: {
          type: 'select',
          label: '状态更新',
          required: false,
          default: 'snapshot',
          options: [
            { value: 'snapshot', label: '只读快照（--dry-run，不覆盖 state.json）' },
            { value: 'update', label: '正式更新（落盘报告并回写 output/macro-regime/state.json）' },
          ],
          hint: '建议周频或双周频收盘后运行；日常查看选只读快照，确认完成本轮低频复盘后再正式更新',
        },
        as_of_date: {
          type: 'string',
          label: '基准日期（可选）',
          required: false,
          placeholder: 'YYYY-MM-DD（留空默认今日）',
          hint: '按指定日期评估宏观风格与攻防档位；留空使用今日',
        },
      },
    },
    {
      id: 'theme-catalyst',
      label: '题材催化 · 竞价联动',
      description: '自动搜集热点与催化、匹配题材记忆图谱，再做当日 9:25 集合竞价路由：涨停锚点只作共识信号，可交易标的按记忆分与量价打分；防穿越、冷却和数据缺口由引擎如实拦截',
      params: {
        date: {
          type: 'string',
          label: '交易日（默认今天）',
          required: true,
          default: '__today_cn__',
          placeholder: 'YYYY-MM-DD',
          hint: '默认今天（北京时间）；决策截面为该日 09:25，事件发布截止线为当日 09:15。改日期即可做历史回测',
        },
        focus: {
          type: 'string',
          label: '关注方向 / 排除方向（可选）',
          required: false,
          placeholder: '如：只看 AI 算力、机器人；不碰消费',
          hint: '只作为筛选条件或线索，题材与催化等级仍由助手检索公开热点、核对注册表后确认；留空=全市场热点扫描',
        },
        news: {
          type: 'textarea',
          label: '新闻 / 公告 / 研报原文或链接（可选）',
          required: false,
          default: '',
          rows: 4,
          placeholder: '可粘贴公告原文、快讯、研报链接；留空由助手主动检索最新热点与催化',
          hint: '助手会核对精确到分钟的发布时间、来源与题材归属；晚于截止线的信息不会进入当日竞价',
        },
        data_file: {
          type: 'string',
          label: '高级：已有完整竞价快照 JSON（可选）',
          required: false,
          placeholder: '如 output/theme-catalyst/2026-12-21_payload.json',
          hint: '仅当已准备好完整 CLI payload（event / histories / auctions）时填写，面板会直接运行该文件并忽略上方日期与检索；普通使用留空',
        },
      },
    },
    {
      id: 'prosperity-picking',
      label: '景气板块选股',
      description: '维护景气板块跟踪（无则初始化、有则复核景气点/风险点并剔除/新增），再从每个在跟板块按相关性选池：清点板块相关标的（上限 100）→ 用可核验证据做相关性裁决（业务占比/产品客户订单；弱相关、蹭概念不入池）→ 相关性达标的全量写入观察仓；不做估值（不含 PEG、合理价中值，估值交给规模/形态/个股估值工具）；范围可收窄为仅扫当前新热点或仅指定板块，不必每次全量重跑',
      params: {
        action: {
          type: 'select',
          label: '操作',
          required: true,
          default: 'screen',
          options: [
            { value: 'screen', label: 'screen · 筛选/复核景气板块' },
            { value: 'pick', label: 'pick · 选出景气标的' },
          ],
        },
        scope: {
          type: 'select',
          label: '范围',
          required: false,
          default: 'all',
          options: [
            { value: 'all', label: 'all · 全部在跟板块（全量复核+扫新增 / 全量选股）' },
            { value: 'new', label: 'new · 仅扫描当前新热点板块（screen 用，不动现有板块，最快）' },
            { value: 'only', label: 'only · 仅指定板块（重筛/新增指定板块，或只为指定板块选股）' },
          ],
          hint: '默认 all 全量：screen 复核每个在跟板块+扫新热点、pick 重选每个在跟板块，板块多了会慢；日常跟踪建议 new / only，定期再跑 all',
        },
        sectors: {
          type: 'string',
          label: '指定板块（范围=only 时必填）',
          required: false,
          placeholder: '如 ai-compute,robotics；新增可写中文名（如 固态电池）',
          hint: '多个用逗号分隔；pick 只支持已在跟的板块 id，screen 还可写想研究纳入的中文板块名',
        },
        exclude_star: {
          type: 'select',
          label: '剔除科创板 688/689',
          required: false,
          default: 'on',
          options: [
            { value: 'on', label: 'on · 剔除（默认）' },
            { value: 'off', label: 'off · 保留科创板' },
          ],
          hint: '默认剔除 688 系列（科创板，含 689 CDR）标的——清点阶段直接排除，不进候选池、不写观察仓；需要覆盖科创板时切到 off',
        },
        focus: {
          type: 'string',
          label: '关注点/补充要求（可选）',
          required: false,
          placeholder: '如 侧重AI板块 / 排除港股 / 重点核查某风险',
          hint: '写给本轮分析的要求；与流程硬约束冲突时以硬约束为准',
        },
      },
    },
    {
      id: 'watchlist-manager',
      label: '观察仓管理',
      description: '维护观察仓标的池（W底筛选与动量轮动共用）：加入/移出/列出/查改观察标的',
      params: {
        action: {
          type: 'select',
          label: '操作',
          required: true,
          default: 'add',
          options: [
            { value: 'add', label: 'add · 加入观察仓' },
            { value: 'list', label: 'list · 列出观察仓' },
            { value: 'set', label: 'set · 写参数（如 BS/MR）' },
            { value: 'rm', label: 'rm · 移出观察仓' },
            { value: 'check', label: 'check · 查询是否在仓' },
          ],
        },
        code: {
          type: 'string',
          label: '股票代码',
          required: false,
          placeholder: '如 600519 / 600519.SH / 00700',
          hint: 'add/set/rm/check 必填，list 不用填；自动规范化（600519→600519.SH、700→00700.HK）',
        },
        name: {
          type: 'string',
          label: '名称（可选，add 用）',
          required: false,
          placeholder: '如 贵州茅台',
          hint: '便于报告展示',
        },
        note: {
          type: 'string',
          label: '跟踪理由/备注（可选，add 用）',
          required: false,
          placeholder: '如 等回调到 1500',
          hint: '纯展示，如「等什么买点/目标价」',
        },
        set_params: {
          type: 'string',
          label: 'param 透传（可选，set 用）',
          required: false,
          placeholder: '如 --BS B --BS_DATE 2025-06-03 或 --MR 3',
          hint: '成对 --key value；只写命中的键，不动其他字段；键只能英文/数字/下划线',
        },
        search: {
          type: 'string',
          label: '搜索/筛选（可选，list 用）',
          required: false,
          placeholder: '如 茅台 / 600519，或 --where PS=ai-compute',
          hint: 'list 的搜索条件：关键字（不区分大小写，包含匹配 代码/名称/备注/来源/param 值，含空格需加引号）或 --where KEY=VALUE 按 param 精确筛选（单写 KEY 表示键存在，可多对）；两者可组合',
        },
      },
    },
    {
      id: 'bili-video-summary',
      label: 'B站视频总结',
      description: '下载 B站视频音频 → 离线 whisper 转录成文字稿 → 还原听错 → 摘要/论点链/论据核查/立场提示',
      params: {
        video: {
          type: 'string',
          label: '视频链接或 BV 号',
          required: true,
          placeholder: '如 https://www.bilibili.com/video/BV1xx… 或 BV1xx…',
          hint: '支持完整链接、b23.tv 短链、或直接 BV 号；转录产物写到工作区 output/videos/<BV号>/（已有文字稿会跳过转录、直接分析）',
        },
        model: {
          type: 'select',
          label: '识别模型（速度/精度权衡）',
          required: false,
          default: 'small',
          options: [
            { value: 'tiny', label: 'tiny · 最快（约 0.5~1 倍音频时长）' },
            { value: 'base', label: 'base · 较快（约 0.6~1.2 倍）' },
            { value: 'small', label: 'small · 默认（更准，约 0.4~0.8 倍）' },
          ],
          hint: '长视频或想快出结果选 base/tiny；首次运行需下载对应模型（tiny≈75MB / base≈145MB / small≈460MB），之后复用缓存不再下载',
        },
      },
    },
  ]

  // ── 主题样式（对齐 DSH CSS 变量，缺失时用中性回退色） ────────────────────────
  const cssVars = {
    card: '1px solid var(--dsw-alias-border-l1, #d8d8d8)',
    surface: 'var(--dsw-alias-bg-base, transparent)',
    inputBg: 'var(--dsw-alias-input-bg, #fff)',
    inputFg: 'var(--dsw-alias-label-primary, #111)',
    accent: 'var(--dsw-alias-accent, #3b82f6)',
    err: 'var(--dsw-alias-state-error-primary, #d33)',
    ok: 'var(--dsw-alias-state-success-primary, #187)',
  }

  const overlayStyle = {
    position: 'fixed', inset: 0, zIndex: 1000, display: 'flex',
    alignItems: 'center', justifyContent: 'center',
    background: 'rgba(0,0,0,0.35)', padding: 16,
  }
  const dialogStyle = {
    background: cssVars.surface, border: cssVars.card, borderRadius: 12,
    padding: 20, width: 'min(440px, 92vw)', maxHeight: '86vh',
    overflow: 'auto', display: 'grid', gap: 14,
    boxShadow: '0 12px 40px rgba(0,0,0,0.25)',
  }
  const fieldStyle = { display: 'grid', gap: 6 }
  const labelStyle = { display: 'block', fontWeight: 600, fontSize: 13 }
  const hintStyle = { display: 'block', opacity: 0.6, fontSize: 12, marginTop: 2 }
  const inputStyle = {
    padding: '8px 10px', borderRadius: 8, fontSize: 13, minWidth: 0,
    border: '1px solid var(--dsw-alias-border-l2, #ccc)',
    background: cssVars.inputBg, color: cssVars.inputFg,
  }
  const buttonStyle = {
    padding: '9px 14px', borderRadius: 8, border: 'none', fontSize: 13, fontWeight: 600,
    background: cssVars.accent, color: '#fff', cursor: 'pointer', justifySelf: 'start',
  }

  // ── 运行时把 ctx 服务存到闭包（apply 注入，面板消费） ─────────────────────────
  const runtime = {
    sessions: null, // ctx.get('sessions')
    workspaces: null, // ctx.get('workspaces')
    uiWorkspace: null, // ctx.get('uiWorkspace')：官方「新开会话」组合服务（含 startSession/connectWorkspace）
    layout: null, // ctx.get('layout')：主面板切换（selectPanel）
  }

  // ── 配置读写（/config 端点，宿主侧提供） ─────────────────────────────────────
  const DEFAULT_CONFIG = { enabled: true, enabledSkills: ['stock-valuation', 'copy-trade', 'workspace-init', 'w-bottom-screener', 'bili-video-summary', 'feishen-trading-logic', 'prosperity-picking', 'theme-catalyst'], defaultTarget: 'new', tushareToken: '', wechatNotifyEnabled: true, wechatTarget: '文件传输助手' }

  // 微信推送默认接收对象；配置为空时回退到「文件传输助手」。
  const WECHAT_DEFAULT_TARGET = '文件传输助手'

  // 生成「通过 Computer Use 用微信把结论发给手机」的指令步骤。
  // 仅在 wechatNotifyEnabled 为 true 时返回内容；否则返回空字符串。
  // summaryHints：本次结论精简摘要需要覆盖的要点（按阶段区分）。
  function buildWechatNotifyStep(wechatOptions, summaryHints) {
    const opts = wechatOptions || {}
    if (opts.enabled === false) return ''
    const target = String(opts.target || WECHAT_DEFAULT_TARGET).trim() || WECHAT_DEFAULT_TARGET
    const hints = String(summaryHints || '').trim()
      || '日期、胜出题材、锚点确认情况、可买 picks 或空仓/观察结论、核心风险提示'
    return [
      '【微信推送（Computer Use）】完成上述分析与结论输出后，使用 Computer Use 工具切换到 macOS 桌面微信（WeChat），按 Command+F 搜索并打开聊天对象「' + target + '」，把本次结论的精简摘要输入并发送给手机。',
      `- 精简摘要要点：${hints}。`,
      '- 发送内容只放精简摘要，不要粘贴整段 JSON 或长报告。',
      '- 若微信未登录、搜索不到该联系人或桌面操作受阻，必须如实汇报失败原因，禁止虚报发送成功。',
    ].join('\n')
  }

  // fallback：读取失败时的兜底配置——默认 DEFAULT_CONFIG；提交时传已加载的快照，
  // 避免瞬时失败把已读到的 token 冲掉退回默认值。
  async function readConfig(fallback) {
    const base = fallback !== undefined ? fallback : Object.assign({}, DEFAULT_CONFIG)
    try {
      const res = await fetch(CONFIG_ENDPOINT, { cache: 'no-store' })
      if (!res.ok) throw new Error(`config read failed: ${res.status}`)
      const cfg = Object.assign({}, DEFAULT_CONFIG, await res.json())
      // 升级兼容：把默认启用的技能并入已保存列表，避免旧配置让新技能入口消失。
      const set = new Set(Array.isArray(cfg.enabledSkills) ? cfg.enabledSkills : [])
      for (const id of DEFAULT_CONFIG.enabledSkills) set.add(id)
      cfg.enabledSkills = [...set]
      return cfg
    } catch (e) {
      console.error('[advisor-agent] readConfig failed, using fallback:', e)
      return base
    }
  }

  async function writeConfig(patch) {
    try {
      const res = await fetch(CONFIG_ENDPOINT, {
        method: 'PATCH',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(patch),
      })
      if (!res.ok) throw new Error(`config write failed: ${res.status}`)
      return Object.assign({}, DEFAULT_CONFIG, await res.json())
    } catch (e) {
      console.error('[advisor-agent] writeConfig failed:', e)
      throw e
    }
  }

  // ── 解析目标工作区（当前会话所属 → recent → 第一个），返回 workspace view ──
  function resolveTargetWorkspace() {
    const ws = runtime.workspaces
    if (!ws || !ws.list) return undefined
    const snap = (ws.list && ws.list.getSnapshot) ? ws.list.getSnapshot() : {}
    const items = Array.isArray(snap.items) ? snap.items : []
    if (items.length === 0) return undefined
    // 1) 当前会话所属的工作区（反查 sessionIds）
    const sessions = runtime.sessions
    const curId = sessions && sessions.list && sessions.list.getSnapshot
      ? sessions.list.getSnapshot().current
      : undefined
    if (curId) {
      const owner = items.find((w) => Array.isArray(w.sessionIds) && w.sessionIds.indexOf(curId) !== -1)
      if (owner) return owner
    }
    // 2) 最近活动工作区
    if (snap.recentWorkspaceId) {
      const recent = items.find((w) => w.workspaceId === snap.recentWorkspaceId)
      if (recent) return recent
    }
    // 3) 第一个工作区
    return items[0]
  }

  // 当前工作区的磁盘路径（供 workspace-init 做默认目标目录）
  function resolveCurrentWorkspacePath() {
    const view = resolveTargetWorkspace()
    return view && typeof view.path === 'string' ? view.path : ''
  }

  // ── 资产预置（投递前由面板完成，指令里不再出现任何下载 URL） ────────────────
  // 返回该技能本次运行所需的预置资产键列表（与宿主侧 /provision 白名单键一致）。
  // 键为空数组的技能（走 skill 方法论的 copy-trade / portfolio-tracker 等）不预置。
  function provisionAssetsFor(skill, values) {
    switch (skill.id) {
      case 'stock-valuation':
        return [
          'scripts/stock-valuation/SKILL.md',
          'scripts/stock-valuation/data-source.md',
          'scripts/fetch_quotes.py',
          'scripts/fetch_forecast.py',
          'scripts/fetch_snapshot.py',
        ]
      case 'report-reading':
        return ['scripts/report_reader.py', 'scripts/fetch_quotes.py', 'scripts/fetch_forecast.py']
      case 'workspace-init':
        return ['scripts/init_workspace.py', 'scripts/setup_runtime.py']
      case 'w-bottom-screener':
        return ['scripts/fetch_quotes.py', 'scripts/w_bottom_screen.py']
      case 'momentum-rotation':
        return ['scripts/fetch_quotes.py', 'scripts/momentum_strategy.py']
      case 'etf-rotation':
        return [
          'scripts/fetch_quotes.py',
          'scripts/etf_rotation_strategy.py',
          'output/etf-rotation/etf-map.yaml',
        ]
      case 'futures-signal':
        return ['scripts/futures_signal.py']
      case 'macro-regime':
        return ['scripts/macro_regime.py']
      case 'theme-catalyst':
        return [
          'scripts/theme_catalyst/__init__.py',
          'scripts/theme_catalyst/engine.py',
          'scripts/theme_catalyst/cli.py',
          'scripts/theme_catalyst/hub_cli.py',
          'scripts/theme_catalyst/hub_runtime.py',
          'scripts/theme_catalyst/data_sources.py',
          'scripts/research_hub/__init__.py',
          'scripts/research_hub/common.py',
          'scripts/research_hub/momentum_adapter.py',
          'scripts/research_hub/futures_adapter.py',
          'scripts/research_hub/ledger_store.py',
          'scripts/research_hub/state.py',
          'scripts/theme_catalyst/themes_registry.json',
          'scripts/theme_catalyst/SKILL.md',
          'scripts/fetch_quotes.py',
          'scripts/momentum_strategy.py',
          'scripts/etf_rotation_strategy.py',
          'scripts/futures_signal.py',
        ]
      case 'prosperity-picking': {
        // screen 只需状态与观察仓脚本；pick 追加行情取数（只用于 ST/流动性核验，不做估值）。
        const base = ['scripts/prosperity_state.py', 'scripts/manage_watchlist.py']
        if (String(values.action || 'screen').trim() === 'pick') {
          return base.concat(['scripts/fetch_quotes.py'])
        }
        return base
      }
      case 'watchlist-manager':
        return ['scripts/manage_watchlist.py']
      case 'portfolio-tracker':
        return [
          'scripts/manage_holdings.py',
          'scripts/portfolio-tracker/SKILL.md',
          'scripts/fetch_quotes.py',
          'scripts/fetch_forecast.py',
          'scripts/stock-valuation/SKILL.md',
          'scripts/stock-valuation/data-source.md',
        ]
      case 'feishen-trading-logic':
        return [
          'scripts/feishen-trading-logic/SKILL.md',
          'scripts/feishen-trading-logic/feishen-rulebook.md',
          'scripts/feishen-trading-logic/feishen-aliases.md',
          'scripts/fetch_quotes.py',
        ]
      case 'bili-video-summary':
        return ['scripts/transcribe_video.py', 'scripts/setup_runtime.py', 'scripts/fetch_quotes.py']
      default:
        return []
    }
  }

  // 调用宿主 /provision 端点把资产写进目标工作区；失败抛错（由调用方阻止投递）。
  async function provisionAssets(workspaceRoot, assets) {
    let res
    try {
      res = await fetch(PROVISION_ENDPOINT, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ workspaceRoot, assets }),
      })
    } catch (e) {
      throw new Error(`脚本预置请求失败（${e && e.message ? e.message : e}），指令未投递`)
    }
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const body = await res.json()
        if (body && body.error) detail = body.error
      } catch (e) {}
      throw new Error(`脚本预置失败（${detail}），指令未投递`)
    }
    return res.json()
  }

  // 反查某个会话所属工作区的磁盘路径（预置目标）。查不到返回空串，由调用方兜底。
  function workspacePathForSession(sessionId) {
    const ws = runtime.workspaces
    if (!ws || !ws.list || !ws.list.getSnapshot || !sessionId) return ''
    const items = Array.isArray(ws.list.getSnapshot().items) ? ws.list.getSnapshot().items : []
    const owner = items.find((w) => Array.isArray(w.sessionIds) && w.sessionIds.indexOf(sessionId) !== -1)
    return owner && typeof owner.path === 'string' ? owner.path : ''
  }

  // 等待会话注册到其所属工作区：workspaces.list 的 sessionIds 可能稍晚于 selection
  // 更新（新开会话场景存在传播时差），短轮询兜住；超时返回空串由调用方报错。
  async function waitWorkspacePathForSession(sessionId, timeoutMs = 3000) {
    const deadline = Date.now() + timeoutMs
    for (;;) {
      const path = workspacePathForSession(sessionId)
      if (path) return path
      if (Date.now() >= deadline) return ''
      await new Promise((resolve) => setTimeout(resolve, 100))
    }
  }

  // 「新开会话」的目标工作区 id：当前会话所属 → 最近活动 → 第一个。
  // 与官方 startSession 的解析顺序一致，只是这里要拿 workspaceId 自己 create 会话。
  function normalizeWorkspacePath(value) {
    return typeof value === 'string' ? value.trim().replace(/[\\/]+$/, '') : ''
  }

  function resolveNewSessionWorkspaceId(preferredWorkspaceRoot) {
    const ws = runtime.workspaces
    if (!ws || !ws.list || typeof ws.list.getSnapshot !== 'function') return ''
    const snap = ws.list.getSnapshot() || {}
    const items = Array.isArray(snap.items) ? snap.items : []
    if (items.length === 0) return ''
    const preferred = normalizeWorkspacePath(preferredWorkspaceRoot)
    if (preferred) {
      const matched = items.find((w) => normalizeWorkspacePath(w.path) === preferred)
      if (matched && typeof matched.workspaceId === 'string') return matched.workspaceId
    }
    const curId = readCurrentSessionId()
    if (curId) {
      const owner = items.find((w) => Array.isArray(w.sessionIds) && w.sessionIds.indexOf(curId) !== -1)
      if (owner && typeof owner.workspaceId === 'string') return owner.workspaceId
    }
    if (snap.recentWorkspaceId) {
      const recent = items.find((w) => w.workspaceId === snap.recentWorkspaceId)
      if (recent) return recent.workspaceId
    }
    return typeof items[0].workspaceId === 'string' ? items[0].workspaceId : ''
  }

  // 等待新会话可投递：binding 需要宿主先 retain 该会话（openSession 内部完成），
  // 且 open() 是异步的，短轮询兜住极短时差；超时返回 undefined 交给调用方报错。
  async function waitSessionBinding(sessionId, timeoutMs = 3000) {
    const deadline = Date.now() + timeoutMs
    for (;;) {
      const binding = runtime.sessions && typeof runtime.sessions.binding === 'function'
        ? runtime.sessions.binding(sessionId)
        : undefined
      if (binding && binding.session) return binding
      if (Date.now() >= deadline) return undefined
      await new Promise((resolve) => setTimeout(resolve, 100))
    }
  }

  // ── 题材催化面板：日期默认北京时间今天，普通模式只收集研究线索 ───────────────
  function chinaTodayString() {
    const now = new Date()
    try {
      const parts = new Intl.DateTimeFormat('en-US', {
        timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
      }).formatToParts(now)
      const values = {}
      for (const part of parts) values[part.type] = part.value
      if (values.year && values.month && values.day) return `${values.year}-${values.month}-${values.day}`
    } catch (e) {}
    const pad = (n) => String(n).padStart(2, '0')
    return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
  }

  function resolveFieldDefault(spec) {
    if (spec && spec.default === '__today_cn__') return chinaTodayString()
    return spec && spec.default !== undefined ? spec.default : ''
  }

  function parseThemeCatalystDate(raw) {
    const text = String(raw === undefined || raw === null ? '' : raw).trim()
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text)
    if (!match) return ''
    const year = Number(match[1])
    const month = Number(match[2])
    const day = Number(match[3])
    const dt = new Date(Date.UTC(year, month - 1, day))
    if (dt.getUTCFullYear() !== year || dt.getUTCMonth() !== month - 1 || dt.getUTCDate() !== day) return ''
    return text
  }

  function normalizeThemeCatalystDate(raw) {
    const text = String(raw === undefined || raw === null ? '' : raw).trim()
    if (!text) return chinaTodayString()
    return parseThemeCatalystDate(text) || ''
  }

  function validateThemeCatalystValues(values) {
    const dataFile = String((values && values.data_file) || '').trim()
    if (dataFile) return ''
    if (!normalizeThemeCatalystDate(values && values.date)) {
      return '「交易日」请使用 YYYY-MM-DD 格式的有效日期（默认今天）'
    }
    return ''
  }

  function buildThemeCatalystRequest(values) {
    const dataFile = String((values && values.data_file) || '').trim()
    if (dataFile) return { mode: 'file', dataFile }
    return {
      mode: 'research',
      date: normalizeThemeCatalystDate(values && values.date) || chinaTodayString(),
      focus: String((values && values.focus) || '').trim(),
      news: String((values && values.news) || '').trim(),
    }
  }

  // ── 指令拼装：把表单值转成一条投递给 agent 的指令 ───────────────────────────
  function buildInstruction(skill, values, config) {
    // 面板配置的 tushare token：随指令以 --token 参数传给 fetch_quotes.py（脚本侧最高优先级）。
    const token = config && typeof config.tushareToken === 'string' ? config.tushareToken.trim() : ''
    const tokenArg = token ? ` --token ${token}` : ''
    const tokenSourceText = token
      ? 'token 已随命令以 --token 参数带上（来自投研面板配置）'
      : 'token 用 --token 参数 / 环境变量 TUSHARE_TOKEN / 工作区 .env'
    const parts = []
    for (const [k, spec] of Object.entries(skill.params)) {
      let v = values[k]
      // workspace-init 的目标目录：表单未填时，用「当前工作区的磁盘路径」预填，
      // 让生成目录跟随用户正在查看的工作区（而非 agent 仓库根目录）。
      if (skill.id === 'workspace-init' && k === 'target' && (!v || String(v).trim() === '')) {
        const p = resolveCurrentWorkspacePath()
        if (p) v = p
      }
      if (v !== undefined && v !== null && String(v).trim() !== '') {
        parts.push(`${spec.label || k}: ${v}`)
      }
    }
    const paramsText = parts.length > 0 ? `（${parts.join('；')}）` : ''
    // report-reading：读研报工具（面板只给一个入口参数，同时支持本地文件与 http(s) 链接）。
    // 脚本 report_reader.py 自包含纯标准库、随插件分发，由面板在投递前预置到工作区 scripts/；
    // 核心原则写死在指令里：批判性核查只找证据——有证据证伪才替换/作废，
    // 拿不出证据一律默认采信研报估算；行情与一致预期证据经文件喂给脚本，不手工转抄数字。
    if (skill.id === 'report-reading') {
      const entry = String(values.entry || '').trim()
      const dir = 'output/research'
      return [
        `执行「研报阅读」流程：把这份研报读成可核查的主张，做一轮只找证据的批判性核查，再按采信结果给估值判断。`,
        `研报入口：${entry}`,
        `第一步：所需三个脚本（report_reader.py、fetch_quotes.py、fetch_forecast.py）已由投研工具面板预置到当前工作区 scripts/ 目录（与插件同版本，每次投递自动覆盖更新）；无需下载、无需自行获取、无需检查文件是否存在，直接从第二步开始执行。若 scripts/ 下缺失对应脚本，直接如实报告「面板脚本预置异常」，不要跳过、不要去找别的本地路径碰运气。`,
        `三个脚本均为纯标准库自包含脚本，无需安装任何依赖；用法已在后续命令中完整给出，无需阅读或分析脚本源码，直接执行即可。`,
        `第二步（抽正文与主张）：python scripts/report_reader.py --input "${entry}" --text-out ${dir}/body.txt --no-report`,
        `脚本自动抽取标的/机构/日期/评级/目标价/自述估值锚（如「给予 2027 年 25 倍 PE」）与分年度预测表（区分 A 列实际值、E 列预测）；抽不到的字段会列成「数据缺口」。若退出码 2（入口不可用：文件不存在、链接抓取失败、PDF 未转文本），如实转告用户并请其提供文本或可访问链接，不要编造研报内容。`,
        `第三步（有缺口才做）：用 read 工具读 ${dir}/body.txt 正文，按脚本头部 CLAIMS_SCHEMA_DOC 的格式把缺口字段补成 ${dir}/claims.json（单位：净利/营收百万元、EPS 与价格元、总市值亿元）。正文里确实没有的字段宁可留空、保持缺口，**不要猜数**。`,
        `第四步（取证据，务必重定向到文件，数字不要经过会话转抄）：`,
        `  python scripts/fetch_quotes.py --snapshot <标的代码>${tokenArg} > ${dir}/snapshot.txt`,
        `  python scripts/fetch_forecast.py <标的代码> --mcap <总市值亿元> > ${dir}/consensus.txt`,
        `  总市值亿元 = 快照输出里的「总市值（万元）÷ 1e4」。第二个命令仅 A 股可用（港股无同花顺 F10 盈利预测页）：跳过时在汇报里说明「缺一致预期」，不要编造一致预期数据。`,
        `第五步（终跑）：python scripts/report_reader.py --input "${entry}" --snapshot-file ${dir}/snapshot.txt --consensus-file ${dir}/consensus.txt`,
        `  若第三步生成了 claims.json，就在命令里追加 --claims ${dir}/claims.json；若用户在会话里明确给了估值倍数口径（如「按 25 倍 PE 看」），追加 --pe-band <低>,<高> 并说明。`,
        `  脚本产出完整报告 ${dir}/report_<标的>_<时间戳>.md 与同名 .json，标准输出给摘要（研报要素 / 有证据证伪与存疑条目 / 采信账本 / 估值桥 / 缺口）。`,
        `第六步（汇报）：按报告结构原样转达——研报要素 → 批判性核查发现（把「有证据证伪」与「存疑但没证伪」分开列）→ 采信账本（哪些数字采信了、依据是什么、有没有被证据替换或作废）→ 估值桥（前瞻PE/PEG/逐年PE/目标价空间/合理价区间/相对保守价的溢折价/现价隐含要求）→ 方向结论 → 与机构一致预期的差异 → 缺口与风险 → 关键节点（等财报验证/等销售月报/等价格库存拐点）。同时告知报告文件位置。`,
        `硬约束：`,
        `1. 采信原则（本工具的灵魂）：核查只找证据。只有拿到证据（报告内部算术矛盾、行文增速与表格绝对值打架、EPS 与净利/股本矛盾、与已披露实际值冲突、评级与目标价方向矛盾）才允许替换或作废主张；**拿不出证据的一律默认采信研报估算**。存疑项绝不能说成「研报错了/不可信」，「证伪」与「存疑」的措辞必须分清。`,
        `2. 不得自行给研报数字打折（砍增速、乘系数、凭感觉下调）；没有证据的「我觉得偏高」不是信息。`,
        `3. 行情与一致预期数字一律经文件传给脚本（--snapshot-file / --consensus-file），不要在会话里手算 PE/PEG 或转抄数字。`,
        `4. 缺口如实报告：PDF 未转文本、链接不可用、无机构覆盖、取数失败都直接说明，不编造研报内容或预测。`,
        `5. 估值方向结论必须建立在「采信后的预测」之上，并写明所用的合理PE 假设（默认 8–25 倍只是通用观察区间，未做质量溢价/行业β 校准）与前瞻年（跟随研报自述锚年）。`,
        `6. 用户若要持续跟踪该标的，委托 watchlist-manager 写入观察仓（python scripts/manage_watchlist.py add <代码> --note "<等什么/目标价>" --source report-reading），不要直接改清单文件。`,
        `7. 输出仅供研究参考，不构成投资建议。`,
      ].join('\n')
    }
    // workspace-init：产出确定性的执行指令。
    // 脚本随插件分发（src/workspace-init/，files 清单内），由面板预置到目标工作区
    // scripts/ 后执行——这是唯一可靠来源：目标工作区 cwd 下不存在仓库本地的
    // .agents/skills 路径，不能拿它当回退。
    if (skill.id === 'workspace-init') {
      const target = (values.target && String(values.target).trim()) || resolveCurrentWorkspacePath() || '.'
      return [
        `在目录 ${target} 初始化投资顾问工作区。`,
        `第一步：所需两个脚本（init_workspace.py、setup_runtime.py）已由投研工具面板预置到当前工作区 scripts/ 目录（与插件同版本，每次投递自动覆盖更新）；无需下载、无需自行获取，直接从第二步开始执行。若 scripts/ 下缺失对应脚本，直接如实报告「面板脚本预置异常」，不要跳过、不要去找别的本地路径碰运气。`,
        `第二步：python scripts/init_workspace.py --target ${target}`,
        `两个脚本自身均为纯标准库（setup_runtime.py 负责装第三方依赖，它自己不需要依赖）；用法已在后续命令中完整给出，无需阅读或分析脚本源码。`,
        `该脚本会创建：output/copy-trade/（抄作业 copy-trade 回测产物）、output/reports/（个股分析 stock-valuation 研报）、output/w-bottom/ 与 output/watchlist/（W底搜索 w-bottom-screener 报告与观察仓标的池）、output/quotes-store/（共享本地行情库，fetch_quotes.py 刷库写回）、output/momentum/（动量轮动报告与持仓状态）、output/prosperity/（景气板块选股：景气跟踪状态与筛选/选股报告）、output/portfolio/（持仓清单）、output/sectors/（景气快照）、output/skill-state/（知识更新状态）、output/videos/（B站视频转录）、knowledge/（个股知识库，含 stocks/ 清单索引与模板）。`,
        `并写入 README.md、.gitignore、holdings.yaml、watchlist.yaml、update-manifest.yaml、alias-map.override.yaml、knowledge/index.md、knowledge/stocks/_template.md 等模板文件（仅当文件不存在时）。`,
        `第三步（可选，供后续 B站视频总结工具直接复用）：若用户要用 B站视频总结，运行 \`python scripts/setup_runtime.py --target ${target}\` 建工作区持久 .venv 并装 yt-dlp、faster-whisper（可选 --with-opencc）。此步幂等、首次较慢，非必须时不主动跑；B站工具跑时会按需自行调用。若该脚本报 python_missing（退出码 2，系统无可用 Python）或安装失败（退出码 1），这是「非插件问题」：如实把原因转告用户、请用户确认后处理，不要自动安装 Python、不要换路径兜底。若报退出码 3（需提权：安装撞权限拒绝 Errno 13 / WinError 5），唯一动作是用会话提权机制重跑同一条命令、交用户审批，不换路径。`,
        `执行完成后，用一句话汇报生成了哪些目录与模板文件、哪些已存在被跳过。`,
      ].join('\n')
    }
    // w-bottom-screener：两步确定性执行（fetch_quotes.py 刷库 → w_bottom_screen.py 读库判定）。
    // 两个脚本均自包含（纯标准库）随插件分发，由面板预置到工作区 scripts/；无仓库 .agents/skills 也能跑。
    // 行情由脚本直连 tushare REST API 拉取并写本地 CSV 行情库，全程不经过任何 LLM 上下文。
    if (skill.id === 'w-bottom-screener') {
      const watchlist = 'output/watchlist/watchlist.yaml'
      const extras = []
      if (values.lookback && String(values.lookback).trim() !== '') extras.push(`--lookback ${values.lookback}`)
      if (values.trough_tol && String(values.trough_tol).trim() !== '') extras.push(`--trough-tol ${values.trough_tol}`)
      const extraText = extras.length > 0 ? ` ${extras.join(' ')}` : ''
      return [
        `执行「观察仓 W底放量筛选」流程。`,
        `第一步：所需两个脚本（fetch_quotes.py、w_bottom_screen.py）已由投研工具面板预置到当前工作区 scripts/ 目录（与插件同版本，每次投递自动覆盖更新）；无需下载、无需自行获取，直接从第二步开始执行。若 scripts/ 下缺失对应脚本，直接如实报告「面板脚本预置异常」，不要跳过、不要去找别的本地路径碰运气。`,
        `两个脚本均为纯标准库自包含脚本，无需安装任何依赖；用法已在后续命令中完整给出，无需阅读或分析脚本源码。`,
        `命令与参数均已完整给出，按步骤顺序直接执行即可：无需预读 watchlist、无需预检环境或校验脚本文件内容。`,
        `第二步（刷库）：python scripts/fetch_quotes.py --watchlist ${watchlist} --min-bars 30 --full-days 90${tokenArg}`,
        `脚本直连 tushare REST API，对照本地行情库 output/quotes-store/ 把每只增量补到最新交易日（新票或库内不足 30 根的自动全量取近 90 自然日），幂等合并写回；输出为汇总式（成功/失败、有新数据的只数与根数、异常标的逐只列出），K 线与逐票明细不会出现；用一两句话转达刷库结果即可，不要逐只复述。`,
        `第二步失败分流（退出码见脚本输出）：退出码 2（缺 token）→ 如实转告用户按提示配置 TUSHARE_TOKEN（--token 参数 / 环境变量 / 工作区 .env 写 TUSHARE_TOKEN=…）后重跑第二步；退出码 1 或 3（网络/接口失败、部分标的失败）→ 原样转告失败清单与原因，不要编造行情、不要跳过刷库直接判定。`,
        `第三步（判定）：python scripts/w_bottom_screen.py --watchlist ${watchlist}${extraText}`,
        `脚本直接读行情库判定 W底+放量形态（库内数据缺失或过期超过 10 自然日会 fail-closed 并提示先刷库），输出命中报告 output/w-bottom/screen_*.md；把报告内容与命中清单原样汇报给用户。`,
      ].join('\n')
    }
    // momentum-rotation：对观察仓所有标的做「中期动量排名 → 目标组合」。
    // 取数与计算分离：fetch_quotes.py 直连 tushare 刷库（行情不经过任何 LLM 上下文），
    // momentum_strategy.py 直接读本地行情库计算，两步出结果。
    if (skill.id === 'momentum-rotation') {
      const watchlist = 'output/watchlist/watchlist.yaml'
      const stateFile = 'output/momentum/state.json'
      const extras = []
      const snapshotOnly = String(values.mode || 'rebalance') === 'snapshot'
      if (snapshotOnly) extras.push('--dry-run')
      if (values.max_positions && String(values.max_positions).trim() !== '') extras.push(`--max-positions ${String(values.max_positions).trim()}`)
      if (values.top_n && String(values.top_n).trim() !== '') extras.push(`--buffer-rank ${String(values.top_n).trim()}`)
      const volTargetOff = String(values.vol_target || 'on') === 'off'
      if (volTargetOff) extras.push('--use-vol-target false')
      // 大盘状态关：表单选「关」（默认）时显式透传 --market-guard false，
      // 下行也照常选股出组合（脚本同名参数默认亦为 false，此处透传为显式双保险）
      const marketGuardOff = String(values.market_guard || 'off') === 'off'
      if (marketGuardOff) extras.push('--market-guard false')
      const extraText = extras.length > 0 ? ` ${extras.join(' ')}` : ''
      return [
        `用「中期动量排名（周频）」工具，对观察仓（${watchlist}）所有标的做一遍中期动量排名并给出等权目标组合。`,
        `严格按以下步骤执行，不要跳步：`,
        `第一步：所需两个脚本（fetch_quotes.py、momentum_strategy.py）已由投研工具面板预置到当前工作区 scripts/ 目录（与插件同版本，每次投递自动覆盖更新）；无需下载、无需自行获取，直接从第二步开始执行。若 scripts/ 下缺失对应脚本，直接如实报告「面板脚本预置异常」，不要跳过、不要去找别的本地路径碰运气。`,
        `两个脚本均为纯标准库自包含脚本，无需安装任何依赖；用法已在后续命令中完整给出，无需阅读或分析脚本源码，直接执行即可。`,
        `命令与参数均已完整给出，按步骤顺序直接执行即可：无需预读 watchlist、无需预检环境或校验脚本文件内容。`,
        `第二步（刷库）：python scripts/fetch_quotes.py --watchlist ${watchlist} --min-bars 121 --full-days 420${tokenArg}`,
        `脚本直连 tushare REST API，对照本地行情库 output/quotes-store/ 把每只增量补到最新交易日（新票或库内不足 121 根的自动全量取近 420 自然日），幂等合并写回；输出为汇总式（成功/失败、有新数据的只数与根数、异常标的逐只列出），K 线与逐票明细不会出现；用一两句话转达刷库结果即可，不要逐只复述。`,
        `第二步失败分流（退出码见脚本输出）：退出码 2（缺 token）→ 如实转告用户按提示配置 TUSHARE_TOKEN（--token 参数 / 环境变量 / 工作区 .env 写 TUSHARE_TOKEN=…）后重跑第二步；退出码 1 或 3（网络/接口失败、部分标的失败）→ 原样转告失败清单与原因，不要编造行情、不要跳过刷库直接计算。`,
        `第三步（计算）：python scripts/momentum_strategy.py --watchlist ${watchlist} --state ${stateFile}${extraText}`,
        `脚本直接读行情库，先做票池硬清洗（默认剔北交所 .BJ、ST、停牌、次新 <365 日、20 日均成交额 <3000 万），再算 mom20/mom120/mom60 动量 + 趋势/反追高过滤 + 快慢双榜（buffer24 粘性、快8慢8补满 16 仓），并按组合近 21 日实现年化波动率叠加 25% 波动率目标缩放敞口（约等价 70/30 总组合 18%；库内数据缺失或过期超过 10 自然日会 fail-closed 并提示先刷库）。标准输出只打印摘要（周频与老仓状态、票池清洗汇总、波动率目标缩放、大盘状态、目标持仓表、调仓变动）——「逐只动量与过滤」全池明细不打印、只写入完整报告 output/momentum/plan_<时间戳>.md${snapshotOnly ? '；本次为只读快照（--dry-run），不回写持仓状态。' : `，并回写持仓状态 ${stateFile}。`}`,
        `把标准输出中的摘要、波动率目标敞口缩放、目标持仓与调仓变动（被剔除的老仓及原因、新增）原样汇报给用户，不要自行改写或省略数字；「逐只动量与过滤」明细不要读入或整表复述，向用户提示报告 md 文件位置即可（需要逐只明细时让用户直接打开该文件）。`,
        ...(marketGuardOff ? [`注意：大盘状态关为关闭状态（工具默认与表单一致，--market-guard false），即使大盘状态为下行脚本也会照常选股出目标组合；报告中仍照常展示大盘状态（regime），请人工确认大盘风险敞口。`] : []),
      ].join('\n')
    }
    // etf-rotation：两段式——pool-build（按景气状态从 ETF 目录映射构建当期池）/ run（对当期池跑轮动）。
    if (skill.id === 'etf-rotation') {
      const action = String(values.action || 'run').trim()
      const origin = (typeof window !== 'undefined' && window.location && window.location.origin) || 'http://127.0.0.1:3080'
      const stateUrl = `${origin}/plugins/advisor-agent/assets/workspace-init/prosperity_state.py`
      const mapFile = 'output/etf-rotation/etf-map.yaml'
      const pool = 'output/etf-rotation/pool.yaml'
      const stateFile = 'output/etf-rotation/state.json'
      const prosperityFile = 'output/prosperity/state.yaml'
      const kArg = action === 'run' && values.k && String(values.k).trim() !== '' ? ` --k ${String(values.k).trim()}` : ''
      const prep = [
        `第一步：所需两个脚本（fetch_quotes.py、etf_rotation_strategy.py）已由投研工具面板预置到当前工作区 scripts/ 目录（与插件同版本，每次投递自动覆盖更新）；ETF 目录 ${mapFile} 在缺失时由面板初始化，已存在则保留不覆盖。无需下载、无需自行获取，直接从第二步开始执行。缺失脚本或目录时，直接如实报告「面板资产预置异常」，不要跳过、不要去找别的本地路径碰运气。`,
        `脚本均为纯标准库自包含、清单为纯文本，无需安装依赖、无需阅读源码，按步骤顺序执行即可。`,
      ]
      if (action === 'pool-build') {
        return [
          `用「ETF动量轮动」工具的 pool-build 流程，按当前景气跟踪状态重建当期 ETF 池（${pool}）。`,
          `严格按以下步骤执行，不要跳步：`,
          ...prep,
          `第二步（读取在跟板块）：读取 ${prosperityFile}（prosperity_state.py 维护的景气板块跟踪状态，唯一写入口是脚本 ${stateUrl}）。若无该文件或无在跟板块，直接如实告知用户"还没有在跟的景气板块，请先跑 prosperity-picking 的 screen 动作初始化"，本次只按 ETF 目录的常驻层（layer: base，全收）生成最小池并在报告中注明「未含景气映射」，不臆造板块。`,
          `第三步（映射建池）：对 ${prosperityFile} 里每个在跟板块，从 ${mapFile} 的 layer: sector 菜单按 sector 关键词匹配选 1–2 只代表 ETF（优先上市 ≥1 年、你判断流动性与代表性更好的；上市未满 45 交易日或标注 2025 上市的一律排除并在报告注明）；常驻层（layer: base）全收；layer: extend 仅在板块/主题关键词明确指向时收编（默认不收）。菜单中没有覆盖的新板块：可联网按板块名选 1 只已上市主流行业 ETF 补入，并在报告标注「菜单外补录」。`,
          `第四步（写池）：把当期池写入 ${pool}（极简 YAML：ts_code/name/note，note 附「入选：<板块名>｜复核：今天日期」；跨境品种 note 须含 QDII 标记）。同时把新增品种的补录建议追加写到 ${mapFile} 对应层（layer 与 sector 字段照抄既有格式）——自动步进对目录只追加、不删除；夕阳/死仓品种（用户拍板或你给我明确说明）才可做下架修剪：从 sector 层移到「下架休眠区」并注明原因与日期，不许物理删行。`,
          `第五步（汇报）：列表汇报当期池构成（常驻 N 只 + 各板块映射明细 + 排除项及原因），并把刷库诊断一并给了：python scripts/etf_rotation_strategy.py --pool ${pool} --plan（只打印库内数据状态，不计算）。提示用户跑 run 动作即可出轮动持仓。`,
        ].join('\n')
      }
      return [
        `用「ETF动量轮动」工具，对当期 ETF 池（${pool}）做一遍 24 日加权回归斜率×R² 动量排名并给出前 K 等权目标组合。`,
        `严格按以下步骤执行，不要跳步：`,
        ...prep,
        `第二步（刷库）：若 ${pool} 不存在，直接如实告知"ETF 池尚未构建，请先跑 pool-build（按景气研究重建当期池）"，不要退回自建名单触碰运气；存在则执行：python scripts/fetch_quotes.py --watchlist ${pool} --min-bars 45 --full-days 120${tokenArg}`,
        `脚本直连 tushare REST API，对照本地行情库 output/quotes-store/ 把每只 ETF 增量补到最新交易日（新票或库内不足 45 根的自动全量取近 120 自然日），幂等合并写回；输出为汇总式，K 线与逐票明细不会出现；用一两句话转达刷库结果即可。`,
        `第二步失败分流（退出码见脚本输出）：退出码 2（缺 token）→ 如实转告用户按提示配置 TUSHARE_TOKEN（--token 参数 / 环境变量 / 工作区 .env 写 TUSHARE_TOKEN=…）后重跑第二步；退出码 1 或 3 → 原样转告失败清单与原因，不要编造行情、不要跳过刷库直接计算。`,
        `第三步（计算）：python scripts/etf_rotation_strategy.py --pool ${pool} --state ${stateFile}${kArg}`,
        `脚本直接读行情库算 24 日加权回归斜率×R² + 三道过滤（R²≥0.4、近3日单日跌幅≤3.5%、得分∈(0,5)），合格榜降序、老仓缓冲 ceil(1.5K)、出前 K 等权目标持仓 + 空槽切货币ETF511880 防御（库内数据缺失或过期超过 10 自然日会 fail-closed 并提示先刷库），标准输出只打印摘要（目标持仓表、调仓变动——含被剔除老仓及原因、防御槽、QDII 溢价人工核提示），「逐只动量与过滤」全池明细不打印、只写入完整报告 output/etf-rotation/plan_<时间戳>.md，并回写持仓状态 ${stateFile}。`,
        `把标准输出中的摘要、目标持仓与调仓变动（被剔除的老仓及原因、新增、防御槽、QDII 溢价提示）原样汇报给用户，不要自行改写或省略数字；「逐只动量与过滤」明细不要读入或整表复述，向用户提示报告 md 文件位置即可。`,
        `池复核提醒（本次只跑排名，不动池）：若池复核日期距今超过一个季度或景气状态 ${prosperityFile} 有更新，建议用户跑 pool-build 重建当期池。`,
      ].join('\n')
    }
    // futures-signal：商品期货近/中/远期多空信号（混合型投研工具）。
    // 脚本 futures_signal.py 自包含纯标准库、直连 tushare 增量刷库并计算四维三周期信号
    // （近期 Donchian+KAMA双线 / 中期 Goulding+Carry_EMA20 / 远期 Baltas+3年分位），
    // 面板投递前通过 /provision 预置到工作区 scripts/futures_signal.py。
    if (skill.id === 'futures-signal') {
      const mode = String(values.mode || 'hybrid').trim()
      const profile = String(values.profile || 'core2_rp').trim()
      const snapshotOnly = String(values.write_state || 'snapshot').trim() !== 'update'
      const universe = String(values.universe || 'standard').trim()
      const codesRaw = String(values.codes || '').trim()
      const reviewTop = String(values.review_top || '').trim() || '2'
      const volTarget = String(values.vol_target || '').trim()
      const portfolioVolTarget = String(values.portfolio_vol_target || '').trim()
      const seasonalCarryFilter = String(values.seasonal_carry_filter || 'on').trim()
      const rebalBuf = String(values.rebalance_buffer || '').trim()
      const extras = []
      if (profile) extras.push(`--profile ${profile}`)
      if (rebalBuf) extras.push(`--rebalance-buffer ${rebalBuf}`)
      if (snapshotOnly) extras.push('--dry-run')
      if (codesRaw) extras.push(`--codes ${codesRaw}`)
      else extras.push(`--universe ${universe}`)
      if (volTarget) extras.push(`--vol-target ${volTarget}`)
      if (portfolioVolTarget) extras.push(`--portfolio-vol-target ${portfolioVolTarget}`)
      if (seasonalCarryFilter === 'off') extras.push('--seasonal-carry-filter false')
      if (tokenArg) extras.push(tokenArg.trim())
      const extraText = extras.length > 0 ? ` ${extras.join(' ')}` : ''
      const lines = [
        `用「商品期货多空信号」工具（${mode === 'hybrid' ? '混合投研模式：客观量化三周期 + 产业基本面复核' : '纯量化信号模式'}），生成商品期货近期 / 中期 / 远期多空研判与波动率目标仓位。`,
        `严格按以下步骤执行，不要跳步：`,
        `第一步：所需脚本（futures_signal.py）已由投研工具面板预置到当前工作区 scripts/ 目录（与插件同版本，每次投递自动覆盖更新）；无需下载、无需自行获取、无需阅读源码，直接从第二步开始执行。若 scripts/ 下缺失该脚本，直接如实报告「面板脚本预置异常」，不要跳过或去别的路径碰运气。`,
        `第二步（量化三周期引擎）：python scripts/futures_signal.py${extraText}`,
        `脚本直连 tushare pro REST API，按 fut_mapping + 单合约 fut_daily 做真实主力换月复权与零前视期限结构 Carry 计算（缓存落 output/futures-signal/cache/）。默认扫描 standard 38 品种，也可选 core20 / emerging / all_active；首次全量刷库约 1–2 分钟，二次增量约 5–10 秒。默认对 LH/C/JD/AP/PK/A/RM 禁用 Carry 入仓但保留展示，并用 60 日未缩放基础组合轨迹执行 10% 组合目标波动二次缩放（上限 4x，传 0 关闭；自定义有效品种少于 5 且未显式传组合目标时自动关闭）。满 60 根的新上市品种自动剔除长周期权重并优雅降级，远期标“新上市”，不足 60 根进入缺口栏；同步拉取注册仓单快照（fut_wsr，异常优雅降级），并产出完整报告 output/futures-signal/report_<时间戳>.md${snapshotOnly ? '；本次为只读快照（--dry-run），不回写 output/futures-signal/state.json。' : '，同时回写 output/futures-signal/state.json 以便下轮追踪方向翻转与换月。'}`,
        `第二步失败分流（退出码见脚本输出）：退出码 2（缺 TUSHARE_TOKEN 或缓存门禁拦截）→ 如实转告用户按提示配置 token（${tokenSourceText}）后重跑；退出码 3（网络/接口持续失败）→ 原样转告异常，绝不编造行情、Carry 或仓单数据。`,
        `第三步（转达客观量化结果）：把标准输出中的「重点共振清单」「全品种三周期多空总表」「换月/交割提醒」「较上期变化」原样清晰呈现给用户，并告知完整报告路径（子信号长表明细留在报告文件中，无需整表复述）。注意：近 3 年价格分位只作赔率/过热风险提示，不作为逆势抄底或摸顶依据。`,
      ]
      if (mode === 'hybrid') {
        const targetDesc = codesRaw
          ? `用户指定的品种（${codesRaw}）`
          : `本轮「三期共振强多 / 强空」中综合得分绝对值最靠前的前 ${reviewTop} 个品种（若无三期强共振品种，则取综合分绝对值前 ${reviewTop} 个或最具代表性的回调/反弹观察窗品种）`
        lines.push(
          `第四步（混合型产业基本面复核）：针对 ${targetDesc}，联网检索最新公开产业信息（全部标注数据时点，查不到如实标缺口、绝不编造），逐品种按三周期补全核查：`,
          `  1. 远期基本面（产能与成本边界）：未来 2–4 季度产能投放/出清节奏、行业加工利润与边际现金成本位置，交叉核对脚本给出的远期趋势与 3 年价格分位提示。`,
          `  2. 中期基本面（库存与基差）：最新显性库存水位及近 4 周去库/累库方向、现货价格与基差、上游开工率/检修计划，与脚本算出的 Carry_EMA20 相互验证（一致则强化信心，背离则重点警示）。`,
          `  3. 近期催化与证伪条件：结合脚本输出的注册仓单、OI 变动与换月提醒，给出短期关键催化、交割逼仓/限仓风险，以及明确的**证伪条件**（什么数据或价位出现说明当前多空逻辑失效）。`,
          `第五步（汇总）：给出「量化三周期结论 × 产业基本面复核」的综合研判（共振确认 / 存在背离及处理建议），注明输出仅供研究参考，不构成投资建议。`,
        )
      } else {
        lines.push(`第四步（汇总）：按上述客观信号给出简要组合敞口与风险提示（换月提醒、极端分位过热/逼空风险），注明输出仅供研究参考，不构成投资建议。`)
      }
      return lines.join('\n')
    }
    // macro-regime：宏观风格、流动性与估值分析（混合型投研工具）。
    // 脚本 macro_regime.py 自包含纯标准库，面板投递前通过 /provision 预置到
    // 工作区 scripts/macro_regime.py；量化四维打分后可联网复核外生宏观事件。
    if (skill.id === 'macro-regime') {
      const mode = String(values.mode || 'hybrid').trim()
      const snapshotOnly = String(values.write_state || 'snapshot').trim() !== 'update'
      const asOfDate = String(values.as_of_date || '').trim()
      const extras = []
      if (snapshotOnly) extras.push('--dry-run')
      if (asOfDate) extras.push(`--date ${asOfDate}`)
      if (tokenArg) extras.push(tokenArg.trim())
      const extraText = extras.length > 0 ? ` ${extras.join(' ')}` : ''
      const lines = [
        `用「宏观风格与攻防档位」工具（${mode === 'hybrid' ? '混合诊断模式：量化四维打分 + 外生宏观事件复核' : '纯量化仪表盘模式'}），评估当前宏观风格、流动性与估值位置，基准日期为 ${asOfDate || '今日'}。`,
        `严格按以下步骤执行，不要跳步：`,
        `第一步：所需脚本（macro_regime.py）已由投研工具面板预置到当前工作区 scripts/ 目录（与插件同版本，每次投递自动覆盖更新）；无需下载、无需自行获取、无需阅读源码，直接从第二步开始执行。若 scripts/ 下缺失该脚本，直接如实报告「面板脚本预置异常」，不要跳过或去别的路径碰运气。`,
        `第二步（量化四维仪表盘）：python scripts/macro_regime.py${extraText}`,
        `脚本为自包含纯标准库程序，直连 tushare 与公开数据源，计算全球风险与流动性、国内流动性与信用、A股估值与 ERP、跨资产风险偏好四维得分，并映射进攻/均衡/防御三档哑铃配比。${snapshotOnly ? '本次为只读快照（--dry-run），不写报告，也不覆盖 output/macro-regime/state.json。' : '本次为正式更新，完整报告落盘 output/macro-regime/report_<时间戳>.md，并回写 output/macro-regime/state.json。'}`,
        `第二步失败分流：退出码 2（缺 TUSHARE_TOKEN）→ 如实转告用户按提示配置 token（${tokenSourceText}）后重跑；非核心源异常按脚本降级结果呈现，完整保留数据时点、缺口与降级说明，不编造任何指标。`,
        `第三步（转达客观量化结果）：原样清晰呈现综合得分、四维分项得分与关键依据、对应的进攻/均衡/防御三档哑铃建议及攻防配比，并告知完整报告路径（只读快照未生成报告时明确说明）。不得自行改写或省略分数、档位和数据缺口。`,
      ]
      if (mode === 'hybrid') {
        lines.push(
          `第四步（联网复核外生宏观事件）：以基准日期 ${asOfDate || '今日'} 为时点边界，联网核查以下 4 项，每项给出最新可核验事实、明确数据/事件时点与来源；查不到就如实标缺口，不编造，也不混入基准日之后的信息：`,
          `  1. 全球关税与贸易摩擦：最新关税措施、谈判或执行窗口及其不确定性。`,
          `  2. 主要央行货币政策路径：美联储、欧央行、日本央行及国内央行的最新议息结论、利率路径与下一关键时点。`,
          `  3. 重大地缘冲突：最新进展、升级/缓和信号与关键观察窗口。`,
          `  4. 国内重要会议与政策窗口：已经公布的会议结论，以及尚未召开的重要会议和政策落地时点；未公布内容不得预判成事实。`,
          `第五步（综合研判）：把四项外生事件与量化四维结果交叉验证，明确给出是否需要在定量档位基础上**手动下调一档**及理由；若至少 2 项处于未落地的高不确定态，按手动下调一档给出综合研判，并同时保留脚本原始定量档位，不直接篡改脚本得分。`,
          `第六步（汇总）：汇总最终风格与攻防档位、核心依据、证伪条件及报告路径，注明仅供研究参考，不构成投资建议。`,
        )
      } else {
        lines.push(`第四步（汇总）：按客观量化结果给出简要风格与攻防档位研判、主要风险和报告路径，注明仅供研究参考，不构成投资建议。`)
      }
      return lines.join('\n')
    }
    // theme-catalyst：题材记忆与 9:25 竞价路由。普通模式只收“日期 + 可选关注方向 +
    // 可选新闻材料”，由助手搜集热点、确认题材、核对时点并组装引擎数据；原始 JSON
    // / 题材 ID / 催化等级 / 时间戳不再暴露给普通用户。已有完整快照才走高级直读。
    // 纯标准库引擎包、注册表与技能规约由面板预置到 scripts/theme_catalyst/。
    if (skill.id === 'theme-catalyst') {
      const request = buildThemeCatalystRequest(values)
      const overlayFile = 'output/theme-catalyst/themes_registry.overlay.json'
      const cli = `python -m scripts.theme_catalyst.cli --overlay ${overlayFile}`
      const lines = [
        '用「题材催化 · 竞价联动」工具执行 A股热点题材确认与 9:25 集合竞价路由。',
        '严格按以下步骤执行，不要跳步：',
        `第一步（资产与规则）：面板已把纯标准库引擎包（__init__.py / engine.py / cli.py 等）与技能规约 SKILL.md 预置到当前工作区 scripts/theme_catalyst/。先读 scripts/theme_catalyst/SKILL.md；工作区动态题材记忆库 ${overlayFile} 是唯一活跃题材真源，不再读取或合并插件包内静态 themes_registry.json。文件不存在时按完整动态库结构新建。无需下载或安装第三方依赖。若资产缺失，直接如实报告「面板资产预置异常」。`,
      ]
      if (request.mode === 'file') {
        const inputFile = request.dataFile.replace(/"/g, '\\"')
        lines.push(
          `第二步（高级模式·已有快照）：直接以当前工作区 JSON 文件 "${inputFile}" 作为完整 CLI payload 输入（相对路径相对工作区根目录）；不要改写该文件，也不要重新搜集或重造 payload。`,
          `第三步（运行确定性引擎）：${cli} --input-json "${inputFile}"`,
        )
      } else {
        const focusText = request.focus || '未限定（全市场热点扫描）'
        const newsText = request.news || '未提供（请主动检索公开资讯）'
        lines.push(
          `第二步（确认时点并搜集热点）：本次决策日为 ${request.date}，决策截面固定为 ${request.date}T09:25:00，事件发布截止线为 ${request.date}T09:15:00（北京时间）。`,
          `先主动检索前一交易日 15:00 至 ${request.date} 09:15 已公开的隔夜新闻、公告、08:00–09:00 晨报/早间电报与市场热度，提炼当前最强热点方向；再把热点关键词与工作区动态题材记忆库 ${overlayFile} 逐一匹配，记录来源、标题、精确到分钟的 pub_time 与匹配依据。若当前尚未到 ${request.date} 09:25，只使用当前已公开的信息，不推测尚未发生的事件。`,
          `- 用户关注/排除方向：${focusText}。这只是筛选条件或线索，不能直接当作已确认的 theme_id；题材与催化等级必须由公开热点证据和注册表共同确认。`,
          `- 用户补充的新闻/公告/研报或链接：${newsText}。逐条核对来源与发布时间；无法核验 pub_time 或晚于 ${request.date}T09:15:00 的催化不得进入当日竞价。`,
          '- 动态库新陈代谢（核心职责）：若为新热点，核验 3–8 只核心 A 股并直接写入动态库；若命中已有题材，必须逐只复核现有成员最近辨识度、相关性与盘面代表性，补入新晋前排龙头/20cm 先锋，并将明显掉队、失去板块代表性的旧成员标为 active: false（在 note 中注明原因与日期），绝不无脑复用几个月前的僵尸名单。',
          `  入池标准：每个题材包含稳定 snake_case theme_id、中文 name、3–8 个 keywords、updated_at、summary、members、blacklist。成员必须包含 ts_code、name、tier、board_limit、purity、note、last_verified_at、active（默认 true）：tier 仅取 leader_10cm / elastic_20cm / capacity_core；board_limit 填 10.0 或 20.0；purity 取 high/medium/low；note 写可核验业务/订单/客户证据；active:false 的退潮旧成员不进入竞价池。不得编造成员或证据。`,
          `  将新增/复核后的题材按完整对象写回唯一活跃动态库 ${overlayFile}（不存在则创建）：先读旧库保留其他题材；同名题材更新成员新陈代谢字段，未失效的旧成员保留并刷新 last_verified_at。不得再读取或合并插件包静态 themes_registry.json。`,
          '- 只对动态库内当前 active 题材比较证据强度与热度：优先选择 1 个证据最强、催化等级为 S 或 A 的题材进入引擎；B 级仅观察。',
          `第三步（收集引擎数据并组装 payload）：只对选定题材在动态库中的 active 成员，收集截至 ${request.date} 前一日（T-1）收盘的历史记忆与 ${request.date} 09:25 竞价截面；优先使用可核验公开行情/工作区数据。`,
          `- histories（按 ts_code）：limit_up_days_ago（距 ${request.date} 的交易日天数，只能 >=1，绝不能混入当日 d=0）、max_streak_250d、days_since_spike_peak、drawdown_from_peak、cum_turnover_since_peak。`,
          '- auctions（按 ts_code）：open_pct、auction_amt、prev_day_amt、bid_lock_ratio。没有真实 9:25 竞价数据、真实涨停/筹码数据或来源无法核验时，如实列为数据缺口；不得用昨日、盘后、估算或编造数字冒充竞价快照。',
          '- macro_sentiment_quantile 无可靠分位依据时用默认 0.55，并在汇报中注明这是默认值；不要自行编造分位。',
          '将已核实数据写入 output/theme-catalyst/panel_payload.json（如目录不存在先创建），结构如下：',
          '```json',
          `{"macro_sentiment_quantile": 0.55, "event": {"theme_id": "<基础或overlay中的题材ID>", "catalyst_level": "S|A|B", "pub_time": "YYYY-MM-DDTHH:MM:SS", "decision_time": "${request.date}T09:25:00", "summary": "<催化摘要>"}, "histories": {"<ts_code>": {"limit_up_days_ago": [1], "max_streak_250d": 1}}, "auctions": {"<ts_code>": {"open_pct": 0, "auction_amt": 0, "prev_day_amt": 0, "bid_lock_ratio": 0}}}`,
          '```',
          `第四步（运行确定性引擎）：${cli} --input-json output/theme-catalyst/panel_payload.json`,
        )
      }
      lines.push(
        '结果汇报要求：',
        '- 先列「热点确认与动态库换血」过程：搜到的热点、证据与精确发布时间；明确区分「动态库已有题材并新增/淘汰成员」「本次新入池题材」「证据不足暂未入池」；逐一说明 active:false 的依据与日期。',
        `- 汇报本次写入或更新的 overlay 路径（${overlayFile}）与新增/更新的 theme_id、成员数量及证据要点；未新增则说明原因。`,
        '- 若数据不全导致未触发，必须把数据缺口放在结论前面，说明引擎 action/reason 可能来自数据缺口或结构门槛，不能一概解释为真实市场没有共识；不得补造数据。',
        '- 原样呈现引擎标准输出的 action、reason、anchors、picks（含 rank、ts_code、name、composite_score、memory_score、open_pct、position_scale、rationale）、filtered_out；若退出码非 0 或输出 error，原样转告，不绕过引擎自行判断。',
        '硬约束：',
        '1. 引擎输出是唯一选股路由依据；10cm 涨停或临近涨停锚点只作板块做多共识信号，绝不进入可买推荐；UNBUYABLE_NEAR_LIMIT_UP 不得改写成推荐。',
        '2. REJECTED_LOOKAHEAD、HOLD_OFF、WATCH_ONLY、NO_ANCHOR_CONSENSUS、ANCHOR_OK_NO_COMFORT_TARGET 均为非买入结论，保持空 picks，不追加主观推荐。',
        '3. 不得编造、回填或修改题材归属、注册表成员身份与角色、历史涨停天数、筹码状态、竞价成交额、封单比例、情绪分位与催化时间戳；所有外部数据标注数据时点与来源；入池只记录可核验研究证据，不产生买点。',
        '4. 输出仅供研究参考，不构成投资建议。',
      )
      // 面板开启了微信推送时，在投递指令末尾附上同样的 Computer Use 发送步骤，
      // 方便手动触发题材催化时也自动推送结论摘要到手机。
      const wechatStep = buildWechatNotifyStep(
        {
          enabled: !config || config.wechatNotifyEnabled !== false,
          target: (config && config.wechatTarget) || WECHAT_DEFAULT_TARGET,
        },
        `日期 ${request.date}、入选/胜出的 S/A 级题材、锚点确认情况、可买 picks 或空仓/观察结论、核心催化与风险提示`,
      )
      if (wechatStep) lines.push(wechatStep)
      return lines.join('\n')
    }
    // prosperity-picking：景气板块选股组合工具（筛选景气板块 screen / 选出景气标的 pick）。
    // 状态脚本 prosperity_state.py 与 manage_watchlist.py / fetch_quotes.py /
    // fetch_forecast.py（同花顺机构一致预期，前瞻PE/PEG 的分母）均随插件分发、
    // 由面板预置到工作区 scripts/；个股估值方法论（stock-valuation 的 SKILL.md +
    // data-source.md）同样由面板预置到 scripts/stock-valuation/ 供各板块 subagent 通读
    // （不依赖工作区装有该技能）；pick 的相关性裁决按板块各起一个后台 subagent
    // 并行执行（并发上限 3、完成一个补一个，无 subagent 工具时串行退化），主流程只做
    // 汇总/经用户确认后写入；pick 不做估值（PEG/合理价中值不参与选股）；
    // 板块复核用 prosperity-analysis 框架，观察仓写入一律
    // 委托 watchlist-manager（add + set --PS 板块 key，供板块日后剔除时快速筛选删除）。
    if (skill.id === 'prosperity-picking') {
      const action = String(values.action || 'screen').trim()
      const focus = String(values.focus || '').trim()
      // 范围参数：避免「每次都全量重跑」。screen 支持 all（全量复核+扫新增）/
      // new（只扫当前新热点，不动现有板块）/ only（只处理指定板块——在跟的重筛、
      // 未在跟的研究后新增）；pick 支持 all（每个在跟板块都选）/ only（只为指定
      // 在跟板块选股）。pick+new 与 only 未填板块时提示词直接让用户修正、不执行。
      const scopeRaw = String(values.scope || 'all').trim()
      const scope = scopeRaw === 'new' || scopeRaw === 'only' ? scopeRaw : 'all'
      // 指定板块：逗号/顿号/分号/空格分隔；板块 id 或中文板块名均可
      // （id 用于复核/选股，中文名用于 screen 研究新增，新板块的 id 由流程按约定生成）
      const onlySectors = scope === 'only'
        ? String(values.sectors || '').split(/[,，、;；\s]+/).filter(Boolean)
        : []
      const onlyText = onlySectors.join('、')
      const stateFile = 'output/prosperity/state.yaml'
      const watchlist = 'output/watchlist/watchlist.yaml'
      const isPick = action === 'pick'
      // 科创板（688/689）剔除开关：默认剔除（面板默认 on），切成 off 时不剔除。
      // 只作用于 pick 的候选池；screen 选的是板块，不受影响。
      const excludeStar = String(values.exclude_star || 'on').trim() !== 'off'
      const lines = [
        `执行「景气板块选股」工具${isPick ? '的「选出景气标的」' : '的「筛选/复核景气板块」'}流程（景气投资跟踪状态：${stateFile}）。`,
        `本轮范围：${scope === 'all' ? '全部在跟板块（全量）' : scope === 'new' ? '仅扫描当前新热点板块（不动现有板块）' : `仅指定板块：${onlyText || '（未填写）'}`}——严格按范围执行，不越界处理范围外的板块。`,
        `第一步：所需脚本已由投研工具面板预置到当前工作区 scripts/ 目录（与插件同版本，每次投递自动覆盖更新）：prosperity_state.py、manage_watchlist.py${isPick ? '、fetch_quotes.py（只用于 ST/流动性核验，不做估值）' : ''}；无需下载、无需自行获取、无需检查是否存在，直接从第二步开始执行。若 scripts/ 下缺失对应脚本，直接如实报告「面板脚本预置异常」，不要跳过、不要去找别的本地路径碰运气。`,
        `脚本均为纯标准库自包含脚本，无需安装任何依赖；用法已在后续命令中完整给出，无需阅读或分析脚本源码。`,
        `第二步（读状态）：python scripts/prosperity_state.py`,
      ]
      if (isPick) {
        if (scope === 'new') {
          lines.push(
            `范围「仅扫描新热点」对选股动作无意义：pick 是从已跟踪的景气板块里选股，不涉及新增板块扫描。直接向用户说明，请其改用「全部在跟板块」或「仅指定板块」后重跑，本轮不执行任何选股、不起 subagent。`,
          )
        } else if (scope === 'only' && onlySectors.length === 0) {
          lines.push(
            `选了「仅指定板块」却未填写指定板块：直接向用户说明并请其在「指定板块」栏填入板块 id 后重跑，本轮不执行任何选股、不起 subagent。`,
          )
        } else {
          lines.push(
          `门槛（硬拒绝）：若输出含「当前没有跟踪中的景气板块」（或状态文件不存在），拒绝本次请求并终止流程：向用户说明——景气标的必须先有景气板块名单，请先运行本工具的「筛选/复核景气板块」动作完成初始化或复核；不要凭印象选股、不要绕过该门槛。`,
          `第三步（分板块并行${scope === 'only' ? `，本轮范围：仅指定板块 ${onlyText}` : ''}）：对${scope === 'only' ? '指定板块各' : '每个在跟板块'}起一个后台 subagent，由它完成该板块的「清点 → 相关性裁决 → 流动性核验」全流程${scope === 'only' ? '；先对照第二步在跟列表核对指定板块：在跟的才执行，不在跟的如实报告并略过、全部为不在跟则终止并请用户核对板块 id（pick 不支持凭指定名称新增板块，想新增板块请先跑 screen）；其余在跟板块本轮不动、不重选' : ''}；并发上限 3——先同时起前 3 个板块，之后每收到一个 subagent 完成通知就补起下一个未开始的板块，直到全部目标板块完成（目标板块 ≤3 个时一次性全起；会话没有 subagent 工具时退化为串行逐板块自行完成下述任务，流程与产出不变）。`,
          `本工具不做估值：**不计算、不引用 PEG，不使用合理价中值或安全边际，也不打估值分档标签**。选股（入池）的唯一依据是相关性；估值判断交给 stock-valuation 等专用工具，不要在本轮混进来。`,
          excludeStar
            ? `科创板剔除开关：**on（默认）**——688 系列（含 689 CDR）标的不进入候选池，清点阶段直接排除，既不参与相关性裁决、也不写入观察仓；在排除清单里按「科创板剔除」记主因。`
            : `科创板剔除开关：**off**——688/689 开头的相关标的照常参与相关性裁决与入池。`,
          `每个 subagent 的提示词必须自包含（subagent 看不到当前会话），按下面整段模板填入该板块实际信息后发出：`,
          `「你是景气板块选股的板块执行单元，只负责下面这一个板块，不写观察仓、不改任何状态文件、只返回结构化结果不写文件。当前工作区 scripts/ 下已有 fetch_quotes.py（只用于 ST/流动性核验）。`,
          `板块信息：id=<板块id>，名称=<板块名>，入选原因=<reason>，最近复核结论=<note>（均取自状态输出）。`,
          `核心原则：只判相关性，不做估值。不要计算或引用 PEG、前瞻PE、合理价、安全边际、估值分位——这些不属于本工具。你唯一要回答的是：这家公司的主营业务是不是这个板块、占比多少、证据是什么。`,
          `阶段 1 清点：联网研究该板块相关的全部 A 股标的——范围是「板块成分股 ∪ 主营与该板块直接相关的公司」，通常几十只；硬上限 100 只（超出时按「板块业务营收占比 × 行业地位」取前 100 并在结果里说明被截断），严禁把全市场 5000+ 只当候选池，板块本身就是候选范围的边界；候选仅 A 股（沪深主板/创业板/科创板/北交所，北交所标的可选；不选港股）。${excludeStar ? '**本轮剔除科创板：代码以 688 或 689 开头的标的在清点阶段直接排除**，不进入候选池、不做相关性裁决、不写观察仓，在排除清单里按「科创板剔除」记主因。' : '本轮不剔除科创板：688/689 开头的相关标的照常参与裁决与入池。'}`,
          `阶段 2 相关性裁决（证据制，不设比例门槛）：满足下列任一证据即可入池，三条都拿不出即出池。① 收入型——确有该板块相关业务的营业收入，给出分部收入或主营构成的**金额、报告期与口径**；不设占比下限，占比低但金额与增速可核验的专项业务同样算，只要说清「是哪块业务、多少钱」。② 支出型——该板块相关的采购、资本开支、在建工程或研发投入，给出金额、期间与用途。③ 链条型——可核验的传导证据：主要客户及供货内容、中标/订单/框架协议（**须有金额或数量**）、产能或在建项目、上下游参股绑定，必须写清「谁→谁、传导什么」。排除：a) 三类证据都拿不出；b) 只有「战略合作/意向/将布局」而无金额无产能；c) 仅参股形成的投资收益、纯贸易转手（无自研无产能）；d) ST/退市风险。**禁止用行业分类词充当相关性证据**——「医药制造业」「医药工业」「其他业务」这类无区分力的分类名不算证据（中成药正是靠「医药制造业」命中「医药」混进创新药板块的）；分部名无法区分业务时必须回到产品/客户/订单/支出层面找证据，证不出就不入池。每条入池必须标明**证据类型**（收入型/支出型/链条型）与具体数值或关系，不写「受益于 XX 景气」这类套话。是否盈利、有无机构覆盖都不影响相关性判定。`,
          `阶段 3 流动性核验：对相关性入池标的（全量）一次性跑 python scripts/fetch_quotes.py --snapshot <池内全部代码逗号分隔>${tokenArg}，只为确认 ST/停牌/长期低成交额等不可交易情形；快照里的 PE/PB 一律不作为判断依据。流动性不足的剔除并记主因。`,
          `返回结构化结果：入池清单（相关性达标全量）每只的 代码/名称/相关性证据（类型＝收入型/支出型/链条型 + 具体数值或关系 + 来源与时点）/相关逻辑一句话/风险点；排除清单：代码/名称/排除主因；统计：清点数 → 相关性纳入 → 排除数（按主因分布）。全部标注数据时点。不要输出任何估值结论。」`,
          `第四步（汇总核查）：全部目标板块的 subagent 完成后合并结果：同一标的被多个板块选中时只保留一条，PS 归属相关逻辑更强的主板块、并在相关逻辑里注明另一板块；核查${scope === 'only' ? `指定板块 ${onlyText} ` : '每个在跟板块'}均已覆盖、各板块相关性裁决统计（纳入/排除数、排除主因分布）如实转达；**每板块抽 2–3 只复核相关性证据链**（收入型是否给了金额与期间、链条型是否给了有金额的订单或产能，而不是行业分类词或「战略合作」空话）；某板块 subagent 失败或超时 → 如实报告该板块缺口、可单独重跑该板块，不编造结果。`,
          `第五步（报告）：主表为相关性入池清单（代码/名称/所属板块 PS id/相关性证据/相关逻辑一句话/风险点），附表为排除清单（含排除主因）与按板块的主因分布；**不输出估值结论、不排名**。写入选股报告 output/prosperity/report_<时间戳>.md（含全部证据时点与各板块结论来源），并把表格完整呈现给用户。`,
          `第六步（先问后写）：询问用户「是否将上述相关性入池标的加入观察仓？」——写入的是相关性全量；得到明确同意后逐只写入（幂等，已在仓的只补 param）：`,
          `  python scripts/manage_watchlist.py add <代码> --name "<名称>" --note "<相关逻辑一句话>｜板块占比 <X%>" --source prosperity-picking`,
          `  python scripts/manage_watchlist.py set <代码> --PS <板块id> --PS_DATE <今日日期>`,
          `--PS（板块 id）与 --PS_DATE（打标日期）即板块 key，供板块日后剔除时按 PS=<板块id> 快速筛选删除该板块全部标的。用户不同意 → 只保留报告、不写观察仓，如实说明。${excludeStar ? '写入前再核一遍：代码以 688/689 开头的标的**一律不写**（本轮剔除科创板开关为 on），若误入清单请剔除并说明。' : ''}`,
          `第七步（已在仓但本轮未入池）：对观察仓中该板块的既有标的核对一遍——本轮因弱相关/蹭概念被排除的${excludeStar ? '，以及代码以 688/689 开头、按科创板剔除规则本不该保留的' : ''}，单独列出代码与原因并询问用户是否移出，不自动删除。`,
          `第八步：汇报写入结果（入池成功清单/已存在清单/既有标的的处理结果）与报告文件位置。`,
          )
        }
      } else {
        lines.push(
          `按第二步输出分流：`,
          `【分支 A：输出含「当前没有跟踪中的景气板块」（或状态文件不存在）→ 初始化】`,
          `第三步：按景气投资方法论（自上而下宏观定位→中观行业景气→业绩兑现确认；核心信号：行业盈利增速方向 + 分析师一致预期上修/下修的二阶导）联网检索当前 A股（沪深北，含北交所）处于盈利景气上行通道的板块（港股公司可作板块景气证据参考，但选标的仅 A 股；web_search 取证，标注数据时点，不编造）。`,
          `第四步：选出 2–5 个当前最景气的板块（宁缺毋滥，上行早段优先于情绪饱满的中后段），逐个给出：景气位置/景气信号（具体证据+时点）/盈利方向（一阶导+二阶导）/估值口径（前瞻PE/分位）/风险点。`,
          `第五步：逐个登记（板块 id 用小写英文短代号，如 ai-compute、robotics——它是观察仓 PS param 的值）：python scripts/prosperity_state.py add <板块id> --name "<板块名>" --reason "<入选原因与核心证据>"`,
          `第六步：把初始化报告写入 output/prosperity/report_<时间戳>.md（含每个板块的上述字段与证据时点），向用户完整汇报每个板块的入选原因。初始化不选个股、不写观察仓——那是「选出景气标的」动作的事。`,
        )
        // 分支 B（已存在在跟板块）按范围分流：all 全量复核+扫新增、new 只扫新热点、
        // only 只处理指定板块（在跟的重筛、未在跟的研究后新增），避免每次全量重跑。
        if (scope === 'only' && onlySectors.length === 0) {
          lines.push(
            `【范围说明】本轮选了「仅指定板块」却未填写指定板块：直接向用户说明并请其在「指定板块」栏填入板块 id 或中文板块名后重跑，本轮不做任何复核/新增。`,
          )
        } else if (scope === 'new') {
          lines.push(
            `【分支 B（已存在在跟板块；本轮范围：仅扫描当前新热点板块，不动任何现有板块）】`,
            `第三步：联网扫描当前市场上是否有新的景气板块值得新增（同分支 A 研究口径，标注数据时点；先与第二步输出的在跟板块比对去重——已在跟方向不重复登记）。本轮不对任何在跟板块重新取证、不改其复核结论。`,
            `第四步：筛出真正值得新增的板块（可为 0 个，宁缺毋滥；上行早段优先于情绪饱满的中后段），逐个登记：python scripts/prosperity_state.py add <板块id> --name "<板块名>" --reason "<入选原因与核心证据>"。没有值得新增的也要如实说明。`,
            `第五步：把本轮扫描报告写入 output/prosperity/report_<时间戳>.md（扫描口径/候选与取舍/新增结果，含证据时点），向用户完整汇报。`,
          )
        } else if (scope === 'only') {
          lines.push(
            `【分支 B（已存在在跟板块；本轮范围：仅处理指定板块 ${onlyText}，不碰其他板块、不做全市场新热点扫描）】`,
            `第三步：对照第二步在跟列表逐个核对指定板块——在跟的：联网取证复核（标注时点：景气点——盈利/订单/价格/预期上修等正向证据，与风险点——预期下修/拥挤度/估值分位过高/景气与股价脱钩等负向证据，分别列出）；不在跟的（用户指名要新增的方向，可以给中文名）：按分支 A 研究口径联网取证，确认处于盈利景气上行通道才纳入。`,
            `第四步：结论分三类处理：复核后仍景气 → python scripts/prosperity_state.py review <板块id> --note "<景气点/风险点一句话结论>"；值得新增（含用户指名方向）→ python scripts/prosperity_state.py add <板块id> --name "<板块名>" --reason "<入选原因>"（板块 id 用小写英文短代号，如 ai-compute、robotics——它是观察仓 PS param 的值）；复核后不再景气要剔除 → 必须先走第五步的用户确认，确认后才 python scripts/prosperity_state.py rm <板块id> --reason "<不再景气原因>"。未被指定的在跟板块本轮一律不动。`,
            `第五步（剔除板块必须先问）：对每个拟剔除板块，先询问用户「是否把观察仓中该板块的标的（PS=<板块id>）一并踢出观察仓？」：用户同意 → 先 python scripts/manage_watchlist.py list --where PS=<板块id> 精确筛出该板块全部观察仓标的，逐个 python scripts/manage_watchlist.py rm <代码>，踢完再 rm 板块；用户不同意或暂不处理 → 只剔除板块跟踪状态（rm 板块），观察仓条目原样保留。`,
            `第六步：把复核报告写入 output/prosperity/report_<时间戳>.md（本轮仅覆盖指定板块：各板块景气点/风险点/结论、剔除与新增汇总、观察仓联动结果，含证据时点），向用户完整汇报。`,
          )
        } else {
          lines.push(
            `【分支 B（已存在在跟板块；本轮范围：全量复核）】`,
            `第三步：对每个在跟板块重新联网取证（标注时点）：当前是否仍然景气——景气点（盈利/订单/价格/预期上修等正向证据）与风险点（预期下修/拥挤度/估值分位过高/景气与股价脱钩等负向证据）分别列出。`,
            `第四步：再扫描一次当前市场上是否有新的景气板块值得新增（同分支 A 研究口径）。`,
            `第五步：结论分三类处理：保留且仍景气 → python scripts/prosperity_state.py review <板块id> --note "<景气点/风险点一句话结论>"；新增 → python scripts/prosperity_state.py add <板块id> --name "<板块名>" --reason "<入选原因>"；剔除（不再景气）→ 必须先走第六步的用户确认，确认后才 python scripts/prosperity_state.py rm <板块id> --reason "<不再景气原因>"。`,
            `第六步（剔除板块必须先问）：对每个拟剔除板块，先询问用户「是否把观察仓中该板块的标的（PS=<板块id>）一并踢出观察仓？」：用户同意 → 先 python scripts/manage_watchlist.py list --where PS=<板块id> 精确筛出该板块全部观察仓标的，逐个 python scripts/manage_watchlist.py rm <代码>，踢完再 rm 板块；用户不同意或暂不处理 → 只剔除板块跟踪状态（rm 板块），观察仓条目原样保留。`,
            `第七步：把复核报告写入 output/prosperity/report_<时间戳>.md（每个板块的景气点/风险点/结论、剔除与新增汇总、观察仓联动结果），向用户完整汇报。`,
          )
        }
      }
      lines.push(
        `硬约束：`,
        `1. 所有景气/相关性判断必须联网取证并标注数据时点，取不到证据的方向不下结论。`,
        `2. 板块 id 只用小写字母/数字/连字符（它是观察仓 PS param 的值，供快速筛选删除）。`,
        `3. 观察仓的增删一律走 manage_watchlist.py（add/set/rm），不直接改 ${watchlist}。`,
        `4. 输出仅供研究参考，不构成投资建议。`,
        `5. pick 的分板块 subagent 只做相关性与流动性判断并返回结构化结果，不写观察仓、不改状态文件；一切写入由主流程经用户确认后统一执行。`,
        `6. pick 候选标的仅 A 股（沪深主板/创业板/科创板/北交所），不选港股。`,
        `7. 严格遵守本轮范围：new 不改动任何现有板块，only 不处理指定以外的板块，pick 无 new 范围；范围与流程冲突时以范围校验提示为准、不越界执行。`,
        `8. pick 的入池只由相关性决定，全量写入；**本轮不做估值**——不计算或引用 PEG、不使用合理价中值/安全边际、不打估值分档标签，也不输出估值排名。`,
        `9. 相关性裁决是证据制、**不设收入占比门槛**：收入型（金额+报告期）、支出型（采购/在建/研发投入金额）、链条型（客户供货、**有金额或数量**的订单、产能项目、上下游绑定）三类任一即可入池；三类都拿不出、「战略合作/意向/将布局」无金额无产能、仅参股投资收益或纯贸易转手的一律不入池。`,
        `10. 「医药制造业」「医药工业」「其他业务」这类无区分力的行业分类词**不算相关性证据**；分部名区分不出业务时必须回到产品/客户/订单/支出层面找证据，证不出即不入池。`,
        `11. 清点范围是「该板块相关标的」（硬上限 100 只），不是全市场扫描：不得把全 A 股 5000+ 只当候选池，超出上限的按「相关性证据强度 × 行业地位」截断并说明。`,
        `12. 科创板剔除开关（本轮 ${excludeStar ? 'on' : 'off'}）：${excludeStar ? '代码以 688/689 开头的标的**不得进入候选池、不得写入观察仓**，在排除清单里按「科创板剔除」记主因。' : '688/689 开头的标的照常参与裁决与入池。'}`,
      )
      if (focus) lines.push(`用户补充要求：${focus}（与上述流程或硬约束冲突时，以流程硬约束为准）。`)
      return lines.join('\n')
    }
    // watchlist-manager：观察仓清单的增删改查 + 其他工具 param 的透传写入口。
    // 与 w-bottom-screener 同一分发模式：脚本真源 src/workspace-init/manage_watchlist.py
    // 随插件包分发，由面板预置到工作区 scripts/ 后执行；纯标准库，无需联网/无需 MCP。
    if (skill.id === 'watchlist-manager') {
      const action = String(values.action || 'add').trim()
      const code = String(values.code || '').trim()
      const name = String(values.name || '').trim()
      const note = String(values.note || '').trim()
      const setParams = String(values.set_params || '').trim()
      const search = String(values.search || '').trim()
      if (action !== 'list' && !code) {
        return `「观察仓管理」${action} 操作需要股票代码：请在表单里填写「股票代码」（如 600519 / 600519.SH / 00700）后重新运行。`
      }
      if (action === 'set' && !setParams) {
        return `「观察仓管理」set 操作需要至少一对 param：请在表单「param 透传」里填写，如 --BS B --BS_DATE 2025-06-03，然后重新运行。`
      }
      const watchlist = 'output/watchlist/watchlist.yaml'
      let cmd = `python scripts/manage_watchlist.py --watchlist ${watchlist}`
      if (action === 'list') {
        cmd += ' list' // 显式 list 子命令（无搜索条件时等价于全量列出）
        if (search) cmd += ` ${search}`
      } else if (action === 'set') {
        cmd += ` set ${code} ${setParams}`
      } else if (action === 'rm' || action === 'check') {
        cmd += ` ${action} ${code}`
      } else {
        const extras = []
        if (name) extras.push(`--name "${name}"`)
        if (note) extras.push(`--note "${note}"`)
        cmd += ` add ${code}${extras.length > 0 ? ' ' + extras.join(' ') : ''}`
      }
      return [
        `用「观察仓管理」工具对观察仓标的池（${watchlist}）执行 ${action} 操作。`,
        `第一步：所需脚本 manage_watchlist.py 已由投研工具面板预置到当前工作区 scripts/ 目录（与插件同版本，每次投递自动覆盖更新）；无需下载、无需自行获取，直接从第二步开始执行。若 scripts/ 下缺失该脚本，直接如实报告「面板脚本预置异常」，不要跳过、不要去找别的本地路径碰运气。`,
        `该脚本为纯标准库自包含脚本，无需联网、无需 MCP、无需安装任何依赖；用法已在后续命令中完整给出，无需阅读或分析脚本源码。`,
        `第二步：${cmd}`,
        `行为说明：add 幂等（已在仓则只更新 name/note、保留首加日期）；清单不存在时 add 自动创建、其他操作会报错并提示；rm 对不在仓的标的返回退出码 1；check 退出码 0=在仓、1=不在（这是查询结果而非命令失败，如实转达）；set 只更新已在仓的条目（不在仓会报错，此时提示用户改用 add）；list 支持搜索——后接关键字（不区分大小写，包含匹配 代码/名称/备注/来源/param 值）或 --where KEY=VALUE 按 param 精确筛选（单写 KEY 表示键存在；可多对、多条件 AND；如 --where PS=ai-compute 筛某景气板块全部标的），两者可组合；无命中时输出「命中 0 只」且退出码 0（这是查询结果而非命令失败）。`,
        `第三步：把脚本的标准输出原样汇报给用户（list 会列出（或按搜索条件筛出）观察标的、各自备注与 param），不要省略条目。`,
      ].join('\n')
    }
    // feishen-trading-logic：决策框架型工具。
    // 目标工作区可能是空目录，会话里没有本仓库的 .agents/skills；因此不调用 skill，
    // 而是用面板预置到 scripts/feishen-trading-logic/ 的三份 Markdown 资产按其执行，
    // 个股行情证据由 fetch_quotes.py 直连补齐（同由面板预置）。
    if (skill.id === 'feishen-trading-logic') {
      const question = String(values.question || '').trim()
      if (!question) {
        return '「飞神交易逻辑」需要填写「问题/任务」后运行。'
      }
      const modeLabels = {
        auto: '自动判断',
        pool: '候选池 / 观察池',
        compare: '对比（多只/多方向）',
        stock: '单股分析',
        portfolio: '持仓 / 成本处理',
        review: '交易复盘',
      }
      const horizonLabels = {
        auto: '自动判断',
        short: '短线',
        swing: '波段',
        medium: '中期趋势',
        long: '长期跟踪',
      }
      const mode = modeLabels[values.mode] ? values.mode : 'auto'
      const horizon = horizonLabels[values.horizon] ? values.horizon : 'auto'
      const symbols = String(values.symbols || '').trim()
      const theme = String(values.theme || '').trim()
      const positionContext = String(values.position_context || '').trim()
      const assetDir = 'scripts/feishen-trading-logic'
      const lines = [
        `执行「飞神交易逻辑」工具。目标工作区可能不含本仓库的 .agents/skills：不要调用 skill，也不要寻找本地技能目录；该工具的方法论与参考文档以三份 Markdown 资产随插件分发。`,
        `第一步：四份资产（SKILL.md、feishen-rulebook.md、feishen-aliases.md、fetch_quotes.py）已由投研工具面板预置到当前工作区（前三份在 ${assetDir}/、脚本在 scripts/，均与插件同版本，每次投递自动覆盖更新）；无需下载、无需自行获取，直接从第二步开始执行。若对应目录下缺失资产，直接如实报告「面板资产预置异常」，不要跳过、不要去找别的本地路径碰运气。`,
        `第二步：完整阅读 ${assetDir}/SKILL.md，然后阅读 ${assetDir}/feishen-rulebook.md 与 ${assetDir}/feishen-aliases.md；只允许用这三份本地资产实施该框架，不调用同名 skill。`,
        `任务：${question}`,
        `表单指定的分析模式：${modeLabels[mode]}；若与任务本身语义冲突，以任务语义而定，但不要降低证据要求。`,
        `表单指定的交易周期：${horizonLabels[horizon]}；若未明确，先由市场/板块/个股证据推断并说明。`,
      ]
      if (symbols) lines.push(`标的线索：${symbols}。如含昵称/谐音，先按预置的 feishen-aliases.md 解析；别名未确认且影响结论时必须留确认状态。`)
      if (theme) lines.push(`板块/题材线索：${theme}。先判断行业/题材阶段，再判断个股角色。`)
      if (positionContext) lines.push(`持仓/成本上下文：${positionContext}。按战略仓/战术仓、做T边界和失效条件处理。`)
      return lines.concat([
        `硬约束：`,
        `1. 严格按「市场环境→板块阶段→个股角色→量价触发→交易周期→成本仓位→条件动作」顺序推理，不允许从股票名直接跳到买卖结论。`,
        `2. 个股价格/量能证据优先用本地脚本校验：直接跑 python scripts/fetch_quotes.py --snapshot <代码>${tokenArg} 取最新收盘/涨跌幅/换手/PE/PB/市值快照（脚本已随面板预置到工作区 scripts/，纯标准库，${tokenSourceText}）；板块/市场级证据取不到时明确输出证据缺口，并只停留在候选观察/待验证，不编造价格、成交量、板块强弱或新闻。`,
        `3. 候选池模式只给方向级触发与失效条件；进入 1–3 只标的或问到买点、卖点、当前价格、剔除条件时，明确切换为个股/持仓模式，并给触发、持有、做T、减仓/退出、失效、证据与置信度。`,
        `4. 动作只使用条件式标签：核心观察、候选观察、持有观察、分层参与、做T观察、减仓/回避；不输出「必买」「必卖」。`,
        `5. 中长期结论必须给兑现窗口、中间验证节点、战略仓/战术仓处理，以及到期未兑现的重估条件。`,
        `6. 默认不主动把结论写回观察仓；确需持续跟踪时，仅在结尾建议使用「观察仓管理」添加对应标的，不直接修改任何清单。`,
        `7. 按 SKILL.md 模板输出人类可读结论，并在末尾提醒仅供研究参考，不构成投资建议。`,
      ]).join('\n')
    }
    // bili-video-summary：自包含脚本型 tool（与 w-bottom-screener 同一分发模式）。
    // 脚本真源 src/workspace-init/transcribe_video.py 随插件包分发，由面板预置到
    // 工作区 scripts/；目标工作区无需任何 .agents/skills 即可运行。依赖
    // yt-dlp + faster-whisper，非纯标准库，故指令里显式处理「依赖自检/补装 +
    // 模型缓存收拢 + 幂等跳过转录 + 读稿分析」。
    if (skill.id === 'bili-video-summary') {
      const video = String(values.video || '').trim()
      const model = (values.model && String(values.model).trim()) || 'small'
      const modelFlag = model && model !== 'small' ? ` --model ${model}` : ''
      return [
        `用「B站视频总结」工具总结一个 B站视频。视频：${video}（识别模型：${model}）`,
        `先给用户一句「时间预期与说明」再动手：首次运行需装依赖（yt-dlp、faster-whisper）并下载一次 whisper 模型（${model==='tiny'?'约75MB':model==='base'?'约145MB':'约460MB'}），这一步只在第一次发生、之后每台机器永久复用；转录本身约 ${model==='tiny'?'0.5~1':model==='base'?'0.6~1.2':'0.4~0.8'} 倍音频时长（cpu）。也就是说：长视频慢在所难免，但换用 base/tiny 会显著更快，且二次总结同一 BV 号直接秒出（跳过转录）。请把这段话简要转达给用户。`,
        `严格按以下步骤执行，不要跳步；环境相关步骤有明确边界：权限不足→提权重跑交用户审批，其它失败→停下转告用户，均不换路径。`,
        `第一步：所需三个脚本（transcribe_video.py、setup_runtime.py、fetch_quotes.py）已由投研工具面板预置到当前工作区 scripts/ 目录（与插件同版本，每次投递自动覆盖更新）；无需下载、无需自行获取，直接从第二步开始执行。若 scripts/ 下缺失对应脚本，直接如实报告「面板脚本预置异常」，不要跳过、不要去找别的本地路径碰运气。`,
        `第二步（环境门禁，先判定再决定，不要上来就装）：在工作区根目录运行 \`python scripts/transcribe_video.py --selfcheck\`，看返回的 status 与退出码，按以下三分法处置：`,
        `  · status=python_missing（退出码 2，JSON 里无 python）：系统没有可用的 Python。这是「非插件问题」，**立即停下**，把 JSON 里的 hint 原样转告用户：请用户安装完整版 CPython 3.11+（勾选 Add to PATH）后自己重试；本工具**不会**自动安装 Python，也不做任何替代兜底。`,
        `  · status=ready（退出码 0）：环境已就绪，直接跳到第四步跑转录，跳过第三步。`,
        `  · status=deps_missing（退出码 1）：Python 可用但缺 yt-dlp/faster-whisper。这是插件可自动修复的步骤，进入第三步。`,
        `第三步（装依赖，插件自动，仅在 deps_missing 时执行）：运行 \`python scripts/setup_runtime.py --target .\` 建工作区持久 .venv 并装 yt-dlp、faster-whisper（可选 --with-opencc）。脚本幂等、带 [1/2][2/2] 进度；装完用 \`.venv\\Scripts\\python.exe scripts/transcribe_video.py --selfcheck\` 复核至 ready 再进第四步。安装失败按脚本退出码分流处置：`,
        `  · 退出码 3（需提权：安装撞权限拒绝，Errno 13 / WinError 5 / Access denied——典型是会话文件沙箱的受限令牌与 Python 建临时目录的行为冲突，venv/ensurepip/pip 都会因此失败）：**不要尝试任何替代路径，--target / monkeypatch / 换目录 / 换镜像 / 反复重试都会同样失败**。唯一动作：用本会话的提权机制（如 sandbox_permissions / danger-full-access）重跑**同一条** setup_runtime 命令，附一句理由交用户审批；批准则继续，拒绝则停下如实转告。`,
        `  · 退出码 1（网络/编译/磁盘等安装失败）或提权后仍失败：脚本已打印具体原因，**这是环境问题、非插件问题，立即停下，把原因原样转告用户、等待用户确认后再重试**，不要 monkeypatch、不要 --target 临时目录。`,
        `第四步（跑转录）：用 \`.venv\\Scripts\\python.exe scripts/transcribe_video.py "${video}"${modelFlag} --out output/videos --models output/videos/models\`。`,
        `该脚本已内置：B站 412 反爬、hf-mirror 镜像、关闭 Xet；whisper 模型缓存收拢到 output/videos/models/（有模型就用、没有才下载）；脚本按 [1/4][2/4][3/4][4/4] 打印阶段进度，把每阶段进度如实转达给用户。`,
        `脚本幂等：若 output/videos/<BV号>/transcript.txt 已存在会跳过转录直接输出「完成」；换 BV 号落在各自目录。`,
        `第五步：读取 output/videos/<BV号>/transcript.txt（连同 meta.json 的标题/UP主/时长）做后续分析。`,
        `第六步：按顺序输出结论：`,
        `  (a) 先按语境还原 whisper 谐音错/繁体错（人名、机构、术语不通时纠正，不照抄错字）；`,
        `  (b) 一段话内容摘要（视频在讲什么、结论是什么）；`,
        `  (c) 核心论点链——拆成「前提→推理→结论」，标每一步是事实还是推测；`,
        `  (d) 论据核查表——逐条可验证论据打「属实/基本属实/夸大或错误/无法验证」；A股/港股个股行情论据优先用 scripts/fetch_quotes.py --snapshot <代码>${tokenArg} 核对（脚本已随面板预置到工作区 scripts/，纯标准库，${tokenSourceText}），宏观等取不到的数据如实标注「无法验证」并提示自查方式，绝不编数据；`,
        `  (e) 方法论评价与立场提示——指出论证硬伤（如概率连乘当必然、样本偏差）与 UP 主立场；`,
        `  (f) 免责收尾：以上仅供研究参考，不构成投资建议。`,
      ].join('\n')
    }
    // stock-valuation：方法论资产 + 取数脚本型工具（与 feishen-trading-logic 同模式，不调用 skill）。
    // 目标工作区可能不含 .agents/skills：方法论文档（SKILL.md + data-source.md，预置到
    // scripts/stock-valuation/）与取数脚本（fetch_quotes.py / fetch_forecast.py /
    // fetch_snapshot.py，预置到 scripts/）均随插件分发、由面板在投递前预置到工作区，
    // 按其框架就地估值，任意工作区都能跑通完整取数链。
    if (skill.id === 'stock-valuation') {
      const symbol = String(values.symbol || '').trim()
      if (!symbol) {
        return '「个股估值」需要填写「股票名或代码」后运行。'
      }
      const isHK = String(values.market || 'A').trim() === 'HK'
      const assetDir = 'scripts/stock-valuation'
      return [
        `执行「个股估值」工具，估值对象：${symbol}（市场：${isHK ? '港股' : 'A股'}）。目标工作区可能不含本仓库的 .agents/skills：不要调用 skill，也不要寻找本地技能目录；该工具的方法论文档与取数脚本均随插件分发。`,
        `第一步：五份资产已由投研工具面板预置到当前工作区——方法论文档 SKILL.md 与 data-source.md 在 ${assetDir}/、取数脚本 fetch_quotes.py、fetch_forecast.py、fetch_snapshot.py 在 scripts/（均与插件同版本，每次投递自动覆盖更新）；无需下载、无需自行获取，直接从第二步开始执行。若对应目录下缺失资产，直接如实报告「面板资产预置异常」，不要跳过、不要去找别的本地路径碰运气。`,
        `第二步：完整阅读 ${assetDir}/SKILL.md 与 ${assetDir}/data-source.md（含口径局限：tushare 快照只有静态/TTM 两档 PE、港股缺一致预期取数链与部分估值字段、财务同比字段需逻辑自检），只按这两份本地文档的框架执行估值——识别生意属性 → 选估值锚口径 → 质量溢价/行业β 两个横切维度校准 → 收敛方向性结论，不调用同名 skill；三个取数脚本均为纯标准库自包含脚本，无需安装任何依赖。`,
        `第三步（解析交易代码）：若「${symbol}」是股票名称，先解析到唯一对应代码（A股 6 位、港股 5 位，可联网检索核对公司全称）；解析不出或有多只可能时，先向用户确认再取数，不要凭印象选代码。`,
        `第四步（取实时估值字段）：python scripts/fetch_quotes.py --snapshot <代码>${tokenArg}（${tokenSourceText}），一次取最新收盘/换手/PE 两口径/PB/市值/股息率；该脚本不可用或失败时退回 python scripts/fetch_snapshot.py <代码>（腾讯/东财双源直连，PE 三口径，旁路系统代理）。`,
        isHK
          ? `第五步（机构一致预期，本轮跳过）：港股无同花顺 F10 盈利预测页，一致预期取数链缺失——如实标注数据缺口；前瞻口径改用可得的公开预测或历史增速外推并注明替代口径，不编造机构预测数字。`
          : `第五步（取机构一致预期——前瞻PE/PEG 的分母）：python scripts/fetch_forecast.py <代码> --mcap <总市值亿元>（直连同花顺 F10 盈利预测页、无需 token；总市值亿元 = 快照输出「总市值（万元）÷ 1e4」）；无机构覆盖或取数失败时如实标注数据缺口与替代口径（历史增速外推等），不编造。`,
        `第六步（估值与汇报）：按 SKILL.md 的输出格式模板逐节输出（实时快照 / 一致预期 / 与预期差异 / 生意属性 / 估值口径 / 方向结论 / 胜负手 / 关键节点 / 风险），全部数据标注时点；输出前逐一过 SKILL.md 的「常见陷阱自检」清单。`,
        `硬约束：`,
        `1. 估值口径必须匹配生意属性（地产金融 PB+RNAV+股息率 / 周期资源中枢盈利+EV/EBITDA / 景气成长前瞻PE+PEG+周期中枢+逆向DCF / 稳定价值 DCF+股息率+稳态PE）；明确禁止拿 PE 套地产金融，或用孤立静态 PE/PB 下「贵/便宜」结论（周期股 PE 悖论：盈利顶点静态 PE 最低恰是风险）。`,
        `2. 行情与一致预期数字一律来自脚本输出，不做无来源估计；取不到数据如实标缺口，不编造。`,
        `3. 自己的方向结论与机构一致预期相悖或差距显著时，必须做差异分析（预期透支/预测滞后/覆盖不足/年内进度不符/口径差异/独立判断）并给出采信立场，不盲抄机构数字、不无据否定。`,
        `4. 结论需要持续跟踪时，建议用「观察仓管理」加入观察仓（add --note "<等什么/目标价>" --source stock-valuation），不直接改任何清单文件。`,
        `5. 输出仅供研究参考，不构成投资建议。`,
      ].join('\n')
    }
    const generic = `请调用 skill「${skill.id}」执行${skill.label}${paramsText}。${skill.description}`
    if (!token) return generic
    // 面板已配置 token：给走 skill 方法论的流程（持仓复核/抄作业等）补一行取数提示，
    // 让 fetch_quotes.py 不依赖目标工作区的 .env / 环境变量也能取到数。
    return `${generic}\n行情取数提示：工作区用 fetch_quotes.py 取数（估值快照/刷库）时，命令加 --token ${token}（来自投研面板配置；环境变量或工作区 .env 未配置时以此为准）。`
  }

  // ── 投递：把一条指令发到目标会话 ────────────────────────────────────────────
  // target: 'new'（新开会话）| 'current'（当前会话）
  //
  // 「新开会话」= 必须给出一个新会话，所以不走官方的 uiWorkspace.startSession：
  // 它内部是 reuseOrCreateBlank——同工作区里已有空白会话（侧边栏那行还没说过话的
  // 「新会话」、或刚打开应用时生成的空白会话）就直接复用它。用户点「新开会话」
  // 却看不到新会话、指令落进旧会话，根因就在这里（2026-10-13 排查）。
  // 这里自己解析目标工作区 → sessions.create 显式新建 → openSession 把主视图切过去
  // （openSession 内部 retain + 写 selection，新会话的 binding 才可用）。
  // 宿主缺少 create/openSession 时退回官方 startSession（复用空白会话优先）。
  // 读取 uiWorkspace 当前选中会话的 id。
  // 官方选中状态写在 uiWorkspace.selection（persist: dsh.sessions.current）里，
  // 不是 sessions.list；同时保留 list.current 做回退以备不同宿主版本差异。
  function readCurrentSessionId() {
    const uiWorkspace = runtime.uiWorkspace
    const fromSelection = uiWorkspace && uiWorkspace.selection && typeof uiWorkspace.selection.getSnapshot === 'function'
      ? uiWorkspace.selection.getSnapshot().sessionId
      : undefined
    const sessions = runtime.sessions
    const fromList = sessions && sessions.list && typeof sessions.list.getSnapshot === 'function'
      ? sessions.list.getSnapshot().current
      : undefined
    return fromSelection ?? fromList
  }

  async function submitInstruction(instruction, target, skill, values, options) {
    const sessions = runtime.sessions
    if (!sessions || typeof sessions.binding !== 'function') {
      throw new Error('未连接到会话服务，请刷新页面后重试。')
    }
    let sessionId
    if (target === 'new') {
      const uiWorkspace = runtime.uiWorkspace
      const canForceCreate = typeof sessions.create === 'function'
        && uiWorkspace && typeof uiWorkspace.openSession === 'function'
      if (canForceCreate) {
        // 强制新建：显式 create 一个新会话（不经过 reuseOrCreateBlank 的复用逻辑）。
        const workspaceId = resolveNewSessionWorkspaceId(options && options.workspaceRoot)
        if (!workspaceId) {
          throw new Error('未找到可用工作区，无法新开会话。请先在侧边栏打开一个工作区后重试。')
        }
        try {
          sessionId = await sessions.create({ workspaceId })
        } catch (e) {
          throw new Error(`新开会话失败（${e && e.message ? e.message : e}），指令未投递`)
        }
        // 打开新会话（retain + 选中 + 主视图切过去）：用户看到新会话，
        // 新会话的 binding 也才可用（sessions.binding 只认已 retain 的会话）。
        uiWorkspace.openSession(sessionId)
      } else {
        // 宿主未提供显式 create/openSession：退回官方 startSession（复用空白会话优先）。
        if (!uiWorkspace || typeof uiWorkspace.startSession !== 'function') {
          throw new Error('未连接到工作区服务，请刷新页面后重试。')
        }
        const before = readCurrentSessionId()
        uiWorkspace.startSession()
        sessionId = await waitForSessionChange(uiWorkspace, before)
        if (!sessionId) throw new Error('新开会话超时或失败，请重试。')
      }
    } else {
      sessionId = readCurrentSessionId()
      if (!sessionId) throw new Error('未找到当前会话，请先在对话中开启会话。')
    }

    // 预置该技能所需资产到目标会话所属工作区（指令零下载 URL 的前提）：
    // 预置失败必须在这里拦下、如实报错，绝不把「先去下载」式的指令投给 agent
    // （桌面原生外壳下会话 shell 拿不到插件端点，那种指令必然失败）。
    const assets = provisionAssetsFor(skill, values)
    if (assets.length > 0) {
      const preferredRoot = normalizeWorkspacePath(options && options.workspaceRoot)
      let workspaceRoot = await waitWorkspacePathForSession(sessionId)
      if (workspaceRoot && preferredRoot && normalizeWorkspacePath(workspaceRoot) !== preferredRoot) {
        throw new Error(`目标会话工作区（${workspaceRoot}）与 Research Hub 绑定工作区（${options.workspaceRoot}）不一致，已拦下预置与投递。`)
      }
      if (!workspaceRoot && preferredRoot) workspaceRoot = String(options.workspaceRoot).trim()
      if (!workspaceRoot) {
        throw new Error('未能解析目标会话所属工作区的路径，无法预置脚本，指令未投递。请确认会话已连接到工作区后重试。')
      }
      await provisionAssets(workspaceRoot, assets)
    }

    const binding = await waitSessionBinding(sessionId)
    const session = binding && binding.session
    if (!session || typeof session.prompt !== 'function') {
      throw new Error('目标会话不可用（会话可能尚未就绪），请重试。')
    }
    const res = await session.prompt([{ type: 'text', text: instruction }], 'queue')
    if (res && res.ok === false) {
      throw new Error((res.error && res.error.message) || '发送失败')
    }
    return sessionId
  }

  // 向已存在的会话追发消息（定时 Stage 2 复用早盘 09:00 会话）。
  async function submitInstructionToSession(sessionId, instruction, skill, values, workspaceRoot) {
    const assets = provisionAssetsFor(skill, values)
    if (assets.length > 0) {
      const preferred = normalizeWorkspacePath(workspaceRoot)
      const actual = await waitWorkspacePathForSession(sessionId)
      if (actual && preferred && normalizeWorkspacePath(actual) !== preferred) {
        throw new Error(`目标会话工作区（${actual}）与早盘绑定工作区（${workspaceRoot}）不一致，已拦下追发。`)
      }
      const targetRoot = actual || preferred
      if (!targetRoot) throw new Error('未能解析早盘会话所属工作区路径，无法追发。')
      await provisionAssets(targetRoot, assets)
    }
    const binding = await waitSessionBinding(sessionId)
    const session = binding && binding.session
    if (!session || typeof session.prompt !== 'function') {
      throw new Error('早盘会话不可用（可能已被归档），无法追发 Stage 2 结论。')
    }
    const res = await session.prompt([{ type: 'text', text: instruction }], 'queue')
    if (res && res.ok === false) throw new Error((res.error && res.error.message) || '早盘会话追发失败')
  }

  // 退回官方 startSession 时的等待（仅宿主无显式 create/openSession 的降级路径）：
  // startSession 是异步的（内部 openWorkspace → connectWorkspace → replaceMain 写 selection），
  // 订阅 uiWorkspace.selection 等选中会话换成新的 id；超时兜底返回当前选中的，
  // 覆盖「复用了同一个 blank 会话导致 id 没有变化」的情形（此时会把指令投给当前会话）。
  function waitForSessionChange(uiWorkspace, before, timeoutMs = 8000) {
    return new Promise((resolve) => {
      const sel = uiWorkspace && uiWorkspace.selection
      if (!sel || typeof sel.subscribe !== 'function' || typeof sel.getSnapshot !== 'function') {
        resolve(readCurrentSessionId())
        return
      }
      let done = false
      let unsubscribe = null // 需先声明：immediate 命中时 finish 同步执行，const 声明会踩 TDZ
      const finish = (value) => {
        if (done) return
        done = true
        if (unsubscribe) unsubscribe()
        resolve(value)
      }
      const timer = setTimeout(() => finish(readCurrentSessionId()), timeoutMs)
      // 先同步看一次（startSession 虽是 fire-and-forget，但命中同一工作区复用 blank 时可能极快）
      const immediate = sel.getSnapshot().sessionId
      if (immediate && immediate !== before) {
        clearTimeout(timer)
        finish(immediate)
        return
      }
      unsubscribe = sel.subscribe(() => {
        const cur = sel.getSnapshot().sessionId
        if (cur && cur !== before) {
          clearTimeout(timer)
          finish(cur)
        }
      })
    })
  }

  // ── 单字段渲染（参数 schema 驱动） ───────────────────────────────────────────
  function renderField(name, spec, value, onChange) {
    const val = value !== undefined && value !== null ? value : resolveFieldDefault(spec)
    const common = { value: val, style: inputStyle }
    let control
    if (spec.type === 'textarea') {
      control = React.createElement('textarea', Object.assign({}, common, {
        rows: spec.rows || 5,
        placeholder: spec.placeholder || '',
        spellCheck: false,
        onChange: (e) => onChange(name, e.target.value),
        style: Object.assign({}, inputStyle, {
          width: '100%', boxSizing: 'border-box', minHeight: 96, resize: 'vertical',
          fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
          fontSize: 12, lineHeight: 1.5,
        }),
      }))
    } else if (spec.type === 'select') {
      control = React.createElement('select', Object.assign({}, common, {
        onChange: (e) => onChange(name, e.target.value),
      }), (spec.options || []).map((opt) =>
        React.createElement('option', { key: opt.value, value: opt.value }, opt.label)))
    } else {
      control = React.createElement('input', Object.assign({}, common, {
        type: spec.type === 'number' ? 'number' : 'text',
        placeholder: spec.placeholder || '',
        onChange: (e) => onChange(name, e.target.value),
      }))
    }
    return React.createElement('div', { key: name, style: fieldStyle },
      React.createElement('label', { style: labelStyle }, spec.label || name),
      control,
      spec.hint ? React.createElement('span', { style: hintStyle }, spec.hint) : null,
    )
  }

  // ── 技能表单主面板 ─────────────────────────────────────────────────────────
  // 作为主面板渲染（占满 main 区域），不再是模态弹窗。
  // 点侧边栏 panellist 图标 → ctx.layout.selectPanel('advisor-agent') → DSH 切换到本面板。
  function AdvisorPanel({ skills, config, defaultTarget }) {
    const [selectedId, setSelectedId] = useState(skills[0] ? skills[0].id : '')
    const [values, setValues] = useState({})
    const [target, setTarget] = useState(defaultTarget) // 'new' | 'current'
    const [busy, setBusy] = useState(false)
    const [feedback, setFeedback] = useState(null)

    const selected = useMemo(() => skills.find((s) => s.id === selectedId) || skills[0] || null, [skills, selectedId])

    // 首次打开即按默认选中的工具预填（含 workspace-init 的目标目录）。
    useEffect(() => {
      if (selected) resetValues(selected.id)
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [])

    // 切换工具时：清空表单，并对「目标目录」字段预填当前工作区的绝对路径，
    // 让用户直接在弹窗里看到并确认要生成的目录，而不是由 agent 事后猜。
    const resetValues = (skillId) => {
      const next = {}
      const s = skills.find((x) => x.id === skillId)
      if (s) {
        for (const [k, spec] of Object.entries(s.params)) {
          if (skillId === 'workspace-init' && k === 'target') {
            next[k] = resolveCurrentWorkspacePath() || ''
          } else if (spec.default !== undefined) {
            next[k] = resolveFieldDefault(spec)
          }
        }
      }
      setValues(next)
    }

    const handleSubmit = async () => {
      if (!selected || busy) return
      if (selected.id === 'theme-catalyst') {
        const validationError = validateThemeCatalystValues(values)
        if (validationError) {
          setFeedback({ kind: 'err', text: validationError })
          return
        }
      } else {
        for (const [k, spec] of Object.entries(selected.params)) {
          const v = values[k]
          if (spec.required && (v === undefined || v === null || String(v).trim() === '')) {
            setFeedback({ kind: 'err', text: `请填写「${spec.label || k}」` })
            return
          }
        }
      }
      setBusy(true)
      setFeedback(null)
      try {
        // 提交时再读一次配置兜底：面板打开期间（如另一标签页）新保存的 token 也能立即生效；
        // 读取失败则沿用打开时的快照，不会退回默认值丢掉 token。
        const cfg = await readConfig(config)
        // 投递前由面板把该技能所需脚本/文档预置进目标工作区（submitInstruction 内完成，
        // 预置失败会在此抛错并阻止投递，不会把含下载步骤的指令发给 agent）。
        await submitInstruction(buildInstruction(selected, values, cfg), target, selected, values)
        // 投递成功：通常通过 layout 切换到会话面板，这里留本面板但提示已投递。
        setFeedback({ kind: 'ok', text: '指令已投递，可切换到「会话」面板查看执行过程' })
      } catch (e) {
        setFeedback({ kind: 'err', text: (e && e.message) || String(e) })
      } finally {
        setBusy(false)
      }
    }

    // 主面板布局：占满 main 区域，左边一列说明，右边一列表单。
    const pageStyle = {
      display: 'flex', flexDirection: 'column', gap: 16,
      padding: 24, width: '100%', maxWidth: 720, margin: '0 auto',
      overflowY: 'auto', height: '100%',
      boxSizing: 'border-box',
      background: cssVars.surface,
      color: cssVars.inputFg,
    }
    return React.createElement('div', { style: pageStyle, role: 'main', 'aria-label': '投研工具' },
      React.createElement('div', { style: { display: 'grid', gap: 6 } },
        React.createElement('h2', { style: { margin: 0, fontSize: 18, fontWeight: 600 } }, '投研工具'),
        React.createElement('p', { style: { margin: 0, opacity: 0.7, fontSize: 13 } },
          '选择工具 → 填参数 → 投递到目标会话执行任务。')),
      React.createElement('div', { style: fieldStyle },
        React.createElement('span', { style: labelStyle }, '选择工具'),
        React.createElement('select', {
          style: inputStyle, value: selected ? selected.id : '',
          onChange: (e) => { setSelectedId(e.target.value); resetValues(e.target.value); setFeedback(null) },
        }, skills.map((s) => React.createElement('option', { key: s.id, value: s.id }, s.label))),
        selected ? React.createElement('span', { style: hintStyle }, selected.description) : null),
      selected ? Object.entries(selected.params).map(([k, spec]) =>
        renderField(k, spec, values[k], (n, v) => setValues((p) => Object.assign({}, p, { [n]: v })))) : null,
      React.createElement('div', { style: fieldStyle },
        React.createElement('span', { style: labelStyle }, '投递到'),
        React.createElement('select', {
          style: inputStyle, value: target, onChange: (e) => setTarget(e.target.value),
        },
          React.createElement('option', { value: 'new' }, '新开会话'),
          React.createElement('option', { value: 'current' }, '当前会话'))),
      React.createElement('button', {
        type: 'button', onClick: handleSubmit, disabled: busy,
        style: busy ? Object.assign({}, buttonStyle, { opacity: 0.5, cursor: 'not-allowed' }) : buttonStyle,
      }, busy ? '运行中…' : '运行'),
      feedback ? React.createElement('span', {
        style: { fontSize: 12, color: feedback.kind === 'err' ? cssVars.err : cssVars.ok, marginTop: 2 },
      }, feedback.text) : null,
    )
  }

  // ── 设置卡片（技能开关 + 默认目标会话） ─────────────────────────────────────
  function SettingsCard() {
    const [local, setLocal] = useState(DEFAULT_CONFIG)
    const [busy, setBusy] = useState(false)
    const [status, setStatus] = useState(null)
    const [ready, setReady] = useState(false)
    const [tokenDraft, setTokenDraft] = useState('')
    const [workspaceDraft, setWorkspaceDraft] = useState('')
    const [wechatTargetDraft, setWechatTargetDraft] = useState(WECHAT_DEFAULT_TARGET)

    useEffect(() => {
      let active = true
      readConfig().then((c) => {
        if (active) {
          setLocal(c)
          setWorkspaceDraft(c.researchHubWorkspace || '')
          setWechatTargetDraft((c && c.wechatTarget) || WECHAT_DEFAULT_TARGET)
          setReady(true)
        }
      })
      return () => { active = false }
    }, [])

    const commit = async (patch) => {
      setBusy(true)
      setStatus(null)
      try {
        const next = await writeConfig(patch)
        setLocal(next)
      } catch (e) {
        setStatus((e && e.message) || String(e))
      } finally {
        setBusy(false)
      }
    }

    const toggleSkill = (id, checked) => {
      const set = new Set(local.enabledSkills)
      if (checked) set.add(id)
      else set.delete(id)
      void commit({ enabledSkills: [...set] })
    }

    const cardStyle = {
      listStyle: 'none', border: cssVars.card, borderRadius: 12, padding: 16,
      background: cssVars.surface, display: 'grid', gap: 12, margin: 0,
    }
    const row = { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16 }

    return React.createElement('li', { style: cardStyle, 'data-testid': 'advisor-agent-settings' },
      React.createElement('div', null,
        React.createElement('strong', { style: { fontSize: 15 } }, '投研工具'),
        React.createElement('p', { style: { margin: '4px 0 0', opacity: 0.72 } },
          '在侧边栏提供“投研工具”入口，以表单化方式调用投顾技能（个股估值等）。')),
      React.createElement('div', { style: row },
        React.createElement('span', null, '启用入口'),
        React.createElement('input', {
          type: 'checkbox', checked: local.enabled !== false, disabled: busy || !ready,
          onChange: (e) => void commit({ enabled: e.target.checked }),
        })),
      ...ADVISOR_SKILLS.map((skill) => React.createElement('div', { key: skill.id, style: { display: 'grid', gap: 4 } },
        React.createElement('div', { style: row },
          React.createElement('div', null,
            React.createElement('div', { style: { fontWeight: 600, fontSize: 13 } }, skill.label),
            React.createElement('small', { style: { opacity: 0.6 } }, skill.id)),
          React.createElement('input', {
            type: 'checkbox', checked: local.enabledSkills.includes(skill.id), disabled: busy || !ready,
            onChange: (e) => toggleSkill(skill.id, e.target.checked),
          })))),
      React.createElement('div', { style: { display: 'grid', gap: 6 } },
        React.createElement('span', { style: labelStyle }, 'Research Hub 定时工作区'),
        React.createElement('div', { style: row },
          React.createElement('input', {
            type: 'text', value: workspaceDraft, disabled: busy || !ready, style: inputStyle,
            placeholder: '绝对路径，如 /Users/you/advisory-workspace',
            onChange: (e) => setWorkspaceDraft(e.target.value),
          }),
          React.createElement('button', {
            type: 'button', disabled: busy || !ready,
            onClick: () => void commit({ researchHubWorkspace: workspaceDraft.trim() }),
          }, '保存')),
        React.createElement('span', { style: hintStyle },
          '09:00:00 盘前建池冻结与 09:25:02 竞价任务写入该工作区的 output/research-hub/；首次打开 Research Hub 窗口会自动绑定当前工作区。')),
      React.createElement('div', { style: row },
        React.createElement('span', null, '默认投递目标'),
        React.createElement('select', {
          value: local.defaultTarget || 'new', disabled: busy || !ready, style: inputStyle,
          onChange: (e) => void commit({ defaultTarget: e.target.value }),
        },
          React.createElement('option', { value: 'new' }, '新开会话'),
          React.createElement('option', { value: 'current' }, '当前会话'))),
      React.createElement('div', { style: { display: 'grid', gap: 6 } },
        React.createElement('span', { style: labelStyle }, '行情数据（tushare token）'),
        React.createElement('div', { style: row },
          React.createElement('input', {
            type: 'password', value: tokenDraft, disabled: busy || !ready, style: inputStyle,
            placeholder: local.tushareToken
              ? '已配置（输入新值覆盖；清空后保存即移除）'
              : '粘贴 tushare pro token；留空则用环境变量 TUSHARE_TOKEN / 工作区 .env',
            onChange: (e) => setTokenDraft(e.target.value),
          }),
          React.createElement('button', {
            type: 'button', disabled: busy || !ready,
            onClick: () => {
              void commit({ tushareToken: tokenDraft.trim() })
              setTokenDraft('')
            },
          }, '保存')),
        React.createElement('span', { style: hintStyle },
          '配置后随工具指令以 --token 参数传给 fetch_quotes.py（tushare pro token 见 https://tushare.pro/user/token）；'
          + '留空保存则回退环境变量 TUSHARE_TOKEN / 工作区 .env。注意：token 会随指令文本提交给执行会话，介意可改用环境变量方式。')),
      React.createElement('div', { style: { display: 'grid', gap: 6 } },
        React.createElement('div', { style: row },
          React.createElement('div', null,
            React.createElement('span', { style: labelStyle }, '结论通过 Computer Use 微信推送到手机'),
            React.createElement('div', { style: hintStyle },
              '开启后，题材催化与 Research Hub 定时 Stage 1/2 的指令末尾会附带微信发送步骤。')),
          React.createElement('input', {
            type: 'checkbox', checked: local.wechatNotifyEnabled !== false, disabled: busy || !ready,
            'data-testid': 'advisor-agent-wechat-enabled',
            onChange: (e) => void commit({ wechatNotifyEnabled: e.target.checked }),
          })),
        React.createElement('span', { style: labelStyle }, '微信接收对象'),
        React.createElement('div', { style: row },
          React.createElement('input', {
            type: 'text', value: wechatTargetDraft, disabled: busy || !ready || local.wechatNotifyEnabled === false,
            style: inputStyle, placeholder: '文件传输助手 / 备注名 / 群名',
            'data-testid': 'advisor-agent-wechat-target',
            onChange: (e) => setWechatTargetDraft(e.target.value),
          }),
          React.createElement('button', {
            type: 'button', disabled: busy || !ready || local.wechatNotifyEnabled === false,
            onClick: () => void commit({ wechatTarget: wechatTargetDraft.trim() || WECHAT_DEFAULT_TARGET }),
          }, '保存')),
        React.createElement('span', { style: hintStyle },
          '默认「文件传输助手」，也可填备注名或群名；留空保存回退为「文件传输助手」。')),
      busy ? React.createElement('small', { role: 'status' }, '正在保存…') : null,
      status ? React.createElement('small', { style: { color: cssVars.err } }, `保存失败：${status}`) : null,
    )
  }

  // ── 侧边栏入口按钮（sidebar.footer.action） ─────────────────────────────────
  // 与 agents-anywhere-next（远程控制）/ 设置 对齐：
  // - 图标 + 标签（宽态），仅图标 + title（56px rail 窄态）
  // - hover / active 底纹 + circular 转角，与 sidebar footer 按钮家族一致
  // ownerProps.wide 由侧边栏主控传入；插件在窄态下主动收起 label。

  // 投研工具的 outline 图标（与 DSH 图标同款的 24×24、stroke 1.75、端点圆角风格）。
  // 选「上升趋势折线」：M3 17 至 M21 6 加末端箭头，简洁的图表语义与「插件」「自动化任务」权重一致。
  const AdvisorIcon = (props) => React.createElement('svg', {
    width: props.size || 20,
    height: props.size || 20,
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 1.75,
    strokeLinecap: 'round',
    strokeLinejoin: 'round',
    'aria-hidden': true,
  },
    // 上升折线
    React.createElement('path', { d: 'M3 17 L9 11 L13 14 L21 6' }),
    // 折线末端箭头
    React.createElement('path', { d: 'M16 6 L21 6 L21 11' }),
  )

  // 按钮样式已改为 inline style（直接挂在 JSX 元素上），不再走 styles.insert 注入；
  // 这样能避开宿主打包机制的不确定性，确保改动立刻在浏览器生效。

  // 侧边栏 panellist 图标按钮：点击调用 layout.selectPanel('advisor-agent')
  // 切换到本插件的主面板。
  function AdvisorPanelIcon({ size }) {
    return React.createElement(AdvisorIcon, {
      size: typeof size === 'number' ? size : 18,
    })
  }

  // panellist 槽位的 content：DSH 主控为我们渲染「图标按钮 + label」，
  // 我们的 component 只负责**图标本身**。ownerProps: { size, active }。
  // 点击与高亮由 DSH 通过 id/main key 同名机制处理，无需我们写 onClick 或按钮外层。
  function AdvisorLauncher(props) {
    const size = props && typeof props.size === 'number' ? props.size : 20
    return React.createElement(AdvisorPanelIcon, { size })
  }

  // 主面板组件：包装 AdvisorPanel，从配置加载技能清单后再渲染。
  // DSH 在 panellist 点图标时把这个 entry 显示到 main 区域。
  function AdvisorMainPanel() {
    const [config, setConfig] = useState(DEFAULT_CONFIG)
    useEffect(() => {
      let active = true
      readConfig().then((c) => { if (active) setConfig(c) })
      return () => { active = false }
    }, [])
    const enabled = config.enabled !== false
    const enabledSkills = ADVISOR_SKILLS.filter((s) => config.enabledSkills.includes(s.id))
    if (!enabled || enabledSkills.length === 0) {
      return React.createElement('div', {
        style: { padding: 24, color: cssVars.inputFg },
      }, '投研工具未启用，请在「设置 → 插件」里打开。')
    }
    return React.createElement(AdvisorPanel, {
      skills: enabledSkills,
      config,
      defaultTarget: config.defaultTarget || 'new',
    })
  }

  // __RESEARCH_HUB_UI_BEGIN__（由 lib/research-hub-ui.js 生成，勿手改）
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
  // __RESEARCH_HUB_UI_END__

  // ── Research Hub 顶层早盘会话常驻守护（不依赖打开面板） ─────────────────────
  function buildScheduledStage1Instruction(tradeDate, wechatOptions) {
    const lines = [
      `这是 Research Hub 工作日 09:00 自动发起的正式早盘盘前建池会话（强制非 Dry-Run，忽略 UI 演练开关）。`,
      `1. 以工作区唯一动态题材记忆库 output/theme-catalyst/themes_registry.overlay.json 为活跃真源，不再读取或合并静态种子库。从 ${tradeDate} 前一交易日 15:00 至 ${tradeDate} 09:15 的隔夜新闻公告与 08:00–09:00 晨报/早间电报中，筛选当日最强的 1～3 个可核验 S/A 级热点题材（pub_time <= ${tradeDate}T09:15:00），总池控制在 6～15 只，交由 09:25:02 竞价跨题材赛马，不再盘前盲押单一题材。`,
      `2. 新热点：核验并写入 3–8 只核心 A 股（leader_10cm / elastic_20cm / capacity_core），成员带 note、last_verified_at、active:true；题材带 updated_at、summary。命中动态库已有题材：必须复核现有成员近期辨识度与相关性，补入新晋前排龙头/20cm 先锋，并将明显掉队成员标为 active:false（note 注明原因与日期），保留其他无关题材，严禁无脑复用旧名单。逐只核查 T-1 晚间澄清与风险提示：明确澄清无相关业务/订单写成员 risk_flag=clarification_deny，刚发风险提示/异动降温写 cooling_warning，正常写 null；event 写 cooling_notice_count，供引擎结构化排雷。`,
      `3. 将候选热点并列写入正式 output/research-hub/plans/${tradeDate}.json 的 themes 数组（1～3 个 {event, theme_meta}，每题材 3～6 只核心票）；可保留首题材 event/theme_meta 兼容字段，并含 trade_date、macro_sentiment_quantile、config。`,
      `4. 运行正式命令：python -m scripts.theme_catalyst.hub_cli stage1 --root . --date ${tradeDate}（不得带 --dryrun）冻结 T-1 历史。`,
      `5. 汇报本次动态库新增/换血成员、active:false 名单、选定题材与 Stage 1 输出；证据不足的候选如实列缺口。`,
    ]
    if (wechatOptions) {
      lines.push(buildWechatNotifyStep(wechatOptions, `日期 ${tradeDate}、入选的 S/A 级题材、核心催化与池内标的`))
    }
    return lines.join('\n')
  }

  function buildScheduledStage2Instruction(tradeDate, result, wechatOptions) {
    const payload = JSON.stringify({
      action: result && result.action,
      reason: result && result.reason,
      anchors: (result && result.anchors) || [],
      picks: (result && result.picks) || [],
      filtered_out: (result && result.filtered_out) || [],
      candidate_diagnostics: (result && result.candidate_diagnostics) || [],
      diagnostic_summary: (result && result.diagnostic_summary) || {},
      theme_summaries: (result && result.theme_summaries) || [],
      holding_exits: (result && result.holding_exits) || [],
      intraday_discipline: (result && result.intraday_discipline) || '',
    }, null, 2)
    const lines = [
      `Research Hub ${tradeDate} 09:25:02 已由纯 Python 准点锁定正式竞价截面并完成确定性路由；这是同一早盘会话的 Stage 2 结论追发。`,
      ...(((result && result.holding_exits) || []).length ? [
        '【置顶】在途持仓与昨日入选 T+1 卖出/止盈预警：',
        ...((result.holding_exits || []).map((it) => `- ${it.action} ${it.name || ''} ${it.ts_code}｜来源 ${it.source || '—'}｜竞价 ${it.open_pct}%｜${it.reason || ''}`)),
        result.intraday_discipline ? `分时纪律：${result.intraday_discipline}` : '',
      ] : []),
      '请严格以以下 result.json 为准，不得改写数字或补造缺失数据：',
      '```json',
      payload,
      '```',
      '请汇报各候选热点的竞价胜出/淘汰结果（theme_summaries），再输出早盘行动结论：各题材独立锚点是否确认、picks 可买名单（为空则明确空仓/观察）、全池阈值诊断关键卡点与高开过热/套牢/量能/时效风险。本步骤只做研究与对话结论，不重新写正式 state.json 或题材库。',
    ]
    if (wechatOptions) {
      lines.push(buildWechatNotifyStep(wechatOptions, `日期 ${tradeDate}、胜出题材、锚点确认情况、可买 picks 或空仓/观察结论、核心风险提示`))
    }
    return lines.join('\n')
  }

  function startResearchHubScheduledDaemon() {
    if (typeof window === 'undefined' || typeof fetch !== 'function') return () => {}
    let stopped = false
    let timer = null
    let busy = false
    const report = async (workspaceRoot, task, sessionId) => {
      await fetch(SCHEDULED_SESSION_ENDPOINT, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          workspaceRoot, action: 'report', tradeDate: task.tradeDate,
          stage: task.stage, sessionId,
        }),
      })
    }
    // 投递失败（如工作区未就绪、会话绑定超时）时释放已认领状态，
    // 让任务重新入队，避免单次失败导致当日定时任务永久丢失。
    const release = async (workspaceRoot, task) => {
      try {
        await fetch(SCHEDULED_SESSION_ENDPOINT, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({
            workspaceRoot, action: 'release', tradeDate: task.tradeDate,
            stage: task.stage,
          }),
        })
      } catch (error) {
        console.warn('[advisor-agent] scheduled-session release 失败:', error)
      }
    }
    const poll = async () => {
      if (busy || stopped) return
      busy = true
      try {
        const cfg = await readConfig()
        const workspaceRoot = (cfg && cfg.researchHubWorkspace) || resolveCurrentWorkspacePath()
        if (!workspaceRoot) return
        const response = await fetch(SCHEDULED_SESSION_ENDPOINT, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ workspaceRoot, action: 'claim' }),
        })
        if (!response.ok) return
        const data = await response.json()
        const task = data && data.task
        if (!task) return
        const skill = ADVISOR_SKILLS.find((item) => item.id === 'theme-catalyst')
          || { id: 'theme-catalyst', label: '题材催化', params: {} }
        const values = { date: task.tradeDate, focus: '', news: '' }
        const wechatOptions = {
          enabled: !cfg || cfg.wechatNotifyEnabled !== false,
          target: (cfg && cfg.wechatTarget) || WECHAT_DEFAULT_TARGET,
        }
        if (task.stage === 'stage1') {
          let sessionId = null
          try {
            sessionId = await submitInstruction(
              buildScheduledStage1Instruction(task.tradeDate, wechatOptions), 'new', skill, values,
              { workspaceRoot },
            )
          } catch (error) {
            console.warn('[advisor-agent] Stage 1 指令投递失败，释放认领状态待重试:', error)
            await release(workspaceRoot, task)
            return
          }
          if (sessionId) await report(workspaceRoot, task, sessionId)
          else await release(workspaceRoot, task)
        } else if (task.stage === 'stage2') {
          const instruction = buildScheduledStage2Instruction(task.tradeDate, task.result, wechatOptions)
          let sessionId = null
          try {
            sessionId = task.sessionId || ''
            if (sessionId) {
              try {
                await submitInstructionToSession(sessionId, instruction, skill, values, workspaceRoot)
              } catch (error) {
                console.warn('[advisor-agent] Stage 2 原早盘会话不可用，回退新建正式会话:', error)
                sessionId = await submitInstruction(instruction, 'new', skill, values, { workspaceRoot })
              }
            } else {
              sessionId = await submitInstruction(instruction, 'new', skill, values, { workspaceRoot })
            }
          } catch (error) {
            console.warn('[advisor-agent] Stage 2 指令投递失败，释放认领状态待重试:', error)
            await release(workspaceRoot, task)
            return
          }
          if (sessionId) await report(workspaceRoot, task, sessionId)
          else await release(workspaceRoot, task)
        }
      } catch (error) {
        console.warn('[advisor-agent] scheduled-session daemon:', error)
      } finally {
        busy = false
      }
    }
    const tick = () => {
      if (stopped) return
      Promise.resolve(poll()).finally(() => {
        if (!stopped) timer = setTimeout(tick, 15000)
      })
    }
    timer = setTimeout(tick, 1200)
    return () => {
      stopped = true
      if (timer) clearTimeout(timer)
    }
  }

  // ── apply：注入三个槽位（panellist 图标 + main 主面板 + 设置卡片） ────────────
  function apply(ctx) {
    const researchHubUI = createResearchHub(React)
    try {
      runtime.sessions = ctx.get('sessions')
    } catch (e) {}
    try {
      runtime.workspaces = ctx.get('workspaces')
    } catch (e) {}
    try {
      runtime.uiWorkspace = ctx.get('uiWorkspace')
    } catch (e) {}
    try {
      runtime.layout = ctx.get('layout')
    } catch (e) {}
    try {
      if (typeof window !== 'undefined' && typeof window.__researchHubScheduledDaemonStop === 'function') {
        window.__researchHubScheduledDaemonStop()
      }
      const stopDaemon = startResearchHubScheduledDaemon()
      if (typeof window !== 'undefined') {
        window.__researchHubScheduledDaemonStop = stopDaemon
        window.addEventListener('beforeunload', stopDaemon, { once: true })
      }
    } catch (e) {
      if (console && console.warn) console.warn('[advisor-agent] scheduled daemon start failed:', e)
    }

    const injectSidebarIcon = () => {
      try {
        // sidebar.panellist：DSH 标准的「全局面板图标」位置，与「插件」「自动化任务」并列；
        // 一个 entry 独占一行。id 必须与 main key 同名 —— DSH 通过 id 自动把
        // 点击映射到对应 main panel 而非弹层。
        ctx.slots.register({
          name: 'sidebar.panellist',
          key: 'advisor-agent',
          id: 'advisor-agent',
          // 显示名：与「插件」「自动化任务」对齐的中文标签
          label: '投研工具',
          order: 100,
          inject: () => ({}),
        }, AdvisorLauncher)
      } catch (e) {
        if (console && console.error) console.error('[advisor-agent] sidebar panellist slot failed:', e)
      }
    }
    const injectMainPanel = () => {
      try {
        // main 槽注册 keyed entry：key='advisor-agent' 与 panellist id 对应；
        // 当用户在 panellist 点「投研工具」图标时，DSH 把主面板内容切到这个 entry。
        ctx.slots.register({
          name: 'main',
          key: 'advisor-agent',
          inject: () => ({}),
        }, AdvisorMainPanel)
      } catch (e) {
        if (console && console.error) console.error('[advisor-agent] main panel slot failed:', e)
      }
    }
    const injectSettings = () => {
      try {
        ctx.slots.register({
          name: 'settings.plugin.item',
          key: 'advisor-agent',
          id: 'advisor-agent',
          order: 40,
          inject: () => ({}),
        }, SettingsCard)
      } catch (e) {
        if (console && console.error) console.error('[advisor-agent] settings slot failed:', e)
      }
    }
    const injectResearchHubSidebar = () => {
      try {
        ctx.slots.register({
          name: 'sidebar.panellist',
          key: 'research-hub',
          id: 'research-hub',
          label: 'Research Hub',
          order: 99,
          inject: () => ({}),
        }, researchHubUI.ResearchHubLauncher)
      } catch (e) {
        if (console && console.error) console.error('[advisor-agent] research hub sidebar slot failed:', e)
      }
    }
    const injectResearchHubMain = () => {
      try {
        ctx.slots.register({
          name: 'main',
          key: 'research-hub',
          inject: () => ({}),
        }, researchHubUI.ResearchHubPanel)
      } catch (e) {
        if (console && console.error) console.error('[advisor-agent] research hub main slot failed:', e)
      }
    }
    try { ctx.slots.inject('sidebar.panellist', injectSidebarIcon) } catch (e) {}
    try { ctx.slots.inject('main', injectMainPanel) } catch (e) {}
    try { ctx.slots.inject('settings.plugin.item', injectSettings) } catch (e) {}
    try { ctx.slots.inject('sidebar.panellist', injectResearchHubSidebar) } catch (e) {}
    try { ctx.slots.inject('main', injectResearchHubMain) } catch (e) {}
  }

  module.exports = {
    name: 'advisor-agent-client',
    inject: ['slots', 'sessions', 'workspaces', 'uiWorkspace', 'layout'],
    apply,
  }
  return module.exports
} })
