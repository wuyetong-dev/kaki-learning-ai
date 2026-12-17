export const sources = ['直接访问', '搜索引擎', '分享链接', '校园推广', '其他引荐'];
export const devices = ['手机', '电脑', '平板'];
export const steps = ['访问产品', '进入课堂', '点击上课', '成功开播', '听完课程', '提交练习'];
export const colors = ['#167867', '#f29552', '#6489b5', '#c5aa64', '#9278b0'];

export const group = (stats, dim, i) => (dim === 'source' ? stats.bySource : stats.byDevice)[i];
export const shift = (date, n) => new Date(Date.parse(date) + 86400000 * n).toISOString().slice(0, 10);
export const dateText = (date) => date.slice(5).replace('-', '/');
export const span = (period, n = 0) =>
  dateText(shift(period.start, n)) + ' – ' + dateText(shift(period.end, n));
export const num = (n) => (n == null ? '—' : n.toLocaleString('zh-CN'));
export const ratio = (n, d) => (d ? (100 * n) / d : null);
export const pct = (value) => (value == null ? '—' : value.toFixed(1) + '%');
export const change = (n, p, isRate = false) => {
  if (n == null || p == null || (!isRate && !p)) return null;
  return isRate ? n - p : ((n - p) * 100) / p;
};
export const signed = (delta, isRate = false) =>
  delta == null ? '—' : (delta > 0 ? '+' : '') + delta.toFixed(1) + (isRate ? ' 个百分点' : '%');

export const issues = [
  {
    id: 'failRate',
    title: '点击上课后报错',
    metric: '开播报错率',
    label: '次报错',
    volume: (s) => s.failed,
    base: (s) => s.clicks,
    clue: '按终端和错误类型拆开看，核对备课、语音请求和播放器的失败记录。',
    idea: '保留已生成的讲稿，允许单独重试失败的语音，减少整堂课重新加载。',
    guard: '听完率',
  },
  {
    id: 'planLoss',
    title: '预览计划后未确认',
    metric: '计划未确认率',
    label: '人未确认',
    volume: (s) => s.preview - s.confirmed,
    base: (s) => s.preview,
    clue: '对照手机和电脑的确认率，再检查填写空闲时间、课表冲突和返回修改时的操作。',
    idea: '在预览中直接标出排不下的篇目，并提供调整日期和可用时段的入口。',
    guard: '开课率',
  },
  {
    id: 'slow',
    title: '首句语音等待超过 5 秒',
    metric: '慢首音占比',
    label: '次等待过长',
    volume: (s) => s.long,
    base: (s) => s.audible,
    clue: '按设备核对真实首音等待，再分开检查备课、语音合成和播放缓冲各自耗时。',
    idea: '第一段音频就绪后先开讲，后续段落并行准备。记录切段时是否出现卡顿。',
    guard: '听完率',
  },
  {
    id: 'unfinished',
    title: '开课后未听完',
    metric: '未听完占比',
    label: '人未听完',
    volume: (s) => s.plays - s.funnel[4],
    base: (s) => s.plays,
    clue: '对照不同终端的听完率，核查中断后是否能顺利返回原进度，补看退出前最后一步。',
    idea: '首页显示上次停留的段落，让用户直接续听。同步观察练习提交有没有增加。',
    guard: '练习提交率',
  },
];
