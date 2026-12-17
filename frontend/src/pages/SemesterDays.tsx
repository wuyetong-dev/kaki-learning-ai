import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react';
import type { SemesterPlan, SemesterSession } from '../app/api';
import { addDays, dateName, lastDay, todayDate, weekOf } from './semesterDates';

const weekdays = ['周一','周二','周三','周四','周五','周六','周日'];

type Props = {
  plan: SemesterPlan;
  sessions: SemesterSession[];
  date: string;
  busy: boolean;
  select: (date: string) => void;
};

export default function SemesterDays({plan, sessions, date, busy, select}: Props) {
  const today = todayDate();
  const week = weekOf(plan.start, date);
  const end = lastDay(plan);
  const monday = (index: number) => addDays(plan.start, (index - 1) * 7);

  function chooseWeek(index: number) {
    const first = monday(index);
    const items = sessions.filter(item => item.week === index && item.at.slice(0, 10) <= end);
    const next = items.find(item => item.state === 'planned' || item.state === 'started') || items[0];
    select(next?.at.slice(0, 10) || (weekOf(plan.start, today) === index && today <= end ? today : first));
  }

  return <>
    <nav aria-label="切换周次">
      <button aria-label="上一周" disabled={week <= 1 || busy} onClick={() => chooseWeek(week - 1)}><ChevronLeft size={18}/></button>
      <label><CalendarDays size={18}/>
        <select aria-label="选择周次" value={week} disabled={busy} onChange={e => chooseWeek(Number(e.target.value))}>
          {Array.from({length:plan.weeks}, (_, i) => {
            const first = monday(i + 1);
            const last = i + 1 === plan.weeks ? end : addDays(first, 6);
            const range = first.slice(5).replace('-', '/') + ' – ' + last.slice(5).replace('-', '/');
            return <option key={first} value={i + 1}>第 {i + 1} 周 · {range}</option>;
          })}
        </select>
      </label>
      <button aria-label="下一周" disabled={week >= plan.weeks || busy} onClick={() => chooseWeek(week + 1)}><ChevronRight size={18}/></button>
    </nav>
    <div className="term-days" role="group" aria-label="每日任务">
      {weekdays.map((weekday, i) => {
        const day = addDays(monday(week), i);
        const rows = day <= end ? sessions.filter(item => item.at.startsWith(day)) : [];
        const remaining = rows.filter(item => item.state === 'planned' || item.state === 'started');
        const done = rows.filter(item => item.state === 'done').length;
        let status = day > end ? '' : '—';
        if (plan.daysOff?.includes(day)) status = '休息';
        else if (remaining.length) status = remaining.length + ' 项';
        else if (done) status = '已学';
        else if (rows.length) status = '记录';
        return <button key={day} aria-pressed={date === day} aria-current={day === today ? 'date' : undefined}
          aria-label={dateName(day, true) + ' ' + weekday + ' ' + (status === '—' ? '无任务' : status)}
          disabled={busy || day > end} onClick={() => select(day)}>
          <span>{day === today ? '今天' : weekday}</span>
          <strong>{Number(day.slice(-2))}</strong>
          <span>{status}</span>
        </button>;
      })}
    </div>
    {today !== date && plan.start <= today && today <= end &&
      <button disabled={busy} className="term-link" onClick={() => select(today)}>回到今天</button>}
  </>;
}
