// 只记录有限的动作和分类，页面地址、课文和用户输入不进入事件。
type Feature = 'talk' | 'plan' | 'today' | 'ask' | 'voice' | 'read';
export type EventKind = 'visit' | `${Feature}_start` | `${Feature}_done`
  | 'enter' | 'click' | 'play' | 'muted' | 'finish' | 'submit'
  | 'prepare_error' | 'audio_error' | 'play_error' | 'prepare_ready';

type Device = 'phone' | 'desktop' | 'tablet';
type Source = 'direct' | 'search' | 'share' | 'campus' | 'other';
type Visit = { visitId: string; device: Device; source: Source };
type UsageEvent = Visit & { id: string; kind: EventKind; actionId?: string; elapsedMs?: number };

const idleMs = 30 * 60 * 1000;
let owner = '';
let visit: Visit | undefined;
let lastActivity = 0;
let pendingToday: { lessonId: string; done: () => void } | undefined;
const actions = new Map<string, Visit>();
let batch: UsageEvent[] = [];
let timer = 0;

export function eventId(): string {
  if (typeof globalThis.crypto?.randomUUID === 'function') return crypto.randomUUID();
  if (typeof globalThis.crypto?.getRandomValues !== 'function') return '';
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0,8), hex.slice(8,12), hex.slice(12,16), hex.slice(16,20), hex.slice(20)].join('-');
}

function deviceType(): Device {
  const agent = navigator.userAgent;
  if (/iPad|Tablet|PlayBook|Silk|Android(?!.*Mobile)/i.test(agent) ||
      (/Macintosh/i.test(agent) && navigator.maxTouchPoints > 1)) return 'tablet';
  return /Mobile|Android|iPhone|iPod/i.test(agent) ? 'phone' : 'desktop';
}

function entrySource(): Source {
  const query = new URLSearchParams(location.search);
  const ref = (query.get('utm_source') || query.get('ref'))?.trim().toLowerCase();
  if (ref) {
    if (['campus', 'school', '校园', '学校'].includes(ref)) return 'campus';
    if (['search', 'baidu', 'bing', 'google', 'sogou', '搜索'].includes(ref)) return 'search';
    if (['share', 'wechat', 'weixin', 'wx', 'qq', '分享'].includes(ref)) return 'share';
    return ref === 'direct' ? 'direct' : 'other';
  }
  if (!document.referrer) return 'direct';
  try {
    const from = new URL(document.referrer);
    if (from.origin === location.origin) return 'direct';
    if (/(^|\.)(baidu\.com|bing\.com|google\.[a-z.]+|sogou\.com|so\.com|duckduckgo\.com)$/.test(from.hostname)) return 'search';
    if (/(^|\.)edu(\.cn)?$/.test(from.hostname)) return 'campus';
    if (/(^|\.)(weixin\.qq\.com|wechat\.com|qzone\.qq\.com|weibo\.com)$/.test(from.hostname)) return 'share';
  } catch { /* 无法解析的外部来源归到其他。 */ }
  return 'other';
}

async function send(student: string, events: UsageEvent[], retries = 0) {
  if (student !== owner) return;
  try {
    const response = await fetch('/api/edu/events', {
      method: 'POST', mode: 'same-origin', keepalive: true, referrerPolicy: 'strict-origin',
      headers: { 'Content-Type': 'application/json', 'X-Kaki-Student': student },
      body: JSON.stringify({ events }),
    });
    if (response.ok || (response.status < 500 && response.status !== 429)) return;
  } catch { /* 网络故障只重试原批次，使用原事件 ID 去重。 */ }
  if (retries < 3) window.setTimeout(() => void send(student, events, retries + 1), 1000 * 2 ** retries);
}

export function flushEvents() {
  window.clearTimeout(timer);
  timer = 0;
  if (!batch.length) return;
  void send(owner, batch);
  batch = [];
}

function enqueue(context: Visit, kind: EventKind, actionId?: string, elapsedMs?: number) {
  const event: UsageEvent = { ...context, id: eventId(), kind, actionId };
  if (elapsedMs != null && Number.isInteger(elapsedMs) && elapsedMs >= 0 && elapsedMs <= 86_400_000) {
    event.elapsedMs = elapsedMs;
  }
  batch.push(event);
  if (batch.length >= 32 || document.hidden) flushEvents();
  else if (!timer) timer = window.setTimeout(flushEvents, 200);
}

function touch() {
  if (!owner) return;
  const now = Date.now();
  if (!visit || now - lastActivity >= idleMs) {
    const visitId = eventId();
    if (!visitId) return;
    visit = { visitId, device: deviceType(), source: entrySource() };
    enqueue(visit, 'visit');
  } else if (new Date(lastActivity).toDateString() !== new Date(now).toDateString()) {
    // 跨午夜刷新时沿用访问编号，按新自然日记一次到访。
    enqueue(visit, 'visit');
  }
  if (now === lastActivity) return;
  lastActivity = now;
  try {
    sessionStorage.setItem('kaki:visit', JSON.stringify({ owner, lastActivity, ...visit }));
  } catch { /* 禁用存储时仅在当前页面保留访问。 */ }
}

export function startVisit(student: string) {
  if (!student) return;
  if (!owner) {
    const activity = () => {
      if (Date.now() - lastActivity >= 1000) touch();
    };
    window.addEventListener('pagehide', flushEvents);
    window.addEventListener('pageshow', touch);
    window.addEventListener('pointerdown', activity, { passive: true });
    window.addEventListener('keydown', activity);
    window.addEventListener('scroll', activity, { capture: true, passive: true });
    document.addEventListener('visibilitychange', () => document.hidden ? flushEvents() : touch());
  }
  if (owner !== student) {
    flushEvents();
    owner = student;
    actions.clear();
    pendingToday = undefined;
    visit = undefined;
    lastActivity = 0;
    try {
      const previous = JSON.parse(sessionStorage.getItem('kaki:visit') || 'null');
      if (previous?.owner === owner && Number.isFinite(previous.lastActivity) &&
          previous.lastActivity <= Date.now() && Date.now() - previous.lastActivity < idleMs &&
          /^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(previous.visitId) &&
          ['phone', 'tablet', 'desktop'].includes(previous.device) &&
          ['direct', 'campus', 'share', 'search', 'other'].includes(previous.source)) {
        const { visitId, device, source } = previous;
        visit = { visitId, device, source };
        lastActivity = previous.lastActivity;
      }
    } catch { /* 存储不可用或损坏时重新开始。 */ }
  }
  touch();
}

export function track(kind: EventKind, actionId?: string, elapsedMs?: number): void {
  touch();
  if (!visit || kind === 'visit' || !actionId) return;
  if (kind === 'enter' || kind.endsWith('_start')) {
    if (actions.has(actionId)) return;
    // 限制未完成操作的保留数量，如取消的录音和未确认的预览。
    if (actions.size >= 128) actions.delete(actions.keys().next().value!);
    actions.set(actionId, visit);
  }
  // 跨过 30 分钟的操作仍归属开始时的访问。切换账号后忽略旧回调。
  const original = actions.get(actionId);
  if (!original) return;
  enqueue(original, kind, actionId, elapsedMs);
  if (kind.endsWith('_done')) actions.delete(actionId);
}

export function startAction(feature: Feature): () => void {
  const id = eventId();
  track(`${feature}_start`, id);
  return () => track(`${feature}_done`, id);
}

export function expectToday(lessonId: string, done: () => void) {
  pendingToday = { lessonId, done };
}

export function leaveClassroom() {
  pendingToday = undefined;
}

export function todayPlayed(lessonId: string) {
  if (pendingToday?.lessonId === lessonId) pendingToday.done();
  leaveClassroom();
}
