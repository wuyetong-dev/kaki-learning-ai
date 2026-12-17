import type { SemesterPlan } from '../app/api';

// 接口的日期是本地日历日。只在日历运算时把两个日期放在同一时区，避免跨月和夏令时偏移。
export function todayDate() {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(n => String(n).padStart(2, '0')).join('-');
}

export function addDays(date: string, count: number) {
  const day = new Date(date + 'T00:00:00Z');
  day.setUTCDate(day.getUTCDate() + count);
  return day.toISOString().slice(0, 10);
}

export function weekOf(start: string, date: string) {
  return Math.floor((Date.parse(date) - Date.parse(start)) / (7 * 86400000)) + 1;
}

export function lastDay(plan: SemesterPlan) {
  return plan.deadline || addDays(plan.start, plan.weeks * 7 - 1);
}

export function dateName(date: string, year = false) {
  return new Date(date + 'T00:00:00').toLocaleDateString('zh-CN', {
    year:year ? 'numeric' : undefined, month:'long', day:'numeric',
  });
}
