/* global fetch, URLSearchParams, location, history */
import { shift } from './analytics';

export async function request(path, options = {}) {
  const response = await fetch('/api/product/' + path, {
    cache: 'no-store',
    credentials: 'same-origin',
    headers: { 'X-Kaki-Admin': '1', ...(options.body ? { 'Content-Type': 'application/json' } : {}) },
    ...options,
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const error = new Error(
      typeof data?.detail === 'string' ? data.detail : '读取管理数据失败，请稍后重试。',
    );
    error.status = response.status;
    throw error;
  }
  return response.json();
}

// 只兑换一次。票据不保留在历史记录或浏览器存储中。
let authorization = Promise.resolve();

export async function dashboard(filter, signal) {
  const ticket = new URLSearchParams(location.hash.slice(1)).get('access');
  if (ticket) {
    history.replaceState(history.state, '', location.pathname);
    authorization = request('session', { method: 'POST', body: JSON.stringify({ ticket }) });
  }
  await authorization;
  if (signal.aborted) return;
  const data = await request('dashboard?' + new URLSearchParams(filter), { signal });
  const first = data.started.slice(0, 10);
  // 未采集的日期与已采集但无人访问的日期分别显示。
  for (const period of [data.now, data.prev]) {
    for (const row of period.daily) {
      if (row.date < first) row.people = row.fresh = row.plays = null;
      if (shift(row.date, -7) < first) row.eligible = row.back = null;
    }
  }
  return {
    ...data,
    filter,
    comparable: data.prev.start >= data.firstFullDay,
    retentionComparable: shift(data.prev.start, -7) >= data.firstFullDay,
  };
}

export function saveIssue(id, rec) {
  const { device, source } = rec.filter;
  const body = {
    device,
    source,
    status: rec.status,
    date: rec.status ? rec.date : null,
    note: rec.note,
    revision: rec.revision ?? 0,
  };
  return request('issues/' + id, { method: 'PUT', body: JSON.stringify(body) });
}
