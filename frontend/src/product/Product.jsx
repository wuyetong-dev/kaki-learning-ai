import React, { useState, useEffect, useRef, useCallback, useContext, createContext } from 'react';
import {
  ArrowRight,
  ArrowUpRight,
  ArrowDownRight,
  CalendarDays,
  Download,
  PanelLeft,
  ChevronDown,
  ChevronRight,
  LayoutDashboard,
  ChartNoAxesCombined,
  Users,
  UserRoundPlus,
  Route,
  MonitorPlay,
  BookOpen,
  Activity,
  Check,
  Repeat2,
  Info,
  Layers,
  Volume2,
  TriangleAlert,
  NotebookPen,
  Smartphone,
  X,
  RotateCcw,
  SlidersHorizontal,
  LogOut,
  RefreshCw,
  UserCog,
  MessagesSquare,
  BookOpenCheck,
  LibraryBig,
  Wallet,
} from 'lucide-react';
import {
  sources,
  devices,
  colors,
  issues,
  steps,
  group,
  num,
  ratio,
  pct,
  change,
  signed,
  shift,
  span,
  dateText,
} from './analytics';
import { Trend, Shares } from './plots';
import { dashboard, request, saveIssue } from './client';
import Operations from './Operations';
import Catalog from './Catalog';
import Usage from './Usage';
import './product.css';

const management = {
  accounts: ['账号管理', UserCog],
  feedback: ['学生反馈', MessagesSquare],
  review: ['教学抽查', BookOpenCheck],
  catalog: ['课程与公共资料', LibraryBig],
  usage: ['用量与成本', Wallet],
};
const pages = {
  overview: ['产品总览', LayoutDashboard],
  traffic: ['流量分析', ChartNoAxesCombined],
  path: ['使用路径', Route],
  retention: ['留存分析', Repeat2],
  features: ['功能使用', Layers],
  quality: ['体验质量', Activity],
  improve: ['改进跟踪', NotebookPen],
  ...management,
};
const metrics = [
  ['people', '访问人数', Users, '期内至少访问一次的独立访客，每位访客只计一次。'],
  ['fresh', '新增访客', UserRoundPlus, '在所选时段内首次访问产品的独立访客。'],
  ['plays', '开课人数', MonitorPlay, '在所选时段内至少有一次课堂实际开播的独立访客。'],
  ['d7', '第 7 天回访率', Repeat2, '首次访问满 7 天、且在第 7 天当天再次访问的人数占比。按回访日期统计。'],
];
const ctx = createContext(null);
const usePanel = () => useContext(ctx);
const current = () => (Object.hasOwn(pages, location.hash.slice(1)) ? location.hash.slice(1) : 'overview');
const empty = { device: -1, source: -1, size: 30 };
const dimensions = { source: sources, device: devices };
const segment = (f) => [devices[f.device] || '全部设备', sources[f.source] || '全部来源'].join(' · ');
const tracking = ['待排查', '验证中', '已复盘'];
const sec = (n) => (n === null ? '—' : n.toFixed(2) + ' 秒');

function Nav({ open, close }) {
  const { page, go, modal } = usePanel();
  const groups = [
    ['', ['overview']],
    ['日常管理', Object.keys(management)],
    ['用户行为', ['traffic', 'path', 'retention', 'features']],
    ['产品优化', ['quality', 'improve']],
  ];
  return (
    <>
      {open && <button aria-label="收起导航" className="scrim" onClick={close} />}
      <aside className={open ? 'nav open' : 'nav'}>
        <button className="brand" onClick={() => go('overview')} aria-label="返回总览">
          <div className="logo">
            <i />
            柿子智学
          </div>
        </button>
        <nav aria-label="主导航">
          {groups.map(([label, items]) => (
            <div key={label} className="group">
              {label && <h4>{label}</h4>}
              {items.map((key) => {
                const [name, Icon] = pages[key];
                return (
                  <button
                    className="navItem"
                    key={key}
                    onClick={() => go(key)}
                    aria-current={page === key ? 'page' : undefined}
                    title={name}
                  >
                    <Icon />
                    <span>{name}</span>
                  </button>
                );
              })}
            </div>
          ))}
        </nav>
        <footer>
          <button onClick={() => modal('guide')} className="navItem">
            <BookOpen />
            <span>指标与数据来源</span>
          </button>
        </footer>
      </aside>
    </>
  );
}
function Selector({ name }) {
  const { filter, set } = usePanel();
  const Icon = name === 'device' ? Smartphone : SlidersHorizontal;
  const label = name === 'device' ? '设备' : '来源';
  return (
    <label className="selector">
      <Icon size={15} />
      <select
        value={filter[name]}
        aria-label={label}
        onChange={(e) => set({ [name]: Number(e.target.value) })}
      >
        <option value="-1">全部{label}</option>
        {dimensions[name].map((s, i) => (
          <option key={s} value={i}>
            {s}
          </option>
        ))}
      </select>
      <ChevronDown size={14} />
    </label>
  );
}
function Header({ toggle }) {
  const { page, filter, set, modal, now, asOf, reload, logout, loading } = usePanel();
  const stats = !Object.hasOwn(management, page);
  return (
    <>
      <header>
        <button className="smallIcon" onClick={toggle} aria-label="切换导航">
          <PanelLeft size={19} />
        </button>
        <div className="crumb">
          产品管理端
          <ChevronRight size={14} />
          <b>{pages[page][0]}</b>
        </div>
        <div className="spacer" />
        <button
          className="refresh"
          title="刷新数据"
          aria-label="刷新数据"
          disabled={loading}
          onClick={reload}
        >
          <RefreshCw size={15} />
          <span>{loading ? '正在更新' : stats ? asOf.slice(11, 16) + ' 更新' : '刷新'}</span>
        </button>
        {stats && <>
        <button className="help" onClick={() => modal('guide')}>
          <Info size={16} />
          指标口径
        </button>
        <button className="btn export" onClick={() => modal('export')}>
          <Download size={16} />
          导出数据
        </button>
        </>}
        <button aria-label="退出管理端" title="退出管理端" className="smallIcon" onClick={logout}>
          <LogOut size={16} />
        </button>
      </header>
      <div className="heading">
        <div>
          <h1>{pages[page][0]}</h1>
          {stats && <small className="dates">
            <CalendarDays size={14} />
            {now.start.replaceAll('-', '.')} — {now.end.replaceAll('-', '.')}
          </small>}
        </div>
        {stats && <div className="filters">
          {(filter.device >= 0 || filter.source >= 0) && (
            <button
              className="clear"
              title="清除筛选"
              aria-label="清除筛选"
              onClick={() => set({ device: -1, source: -1 })}
            >
              <RotateCcw size={15} />
            </button>
          )}
          <Selector name="device" />
          <Selector name="source" />
          <div className="switch">
            {[7, 30, 90].map((n) => (
              <button key={n} aria-pressed={filter.size === n} onClick={() => set({ size: n })}>
                近 {n} 天
              </button>
            ))}
          </div>
        </div>}
      </div>
    </>
  );
}
function Delta({ now, prev, rate = false, reverse = false }) {
  const { comparable } = usePanel();
  const n = comparable ? change(now, prev, rate) : null;
  if (n === null || Math.abs(n) < 0.05) return <span className="muted">{n === null ? '—' : '持平'}</span>;
  const Icon = n > 0 ? ArrowUpRight : ArrowDownRight;
  return (
    <span className={'delta ' + (n > 0 !== reverse ? 'up' : 'down')}>
      <Icon size={15} />
      {Math.abs(n).toFixed(1)}
      {rate ? ' 个百分点' : '%'}
    </span>
  );
}
function Metrics({ metric, pick }) {
  const { now, prev, comparable, retentionComparable } = usePanel();
  const captions = {
    people: '访问 ' + num(now.visits) + ' 次',
    fresh: '新增占比 ' + pct(ratio(now.fresh, now.people)),
    plays: '开课率 ' + pct(now.open),
    d7: '回访 ' + num(now.back) + ' 人',
  };
  return (
    <section className="metrics">
      {metrics.map(([key, title, Icon, tip], i) => (
        <button
          key={key}
          className="kpi panel"
          title={tip}
          aria-label={'查看' + title + '趋势'}
          aria-pressed={key === metric}
          onClick={() => pick(key)}
          style={{ '--tone': colors[i] }}
        >
          <span className="klabel">
            <Icon size={17} />
            {title}
          </span>
          <strong>{key === 'd7' ? pct(now[key]) : num(now[key])}</strong>
          <div className="compare">
            {key === 'd7' && !now.eligible ? (
              '暂无满 7 天的访客'
            ) : key === 'd7' ? (
              retentionComparable && prev.d7 != null ? (
                <>
                  较前期 <Delta now={now.d7} prev={prev.d7} rate />
                </>
              ) : (
                captions.d7
              )
            ) : comparable && prev[key] > 0 ? (
              <>
                较前期 <Delta now={now[key]} prev={prev[key]} />
              </>
            ) : (
              captions[key]
            )}
          </div>
          {now.daily.filter((d) => d[key] != null).length > 1 && (
            <Trend small now={now.daily.map((d) => d[key])} color={colors[i]} />
          )}
        </button>
      ))}
    </section>
  );
}
function Titles({ children, action, notes }) {
  return (
    <div className="boxHead">
      <div>
        <h2>{children}</h2>
        {notes && <small>{notes}</small>}
      </div>
      {action}
    </div>
  );
}
function Link({ to, children, act }) {
  const { go } = usePanel();
  return (
    <button className="more" onClick={act || (() => go(to))}>
      {children}
      <ArrowRight size={15} />
    </button>
  );
}
function TimePlot({ metric, history, pick }) {
  const { now, prev, comparable, retentionComparable } = usePanel();
  const [enabled, show] = useState(true);
  const isHistory = metric === 'learners' || metric === 'answers';
  const canCompare = !isHistory && (metric === 'd7' ? retentionComparable : comparable);
  const compare = canCompare && enabled;
  const index = isHistory ? (metric === 'learners' ? 0 : 1) : metrics.findIndex((m) => m[0] === metric);
  const title = isHistory ? (metric === 'learners' ? '学习人数' : '交卷次数') : metrics[index][1];
  const rate = metric === 'd7';
  const daily = isHistory ? history.daily : now.daily;
  const values = daily.map((r) => r[metric]);
  return (
    <section className="panel plotcard">
      <Titles
        action={
          history && (
            <select
              className="metricSelect"
              aria-label="趋势指标"
              value={metric}
              onChange={(e) => pick(e.target.value)}
            >
              {metrics.map(([key, name]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
              <option value="learners">学习人数</option>
              <option value="answers">交卷次数</option>
            </select>
          )
        }
      >
        {rate ? '' : '每日'}
        {title}趋势
      </Titles>
      <div className="legend">
        <span>
          <i style={{ background: colors[index] }} />
          {isHistory ? '全站学习记录' : '本期'} {span(now)}
        </span>
        {compare && (
          <span>
            <i />
            前期 {span(prev)}
          </span>
        )}
        {canCompare && (
          <button className="toggle" role="switch" aria-checked={compare} onClick={() => show(!compare)}>
            <span />
            对比前期
          </button>
        )}
      </div>
      {values.every((v) => v == null) ? (
        <p className="emptyPlot">首访满 7 天后显示回访趋势。</p>
      ) : (
        <Trend
          key={metric}
          now={values}
          prev={compare ? prev.daily.map((r) => r[metric]) : null}
          days={daily.map((r) => r.date)}
          color={colors[index]}
          unit={metric === 'answers' ? '次' : '人'}
          rate={rate}
        />
      )}
    </section>
  );
}
function BySource() {
  const { now, filter, set, go } = usePanel();
  const dim = filter.source === -1 ? 'source' : filter.device === -1 ? 'device' : null;
  return (
    <section className="panel sharecard">
      <Titles action={<Link to="traffic">明细</Link>}>
        {dim === 'device' ? '设备分布' : dim ? '访客来源' : '访问构成'}
      </Titles>
      {dim ? (
        <Shares
          key={dim}
          stats={now}
          dimension={dim}
          select={(i) => {
            set({ [dim]: i });
            go('traffic');
          }}
        />
      ) : (
        <div className="mix">
          <strong>{pct(ratio(now.fresh, now.people))}</strong>为新增访客
          <div className="bar">
            <i style={{ width: (ratio(now.fresh, now.people) ?? 0) + '%' }} />
          </div>
          <div className="spread">
            新增 {num(now.fresh)} 人<span>老访客 {num(now.people - now.fresh)} 人</span>
          </div>
        </div>
      )}
    </section>
  );
}
function Grid({ heads, rows, cls = '' }) {
  return (
    <div className="tablewrap">
      <table className={cls}>
        <thead>
          <tr>
            {heads.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((v, j) => (
                <td key={j}>{v}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function Flow({ full = false }) {
  const { now, prev } = usePanel();
  const f = now.funnel;
  return (
    <section className="panel flow">
      <Titles action={!full ? <Link to="path">查看路径</Link> : <small>期内独立访客</small>}>
        课堂转化漏斗
      </Titles>
      <Grid
        cls="flowtable"
        heads={['使用步骤', '到达人数', ...(full ? ['较前期', '流失人数'] : []), '上一步转化']}
        rows={steps.map((s, i) => [
          s,
          <div className="flowbar">
            <div className="bar">
              <i
                style={{
                  width: (ratio(f[i], f[0]) ?? 0) + '%',
                  background: 'hsl(166 39% ' + (32 + i * 5) + '%)',
                }}
              />
            </div>
            {num(f[i])}
          </div>,
          ...(full ? [<Delta now={f[i]} prev={prev.funnel[i]} />, i ? num(f[i - 1] - f[i]) : '—'] : []),
          i ? pct(ratio(f[i], f[i - 1])) : '—',
        ])}
      />
    </section>
  );
}
function Diagnose({ list = issues, title = '优先排查', all = false }) {
  const { now, prev, modal, comparable, records } = usePanel();
  const hasBaseline = comparable && list.some((i) => now[i.id] != null && prev[i.id] != null);
  const rank = (i) => (hasBaseline ? (change(now[i.id], prev[i.id], true) ?? -Infinity) : i.volume(now));
  const sorted = list.filter((i) => all || i.volume(now) > 0).sort((a, b) => rank(b) - rank(a));
  return (
    <section className="panel">
      <Titles
        action={
          !all ? (
            <Link to="improve">全部建议</Link>
          ) : (
            <small>{hasBaseline ? '按占比升幅排序' : '按涉及人数或次数排序'}</small>
          )
        }
      >
        {title}
      </Titles>
      {!sorted.length && (
        <p className="blank">{now.people ? '本期尚未记录到这四类问题。' : '所选人群暂无访问记录。'}</p>
      )}
      <div className="priorities">
        {sorted.slice(0, all ? 4 : 3).map((item, i) => {
          const Icon = {
            failRate: TriangleAlert,
            planLoss: CalendarDays,
            slow: Volume2,
            unfinished: MonitorPlay,
          }[item.id];
          return (
            <button key={item.id} onClick={() => modal(item.id)}>
              <i className={'signal shade' + i}>
                <Icon size={18} />
              </i>
              <div className="text">
                <b>{item.title}</b>
                <small>
                  {item.base(now) ? (
                    <>
                      {num(item.volume(now))} {item.label} · 占 {pct(now[item.id])}
                    </>
                  ) : (
                    '暂无可分析的操作'
                  )}
                </small>
              </div>
              {all ? (
                <small>{records[item.id] ? tracking[records[item.id].status] : '加跟踪'}</small>
              ) : (
                <Delta now={now[item.id]} prev={prev[item.id]} rate reverse />
              )}
              <ChevronRight size={15} />
            </button>
          );
        })}
      </div>
    </section>
  );
}
function MainBoard({ traffic = false }) {
  const { history, started, now } = usePanel();
  const [chosen, pick] = useState(null);
  const available = !traffic && history;
  const initial = available && started.slice(0, 10) === now.end && history.learners ? 'learners' : 'people';
  const metric = !available && ['learners', 'answers'].includes(chosen) ? 'people' : chosen || initial;
  return (
    <>
      <Metrics metric={metric} pick={pick} />
      <div className="grid">
        <TimePlot metric={metric} history={available} pick={pick} />
        {traffic ? <Hours /> : <BySource />}
      </div>
      {traffic ? (
        <Segments />
      ) : (
        <>
          <div className="grid bottom">
            <Flow />
            <Diagnose />
          </div>
          <History />
        </>
      )}
    </>
  );
}
function History() {
  const { history, filter } = usePanel();
  if (filter.source >= 0 || filter.device >= 0) return null;
  const minutes = Math.floor(history.durationMs / 60000);
  return (
    <section className="panel history">
      <Titles notes="来自原有的播放与交卷记录，包含访问采集开启前的学习。">
        全站学习记录 · 近 {filter.size} 天
      </Titles>
      <Strip
        values={[
          ['有学习时长', num(history.learners) + ' 人', '累计有效学习时间大于零'],
          [
            '累计学习时长',
            minutes ? num(minutes) + ' 分钟' : Math.floor(history.durationMs / 1000) + ' 秒',
            '取自学习活动记录',
          ],
          ['提交练习', num(history.students) + ' 人', '按学习身份去重'],
          ['交卷次数', num(history.answers) + ' 次', '含同一人的多次提交'],
        ]}
      />
    </section>
  );
}
function Hours() {
  const { now } = usePanel();
  const values = now.hours;
  const max = Math.max(...values);
  const high = values.indexOf(max);
  return (
    <section className="panel">
      <Titles>访问时段</Titles>
      <p className="highlight">
        {max ? (
          <>
            高峰在 <b>{high} 时</b>，共 {num(max)} 次访问
          </>
        ) : (
          '所选人群暂无访问'
        )}
      </p>
      <div className="hours">
        {values.map((v, i) => (
          <div
            key={i}
            aria-label={i + ' 时 ' + v + ' 次'}
            title={i + ' 时 ' + v + ' 次'}
            style={{ height: (ratio(v, max) ?? 0) + '%', background: v === max ? colors[1] : colors[0] }}
          >
            {i % 4 === 0 && <small>{i}时</small>}
          </div>
        ))}
      </div>
      <div className="spread foot">
        访问总次数<b>{num(now.visits)}</b>
      </div>
    </section>
  );
}
function Segments({ mode = 'traffic' }) {
  const { now, prev, filter, set } = usePanel();
  const [dim, choose] = useState(mode === 'traffic' ? 'source' : 'device');

  const name = dim === 'source' ? '首次来源' : '设备';
  const heads = {
    traffic: ['访问人数', '较前期', '新增访客', '访问次数', '开课人数', '开课率'],
    path: ['访问人数', '进课堂率', '点击率', '开播成功率', '听完率', '练习提交率'],
    retention: ['首访人数', '首日开课率', '首日听完人数', '第 7 天回访人数', '第 7 天回访率'],
    quality: ['点击上课', '开播失败', '报错率', '首音 P95', '慢首音占比'],
  };
  function values(i) {
    const s = group(now, dim, i),
      p = group(prev, dim, i),
      f = s.funnel;
    if (mode === 'path') return [num(s.people), ...f.slice(1).map((n, k) => pct(ratio(n, f[k])))];
    if (mode === 'quality') return [num(s.clicks), num(s.failed), pct(s.failRate), sec(s.p95), pct(s.slow)];
    if (mode === 'retention') {
      return [
        num(s.eligible),
        pct(ratio(s.firstPlayed, s.eligible)),
        num(s.firstFinished),
        num(s.back),
        pct(s.d7),
      ];
    }
    return [
      num(s.people),
      <Delta now={s.people} prev={p.people} />,
      num(s.fresh),
      num(s.visits),
      num(s.plays),
      pct(s.open),
    ];
  }
  return (
    <section className="panel">
      <Titles
        notes={mode === 'path' ? '每步转化率以到达上一步的人数为分母' : undefined}
        action={
          <div className="switch slim">
            {['source', 'device'].map((d) => (
              <button key={d} aria-pressed={d === dim} onClick={() => choose(d)}>
                {d === 'source' ? '按来源' : '按设备'}
              </button>
            ))}
          </div>
        }
      >
        {
          { traffic: '流量明细', path: '各环节转化率', retention: '首访人群对比', quality: '开课体验对比' }[
            mode
          ]
        }
      </Titles>
      <Grid
        heads={[name, ...heads[mode]]}
        rows={dimensions[dim].flatMap((title, i) => {
          if (filter[dim] >= 0 && filter[dim] !== i) return [];
          return [
            [
              <button className="more" onClick={() => set({ [dim]: filter[dim] === i ? -1 : i })}>
                {title}
                {filter[dim] === i ? <X size={14} /> : <ChevronRight size={14} />}
              </button>,
              ...values(i),
            ],
          ];
        })}
      />
    </section>
  );
}
function Path() {
  const { now, prev } = usePanel();
  const [step, select] = useState(3);
  const hints = [
    '',
    '比较访问来源和首屏入口，观察新访客是否找到课堂。',
    '检查进入课堂后的准备时长与开始按钮可见性。',
    '核对语音合成、播放报错，以及用户主动取消的次数。',
    '检查中途退出后的续听入口，以及不同终端的播放体验。',
    '核对练习展示和提交是否正常，再看输入负担。',
  ];
  const lost = (s, i) => s.funnel[i - 1] - s.funnel[i];
  return (
    <>
      <div className="grid">
        <Flow full />
        <section className="panel investigation">
          <Titles>流失排查</Titles>
          <select value={step} aria-label="排查步骤" onChange={(e) => select(Number(e.target.value))}>
            {steps.slice(1).map((v, i) => (
              <option key={v} value={i + 1}>
                {steps[i]} → {v}
              </option>
            ))}
          </select>
          <div className="big">
            {num(lost(now, step))} <small>人未继续</small>
          </div>
          <div className="inline">
            较前期 <Delta now={lost(now, step)} prev={lost(prev, step)} reverse />
          </div>
          <p>{hints[step]}</p>
          <Link to={['', 'traffic', 'quality', 'quality', 'quality', 'features'][step]}>继续排查</Link>
        </section>
      </div>
      <Segments mode="path" />
    </>
  );
}

function Strip({ values }) {
  return (
    <div className="strip panel">
      {values.map(([title, value, caption]) => (
        <div key={title}>
          <span>{title}</span>
          <strong>{value}</strong>
          <small>{caption}</small>
        </div>
      ))}
    </div>
  );
}
const offsets = [1, 3, 7, 14, 30];
function Retention() {
  const { now, prev } = usePanel();
  const { retentionComparable, started } = usePanel();
  const rows = now.cohorts
    .filter((c) => c.end >= started.slice(0, 10))
    .map((c) => [
      c.start === c.end
        ? dateText(c.end)
        : span({ ...c, start: c.start < started.slice(0, 10) ? started.slice(0, 10) : c.start }),
      num(c.total),
      ...c.rates.map((value) => (
        <span
          title={value === null ? '观察期未满或无样本' : undefined}
          className="heat"
          style={{
            background: value === null ? '#f3f5f4' : 'rgba(31,142,113,' + Math.min(0.75, value / 80) + ')',
          }}
        >
          {pct(value)}
        </span>
      )),
    ]);
  return (
    <>
      <Strip
        values={[
          ['首访人群', rows.length ? num(now.eligible) : '—', span(now, -7) + ' 首次访问'],
          ['第 7 天回访人数', now.eligible ? num(now.back) : '—', '回访日期 ' + span(now)],
          [
            '第 7 天回访率',
            pct(now.d7),
            retentionComparable ? '较前期 ' + signed(change(now.d7, prev.d7, true), true) : '暂无完整前期',
          ],
          ['首日开课率', pct(ratio(now.firstPlayed, now.eligible)), '这批访客首次来访时开课的比例'],
        ]}
      />
      <section className="panel">
        <Titles notes="按首访日期分组，颜色越深表示当日回访率越高。整组观察期未满时显示横线。">
          新访客留存
        </Titles>
        {!rows.length && (
          <p className="blank">
            首批访客满 7 天后开始展示留存，最早可查看日期为 {shift(started.slice(0, 10), 7)}。
          </p>
        )}
        <Grid
          cls="heatmap"
          heads={['首次访问', '人数', ...offsets.map((i) => '第 ' + i + ' 天')]}
          rows={rows}
        />
      </section>
      <Segments mode="retention" />
    </>
  );
}
function Features() {
  const { now, prev, modal } = usePanel();
  const list = now.features;
  const prior = prev.features;
  const [selected, pick] = useState('plan');
  const row = list.find((r) => r.key === selected);
  const { filter } = usePanel();
  return (
    <>
      <section className="panel">
        <Titles notes="选择一项功能，查看用户从开始操作到完成的过程">功能覆盖与完成情况</Titles>
        <Grid
          heads={['功能', '使用人数', '使用次数', '访客覆盖率', '完成人数', '完成率', '完成率变化']}
          rows={list.map((r, i) => [
            <button className="more" aria-pressed={r.key === selected} onClick={() => pick(r.key)}>
              {r.title}
              <ChevronRight size={14} />
            </button>,
            num(r.used),
            num(r.times),
            <div className="flowbar">
              <div className="bar">
                <i style={{ width: (r.penetration ?? 0) + '%' }} />
              </div>
              {pct(r.penetration)}
            </div>,
            num(r.finished),
            pct(r.rate),
            <Delta now={r.rate} prev={prior[i].rate} rate />,
          ])}
        />
      </section>
      <div className="grid bottom">
        <section className="panel">
          <Titles>{row.title} · 使用过程</Titles>
          <div className="pair">
            <div>
              {row.start}
              <strong>{num(row.used)} 人</strong>
            </div>
            <ArrowRight />
            <div>
              {row.end}
              <strong>{num(row.finished)} 人</strong>
            </div>
          </div>
          <div className="spread foot">
            {num(row.used - row.finished)} 人尚未完成
            {selected === 'plan' && <Link act={() => modal('planLoss')}>查看改进建议</Link>}
          </div>
        </section>
        <section className="panel">
          <Titles>各设备完成率</Titles>
          <Grid
            heads={['设备', '使用人数', '完成率']}
            rows={devices.flatMap((device, i) => {
              if (filter.device !== -1 && filter.device !== i) return [];
              const feature = now.byDevice[i].features.find((r) => r.key === selected);
              return [[device, num(feature.used), pct(feature.rate)]];
            })}
          />
        </section>
      </div>
    </>
  );
}
function Quality() {
  const { now, prev, modal } = usePanel();
  const { comparable } = usePanel();
  return (
    <>
      <Strip
        values={[
          ['点击上课', num(now.clicks) + ' 次', '实际开播 ' + num(now.playCount) + ' 次'],
          ['开播报错率', pct(now.failRate), num(now.failed) + ' 次明确报错'],
          ['首音 P95', sec(now.p95), comparable ? '前期 ' + sec(prev.p95) : '暂无完整前期'],
          ['等待超过 5 秒', pct(now.slow), num(now.long) + ' 次慢首音'],
        ]}
      />
      <div className="grid bottom">
        <section className="panel">
          <Titles
            action={<Link act={() => modal('slow')}>排查等待</Link>}
            notes={
              '可计时的 ' +
              num(now.audible) +
              ' 次开播，另有 ' +
              num(now.muted) +
              ' 次静音开播、' +
              num(now.unmeasured) +
              ' 次无法计时'
            }
          >
            首句语音等待
          </Titles>
          <Grid
            cls="waits"
            heads={['等待时长', '开播次数', '占比', '听完率']}
            rows={['1 秒以内', '1 至 3 秒', '3 至 5 秒', '超过 5 秒'].map((label, i) => {
              const { count, finished } = now.waits[i];
              const rate = ratio(count, now.audible);
              return [
                label,
                num(count),
                <div className="flowbar">
                  <div className="bar">
                    <i style={{ width: (rate ?? 0) + '%', background: i === 3 ? colors[1] : colors[0] }} />
                  </div>
                  {pct(rate)}
                </div>,
                pct(ratio(finished, count)),
              ];
            })}
          />
        </section>
        <section className="panel">
          <Titles action={<Link act={() => modal('failRate')}>排查报错</Link>}>未开播的尝试</Titles>
          <Grid
            heads={['状态', '次数', '占点击上课']}
            rows={['语音请求失败', '播放器报错', '未开播且无报错'].map((code, i) => {
              const n = now.failures[i];
              return [code, num(n), pct(ratio(n, now.clicks))];
            })}
          />
        </section>
      </div>
      <section className="panel">
        <Titles notes="从进入课堂算到可开始上课。备课出错会单独记录。">课前准备</Titles>
        <Grid
          heads={['进入尝试', '准备就绪', '备课报错', '耗时 P95']}
          rows={[
            [
              num(now.prepareCount) + ' 次',
              num(now.prepareReady) + ' 次',
              num(now.prepareFailed) + ' 次',
              sec(now.prepareP95),
            ],
          ]}
        />
      </section>
      <Segments mode="quality" />
    </>
  );
}
function guardValue(item, s) {
  if (item.guard === '开课率') return s.open;
  if (item.guard === '听完率') return s.finish;
  return ratio(s.funnel[5], s.funnel[4]);
}
function Review({ item, record, details = false }) {
  const { days, prev, now } = record.review;
  const { firstFullDay } = usePanel();
  if (!days)
    return (
      <p className="blank">
        {record.date <= firstFullDay ? '调整前没有完整的采集日，无法比较。' : '调整当天结束后更新对比。'}
      </p>
    );
  if (!details)
    return (
      <>
        <div className="inline">
          <strong>
            {pct(prev[item.id])} → {pct(now[item.id])}
          </strong>
          <span>{signed(change(now[item.id], prev[item.id], true), true)}</span>
        </div>
        <small>
          {segment(record.filter)} · 前后各 {days} 天
        </small>
      </>
    );
  const value = (s) => pct(s[item.id]) + '（' + num(item.volume(s)) + ' / ' + num(item.base(s)) + '）';
  return (
    <Grid
      heads={[
        '验收指标',
        dateText(shift(record.date, -days)) + ' – ' + dateText(shift(record.date, -1)),
        dateText(record.date) + ' – ' + dateText(shift(record.date, days - 1)),
      ]}
      rows={[
        [item.metric, value(prev), value(now)],
        [item.guard, pct(guardValue(item, prev)), pct(guardValue(item, now))],
      ]}
    />
  );
}
function Improve() {
  const { modal, records } = usePanel();
  return (
    <>
      <div className="grid bottom">
        <Diagnose title="待验证的改进建议" all />
        <section className="panel">
          <Titles>版本复盘</Titles>
          <div className="reviews">
            {issues
              .filter((item) => records[item.id]?.status >= 1)
              .map((item) => {
                const rec = records[item.id];

                return (
                  <button key={item.id} onClick={() => modal(item.id)}>
                    <div className="spread">
                      <b>{item.metric}</b>
                      <small>{dateText(rec.date)} 调整</small>
                    </div>
                    <Review item={item} record={rec} />
                  </button>
                );
              })}
          </div>
          {!Object.values(records).some((r) => r.status >= 1) && <p>在建议中选定调整日期后查看前后变化。</p>}
        </section>
      </div>
      <section className="panel">
        <Titles notes="按加入跟踪时的人群复盘。点击排查事项可更新状态与结论。">团队跟踪记录</Titles>
        {!Object.keys(records).length && (
          <p className="blank">还没有跟踪记录。从改进建议中选择一项，写下要验证的改动。</p>
        )}
        <Grid
          heads={['排查事项', '观察人群', '验收指标', '跟踪状态', '复盘记录']}
          rows={issues
            .filter((item) => records[item.id])
            .map((item) => {
              const rec = records[item.id];
              return [
                <button className="more" onClick={() => modal(item.id)}>
                  {item.title}
                  <ChevronRight size={14} />
                </button>,
                segment(rec.filter),
                item.metric,
                <span className={'state st' + rec.status}>{tracking[rec.status]}</span>,
                <span className="note">{rec.note || '—'}</span>,
              ];
            })}
        />
      </section>
    </>
  );
}
function Dialog({ title, children }) {
  const ref = useRef(null);
  const { modal } = usePanel();
  useEffect(() => {
    const box = ref.current;
    box.showModal();
    return () => box.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby="dialog-title"
      onCancel={() => modal(null)}
      onClick={(e) => {
        if (e.target === ref.current) modal(null);
      }}
    >
      <div className="dialogBody">
        <div className="spread">
          <h2 id="dialog-title">{title}</h2>
          <button aria-label="关闭" className="smallIcon" onClick={() => modal(null)}>
            <X size={19} />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
function Finding({ item }) {
  const { filter, now, prev, comparable } = usePanel();
  const dim = filter.device < 0 ? 'device' : filter.source < 0 ? 'source' : null;
  if (!dim || !item.volume(now)) return null;
  const groups = dimensions[dim]
    .map((label, i) => {
      const latest = group(now, dim, i);
      const old = group(prev, dim, i);
      return {
        label,
        rate: latest[item.id],
        prior: old[item.id],
        volume: item.volume(latest),
        base: item.base(latest),
      };
    })
    .filter((row) => row.volume);
  const subject = groups.sort((a, b) => b.volume - a.volume)[0];
  if (!subject) return null;
  return (
    <p className="notice">
      {subject.label}
      {dim === 'device' ? '端' : ''}涉及 {num(subject.volume)} / {num(subject.base)}，{item.metric}为{' '}
      {pct(subject.rate)}。{comparable && subject.prior != null && <>该人群前期为 {pct(subject.prior)}。</>}
    </p>
  );
}
function Issue({ item }) {
  const { now, prev, filter, records, save, modal, comparable } = usePanel();
  const existing = records[item.id];
  const [rec, edit] = useState(() =>
    existing
      ? { ...existing, date: existing.date || now.end }
      : { filter, date: now.end, status: 0, note: '' },
  );
  const [error, setError] = useState('');
  const [pending, sending] = useState(false);
  async function submit(e) {
    e.preventDefault();
    if (pending) return;
    sending(true);
    setError('');
    try {
      await save(item.id, rec);
    } catch (err) {
      setError(err.message);
      sending(false);
    }
  }
  const value = (s) => pct(s[item.id]) + '（' + num(item.volume(s)) + ' / ' + num(item.base(s)) + '）';
  const to = item.id === 'planLoss' ? 'features' : item.id === 'unfinished' ? 'path' : 'quality';
  return (
    <Dialog title={item.title}>
      <p className="dim">
        {segment(filter)} · {span(now)} · {item.metric}
      </p>
      <div className="pair compact">
        <div>
          前期<strong>{comparable ? value(prev) : '—'}</strong>
        </div>
        <ArrowRight />
        <div>
          本期<strong>{value(now)}</strong>
        </div>
      </div>
      <Finding item={item} />
      <h3>怎样排查</h3>
      <p>{item.clue}</p>
      <Link to={to}>查看{pages[to][0]}</Link>
      <h3>可以试的改动</h3>
      <p>{item.idea}</p>
      <h3>跟踪与复盘</h3>
      <small>
        跟踪人群 · {segment(rec.filter)}。对比调整日前后等长的完整自然日，调整当日计入后期，最多各 7 天。
      </small>
      <div className="duo">
        <label>
          跟踪状态
          <select value={rec.status} onChange={(e) => edit({ ...rec, status: Number(e.target.value) })}>
            {tracking.map((s, i) => (
              <option value={i} key={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <label>
          调整日期
          <input
            form="track"
            type="date"
            min="2000-01-01"
            max={now.end}
            value={rec.date}
            required
            disabled={!rec.status}
            onChange={(e) => edit({ ...rec, date: e.target.value })}
          />
        </label>
      </div>
      {rec.status > 0 &&
        (existing?.review && existing.date === rec.date ? (
          <Review item={item} record={existing} details />
        ) : (
          <p className="dim">保存后按所选日期查看复盘。</p>
        ))}
      <form id="track" onSubmit={submit}>
        <label>
          {rec.status === 2 ? '复盘结论' : '排查笔记'}
          <textarea
            rows={2}
            maxLength={500}
            value={rec.note}
            required={rec.status === 2}
            placeholder={rec.status === 2 ? '写下结论和下一步' : '填写假设或本次准备验证的改动'}
            onChange={(e) => edit({ ...rec, note: e.target.value })}
          />
        </label>
      </form>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="actions sticky">
        <button className="btn" type="button" onClick={() => modal(null)}>
          取消
        </button>
        <button
          className="btn primary"
          form="track"
          disabled={pending || (rec.status === 2 && !rec.note.trim())}
        >
          <Check size={16} />
          {pending ? '正在保存…' : existing ? '保存跟踪' : '加入跟踪'}
        </button>
      </div>
    </Dialog>
  );
}
function Guide() {
  const { now, prev, started, asOf } = usePanel();
  return (
    <Dialog title="指标与数据来源">
      <p className="notice">
        本机学习库 · {started.replace('T', ' ')} 开始采集，数据截至 {asOf.replace('T', ' ')}。
      </p>
      <h3>周期与人群</h3>
      <p>
        本期 {span(now)}，前期 {span(prev)}
        。按服务器本地自然日统计，今天统计到刷新时刻。横线表示没有可计算的样本或观察期未满。
      </p>
      <p>
        访客按学生身份去重。访客模式使用浏览器身份，清除登录数据或更换浏览器可能产生新身份。每个标签页在静置
        30 分钟或跨日后重新计次。
      </p>
      <p>
        设备和来源按首次采集归类。优先读取链接中的 utm_source 或
        ref，其次按来源站点识别。没有线索时记为直接访问。
      </p>
      {metrics.map(([k, t, , tip]) => (
        <p key={k}>
          <b>{t}</b>{' '}
          {tip}
        </p>
      ))}
      <h3>怎样读表</h3>
      <p>
        人数显示相对增减，比例显示百分点变化。漏斗按同一次课堂尝试匹配各步骤，按访客去重，转化归开始日。开课率按访客计算，听完率按开课人数计算。
      </p>
      <p>
        功能覆盖率以访客人数为分母，完成率以该功能使用人数为分母。学习资源按打开材料或外链计完成。尚未完成的操作包含仍在进行的操作。
      </p>
      <p>
        首音从点击上课算到首次检测到发声，按等待时长升序取第 95
        百分位。静音与无法计时的开播单列。备课耗时从进入课堂开始计算。
      </p>
      <p>全站学习记录取自学习时长与交卷记录，只在总览未筛选设备和来源时展示。</p>
    </Dialog>
  );
}
function Export() {
  const { filter, now, prev, modal, started, comparable } = usePanel();
  const [type, pick] = useState('daily');
  function csv() {
    const header = ['采集起点', '首次设备', '首次来源', '周期'];
    const meta = [started, devices[filter.device] || '全部设备', sources[filter.source] || '全部来源'];
    const columns = {
      daily: ['日期', '每日访客', '新增访客', '开课人数', '7天前新增', '第7天回访人数', '第7天回访率'],
      flow: ['起始日期', '截止日期', ...steps],
      features: ['起始日期', '截止日期', '功能', '使用人数', '使用次数', '完成人数', '完成率'],
      quality: [
        '日期',
        '点击次数',
        '开播次数',
        '报错次数',
        '有声样本',
        '首音P95秒',
        '超过5秒次数',
        '静音开播',
        '未计时开播',
        '备课报错',
        '备课P95秒',
      ],
    };
    function data(s) {
      const valid = s.daily.filter((d) => d.date >= started.slice(0, 10));
      if (!valid.length) return [];
      if (type === 'flow') return [[valid[0].date, s.end, ...s.funnel]];
      if (type === 'features')
        return s.features.map((r) => [
          valid[0].date,
          s.end,
          r.title,
          r.used,
          r.times,
          r.finished,
          pct(r.rate),
        ]);
      return valid.map((r) =>
        type === 'daily'
          ? [
              r.date,
              r.people,
              r.fresh,
              r.plays,
              r.eligible ?? '',
              r.back ?? '',
              r.d7 == null ? '' : pct(r.d7),
            ]
          : [
              r.date,
              r.clicks,
              r.playCount,
              r.failed,
              r.audible,
              r.p95 ?? '',
              r.long,
              r.muted,
              r.unmeasured,
              r.prepareFailed,
              r.prepareP95 ?? '',
            ],
      );
    }
    const periods = comparable ? [now, prev] : [now];
    const rows = [
      header.concat(columns[type]),
      ...periods.flatMap((s, k) => data(s).map((r) => [...meta, k ? '前期' : '本期', ...r])),
    ];
    const text = rows
      .map((row) => row.map((v) => '"' + String(v).replaceAll('"', '""') + '"').join(','))
      .join('\r\n');
    const a = document.createElement('a');
    a.download = '柿子智学-' + type + '-' + now.end + '-' + filter.size + '天.csv';
    a.href = URL.createObjectURL(new Blob(['\ufeff' + text], { type: 'text/csv;charset=utf-8;' }));
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1200);
    modal(null);
  }
  return (
    <Dialog title="导出数据">
      <p>
        {segment(filter)} · 本期 {span(now)} {comparable ? '和前期 ' + span(prev) : '，仅含已采集日期'}
      </p>
      <label>
        数据内容
        <select value={type} onChange={(e) => pick(e.target.value)}>
          {Object.entries({
            daily: '每日访问与回访',
            flow: '课堂转化漏斗',
            features: '功能使用',
            quality: '每日开课体验',
          }).map(([id, t]) => (
            <option key={id} value={id}>
              {t}
            </option>
          ))}
        </select>
      </label>
      <div className="actions">
        <button className="btn primary" onClick={csv}>
          <Download size={15} />
          下载 CSV
        </button>
      </div>
    </Dialog>
  );
}
const views = {
  overview: MainBoard,
  traffic: MainBoard,
  path: Path,
  retention: Retention,
  features: Features,
  quality: Quality,
  improve: Improve,
  accounts: Operations,
  feedback: Operations,
  review: Operations,
  catalog: Catalog,
  usage: Usage,
};
function Access({ error }) {
  const locked = error?.status === 401;
  return (
    <section className="access">
      <div className="panel">
        <div className="logo">
          <i />
          柿子智学
        </div>
        <h1>{!error ? '正在读取管理数据…' : locked ? '产品管理端' : '暂时无法连接'}</h1>
        {error && (
          <>
            {locked ? (
              <>
                <p>
                  在运行柿子智学的电脑上，双击项目目录中的 <b>打开产品管理端.cmd</b>，即可在默认浏览器查看。
                </p>
                <small>授权在 12 小时后失效。可随时从右上角退出。</small>
              </>
            ) : (
              <p role="alert">{error.message}</p>
            )}
            <button className="btn" onClick={() => location.reload()}>
              <RefreshCw size={16} />
              重新连接
            </button>
          </>
        )}
      </div>
    </section>
  );
}

export default function Product() {
  const [page, changePage] = useState(current);
  const [filter, update] = useState(empty);
  const [dialog, modal] = useState(null);
  const [open, toggle] = useState(false);
  const [data, show] = useState(null);
  const [error, report] = useState(null);
  const [loading, busy] = useState(true);
  const [revision, refresh] = useState(0);
  const reload = useCallback(() => refresh((n) => n + 1), []);
  useEffect(() => {
    if (dialog || error || Object.hasOwn(management, page)) return;
    const refreshVisible = () => {
      if (document.visibilityState === 'visible') refresh((n) => n + 1);
    };
    const interval = window.setInterval(refreshVisible, 60000);
    document.addEventListener('visibilitychange', refreshVisible);
    return () => {
      clearInterval(interval);
      document.removeEventListener('visibilitychange', refreshVisible);
    };
  }, [dialog, error, page]);
  useEffect(() => {
    const controller = new window.AbortController();
    busy(true);
    dashboard(filter, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        show(result);
        report(null);
      })
      .catch((err) => {
        if (!controller.signal.aborted) report(err);
      })
      .finally(() => {
        if (!controller.signal.aborted) busy(false);
      });
    return () => controller.abort();
  }, [filter, revision]);
  async function logout() {
    try {
      await request('session', { method: 'DELETE' });
      location.reload();
    } catch (err) {
      report(err);
    }
  }
  async function save(id, rec) {
    await saveIssue(id, rec);
    modal(null);
    go('improve');
    reload();
  }
  const sync = useCallback(() => {
    if (location.hash.startsWith('#access=')) reload();
    changePage(current());
    modal(null);
    toggle(false);
    window.scrollTo(0, 0);
  }, [reload]);
  useEffect(() => {
    const escape = (e) => {
      if (e.key === 'Escape') toggle(false);
    };
    window.addEventListener('hashchange', sync);
    window.addEventListener('keydown', escape);
    return () => {
      window.removeEventListener('hashchange', sync);
      window.removeEventListener('keydown', escape);
    };
  }, [sync]);
  function go(key) {
    if (location.hash === '#' + key) sync();
    else location.hash = key;
  }
  if (!data || error) return <Access error={error} />;
  const View = views[page];
  const item = issues.find((i) => i.id === dialog);
  return (
    <ctx.Provider
      value={{
        ...data,
        page,
        loading,
        logout,
        reload,
        set: (fields) => update((prior) => ({ ...prior, ...fields })),
        go,
        modal,
        save,
      }}
    >
      <div className={'shell ' + (open ? 'toggled' : '')}>
        <Nav open={open} close={() => toggle(false)} />
        <Header toggle={() => toggle(!open)} />
        <main aria-busy={loading}>
          {!Object.hasOwn(management, page) && data.now.start <= data.started.slice(0, 10) && (
            <div className="coverage">
              <Info size={15} />从 {data.started.slice(0, 16).replace('T', ' ')}{' '}
              开始统计访问，学习记录可追溯到更早日期。
            </div>
          )}
          <View key={page} page={page} refreshKey={revision} traffic={page === 'traffic'} />
        </main>
        {dialog === 'guide' && <Guide />}
        {dialog === 'export' && <Export />}
        {item && <Issue item={item} />}
      </div>
    </ctx.Provider>
  );
}
