import { useCallback, useEffect, useState } from 'react';
import { ArrowRight, CalendarClock, CalendarDays, Pause, Play } from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api, type Course, type Plan, type SemesterPlan } from '../app/api';
import { courseLabel, dateLabel, errorText, firstLessonId, lessonAction, useStudent } from '../app/student';
import './learn.css';
import SemesterPage from './Semester';
import { dateName } from './semesterDates';
import './semester.css';

const labels = ['周一','周二','周三','周四','周五','周六','周日'];

function weekly(days: Plan['days']) {
  const slots = days.filter(Boolean);
  if (slots.length === 7 && new Set(slots).size === 1) return '每天 ' + slots[0];
  return days.map((value,i) => value ? labels[i] + ' ' + value : '').filter(Boolean).join('、');
}

type WeeklyInput = Pick<Plan, 'goal' | 'days' | 'lessonId'> & { minutes: number | string };

function goalDraft(input: WeeklyInput, course?: Course): Partial<SemesterPlan> {
  const minutes = Number(input.minutes) || 15;
  const titles = Array.from(input.goal.matchAll(/《([^《》]+)》/gu), match => match[1].trim());
  const chapters = titles.length ? [...new Set(titles)] : course ? [course.title] : [];
  const free = input.days.flatMap((start, index) => {
    if (!start) return [];
    const [hour, minute] = start.split(':').map(Number);
    const end = Math.min(1439, hour * 60 + minute + minutes);
    const clock = [Math.floor(end / 60), end % 60].map(n => String(n).padStart(2, '0')).join(':');
    return [{day:index + 1, start, end:clock}];
  });
  return {
    goal:input.goal.trim(), minutes, free,
    courses:chapters.length ? [{course:course?.course || '大学语文', chapters, level:'normal'}] : [],
  };
}

export default function PlanPage({inNotes = false}: {inNotes?: boolean}) {
  const {me, dialogue, courses} = useStudent();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [seed, setSeed] = useState<Partial<SemesterPlan>>();
  const plan = me.plan;
  const active = Boolean(plan?.semester);
  const semester = active || params.has('semester');
  if (inNotes) return <>
    {active && plan && <section className="term-note">
      <h2>{plan.goal}</h2>
      {plan.deadline && <p>完成日期 · {dateName(plan.deadline, true)}</p>}
      <p>{plan.paused ? '计划已暂停' : plan.nextAt ? '下次学习 · ' + dateLabel(plan.nextAt) : '暂无待上课程'}</p>
    </section>}
    <button className="term-link" onClick={() => navigate('/plan?semester=1')}>
      <CalendarDays size={17}/>{active ? '查看每日任务' : dialogue?.semester ? '核对目标计划' : '定下完成日期，安排每日任务'}
      <ArrowRight size={16}/>
    </button>
    {!active && <WeeklyPlan inNotes/>}
  </>;
  return <article className="folio plan-editor">
    <header className="term-heading">
      <h1>学习计划</h1>
      {!active && <nav className="plan-mode" aria-label="计划类型">
        <button aria-pressed={!semester} onClick={() => navigate('/plan')}>单课每周安排</button>
        <button aria-pressed={semester} onClick={() => navigate('/plan?semester=1')}>目标与每日任务</button>
      </nav>}
    </header>
    {semester ? <SemesterPage seed={params.has('weekly') ? seed : undefined}
      fallback={plan && !active ? goalDraft(plan, courses?.items.find(item => item.id === plan.lessonId)) : undefined}/>
      : <WeeklyPlan transfer={next => {
      setSeed(next);
      navigate('/plan?semester=1&weekly=1');
    }}/>}
  </article>;
}

function WeeklyPlan({inNotes = false, transfer}: {
  inNotes?: boolean;
  transfer?: (seed: Partial<SemesterPlan>) => void;
}) {
  const {me, setMe, dialogue, overview, refresh, learn, courses, prepare} = useStudent();
  const navigate = useNavigate();
  const current = me.plan;
  const next = lessonAction(learn, current?.lessonId || courses?.currentId);
  const linked = courses?.items.find(item => item.id === (current?.lessonId || courses.currentId));
  const [history, setHistory] = useState<Plan[]>([]);
  const [editing, setEditing] = useState(!current);
  const [later, setLater] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const offer = dialogue?.suggestion;
  const [proposed, setProposed] = useState(Boolean(offer && !current));
  const [draft, setDraft] = useState({
    lessonId:current?.lessonId || offer?.lessonId || courses?.currentId,
    goal: current?.goal || offer?.goal || '',
    minutes: String(current?.minutes || offer?.minutes || 15),
    days: current?.days || offer?.days || Array<string|null>(7).fill('20:00'),
  });
  const [fixed, setFixed] = useState(new Set(draft.days).size === 1);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    let active = true;
    void api.plans().then(data => {
      if (!active) return;
      setHistory(data.history);
      if (data.plan && (data.plan.revision !== current?.revision || data.plan.semester !== current?.semester)) {
        setMe({...me, plan:data.plan});
        setEditing(false);
      }
    }).catch(err => { if (active) setError(errorText(err)); });
    return () => { active = false; };
  }, [current?.revision, current?.semester, me, setMe]);

  const edit = useCallback((suggested: boolean) => {
    const goal = suggested && offer ? offer.goal : current?.goal || '';
    const minutes = suggested && offer ? offer.minutes : current?.minutes || 15;
    const days = (suggested && offer?.days) || current?.days || Array<string|null>(7).fill('20:00');
    const lessonId = suggested ? offer?.lessonId || courses?.currentId : current?.lessonId || courses?.currentId;
    setDraft({goal, minutes:String(minutes), days, lessonId});
    setFixed(new Set(days).size === 1);
    setDirty(false);
    setEditing(true);
    setProposed(suggested);
    setNotice('');
    setError('');
  }, [offer, current, courses?.currentId]);

  useEffect(() => {
    if (!dirty && !current && offer) edit(true);
    if (proposed && !offer) {
      // 从画像清除对话时一起撤下老师的草案，保留学生手动改过的内容。
      if (editing && !dirty) edit(false);
      else setProposed(false);
    }
  }, [offer, current, dirty, editing, proposed, edit]);

  async function save(pauseOnly = false) {
    if (busy) return;
    const paused = pauseOnly ? !current?.paused : Boolean(current?.paused);
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const fields = pauseOnly && current ? current : draft;
      const result = await api.savePlan({
        lessonId:fields.lessonId || courses?.currentId,
        goal:fields.goal.trim(), minutes:Number(fields.minutes), days:fields.days,
        paused, revision:current?.revision || 0,
      });
      setMe({...me,plan:result.plan});
      const lessonId = result.plan.lessonId;
      if (!pauseOnly && lessonId && lessonId !== firstLessonId) {
        prepare(lessonId);
      }
      setHistory(result.history);
      setNotice(paused ? '计划已暂停' : pauseOnly ? '计划已恢复' : '计划已确认');
      setEditing(false);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function reschedule() {
    setBusy(true);
    setError('');
    try {
      await api.setAppointment(later);
      setLater('');
      refresh();
      setNotice('本次上课时间已调整');
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }
  const fields = editing || !current ? draft : current;
  const selected = courses?.items.find(item => item.id === (fields.lessonId || courses.currentId));
  const transferButton = transfer && <button type="button" disabled={busy || !courses} onClick={() => transfer(goalDraft(fields, selected))}>
    <CalendarDays size={16}/>按截止日期拆成每日任务
  </button>;
  const schedule = <>
      <div className="moment">
        <label>每次时长（分钟）<input required type="number" min={1} max={180} value={draft.minutes} onChange={e => setDraft({...draft,minutes:e.target.value})}/></label>
        <div className="plan-mode">
          <button type="button" aria-pressed={fixed} onClick={() => {
            setDirty(true);
            setFixed(true);
            setDraft({...draft, days:Array(7).fill(draft.days.find(Boolean) || '20:00')});
          }}>每天固定</button>
          <button type="button" aria-pressed={!fixed} onClick={() => { setDirty(true); setFixed(false); }}>按周安排</button>
        </div>
      </div>
      {fixed ? <label>每天开始时间<input type="time" required value={draft.days[0] || ''} onChange={e => setDraft({...draft, days:Array(7).fill(e.target.value)})}/></label> :
        <ul className="week">{labels.map((day, i) => {
          const value = draft.days[i];
          const update = (time: string | null) => {
            setDirty(true);
            setDraft({...draft, days:draft.days.map((slot,j)=>i===j?time:slot)});
          };
          return <li key={day}>
            <button type="button" aria-label={day + (value===null?'安排学习':'设为休息')} aria-pressed={value!==null} onClick={() => update(value===null?'20:00':null)}>{day}</button>
            {value===null ? <button type="button" onClick={() => update('20:00')}>休息</button> :
              <input aria-label={day+'时间'} required type="time" value={value} onChange={e => update(e.target.value)}/>}
          </li>;
        })}</ul>}
      <p className="folio__meta">{fixed?'':'点击星期可切换学习日和休息日。'}按本机时间发出站内邀请。{current?.paused && '这份计划已暂停。'}</p>
  </>;
  return <div className={inNotes ? 'folio plan-editor' : undefined}>
    {notice && <p className="folio__notice" role="status">{notice}</p>}
    {offer && !proposed && <button className="proposal" onClick={() => edit(true)}>查看老师的建议 · {offer.goal}<ArrowRight size={18}/></button>}
    {editing ? <form className="sheet" onSubmit={e => {e.preventDefault(); void save();}} onChange={() => setDirty(true)}>
      <h2>{proposed?'老师拟的草案，等你确认':current?'调整学习计划':inNotes?'这段时间，你想学会什么？':'定下每周安排'}</h2>
      <label>关联课程<select value={draft.lessonId || courses?.currentId || ''} onChange={e => setDraft({...draft, lessonId:e.target.value})}>
        {courses?.items.map(item => <option key={item.id} value={item.id} title={item.goal}>
          {courseLabel(item, courses.items)}
        </option>)}
      </select></label>
      <label>学习目标<input required maxLength={180} value={draft.goal} onChange={e => setDraft({...draft,goal:e.target.value})} placeholder="也可以用《篇名》指定新篇目" /></label>
      {inNotes ? <details className="plan-times">
        <summary>{weekly(draft.days) || '选择学习时间'} · 每次 {draft.minutes || '—'} 分钟</summary>
        {schedule}
      </details> : schedule}
      <div className="folio__actions">
        <button className="sh-btn sh-btn--primary" disabled={busy || !draft.goal.trim()}>{busy?'正在保存…':'确认计划'}</button>
        {transferButton}
        {current && <button type="button" onClick={() => {setEditing(false);setProposed(false);setError('');}}>取消</button>}
      </div>
    </form> : current && <>
      <section className="sheet">
        {inNotes && <p className="folio__meta">已确认 · {dateLabel(current.updatedAt)}</p>}
        {linked && courses && <p className="folio__meta">关联课程 · {courseLabel(linked, courses.items)}</p>}
        <h2>{current.goal}</h2>
        <p>{weekly(current.days)} · 每次 {current.minutes} 分钟</p>
        <p className="folio__meta">{current.paused ? '已暂停提醒' : '下次学习 · '+ (dateLabel(overview?.appointment?.at || current.nextAt) || '正在安排')}</p>
        <div className="folio__actions">
          {!inNotes && <button className="sh-btn sh-btn--primary" onClick={() => navigate(next.path)}>{next.label}<ArrowRight size={17}/></button>}
          <button onClick={() => edit(false)}>修改计划</button>
          {transferButton}
          <button disabled={busy} onClick={() => save(true)}>{current.paused?<Play size={15}/>:<Pause size={15}/>}{current.paused?'恢复':'暂停'}</button>
          {inNotes && <button onClick={() => navigate('/plan')}>完整计划<ArrowRight size={16}/></button>}
        </div>
      </section>
      {!inNotes && !current.paused && <form className="reschedule" onSubmit={e => {e.preventDefault();void reschedule();}}>
        <label><CalendarClock size={18}/>只改下一次<input type="datetime-local" required value={later} onChange={e => setLater(e.target.value)}/></label>
        <button className="sh-btn sh-btn--ghost" disabled={!later || busy}>确认改约</button>
      </form>}
    </>}
    {error && <p role="alert">{error}</p>}
    {!inNotes && history.length>0 && <details><summary>变更记录（{history.length}）</summary>
      {history.map(plan => <div key={plan.revision} className="event"><time>{dateLabel(plan.updatedAt)}</time><p>{plan.goal} · {plan.paused?'暂停':weekly(plan.days)+' · '+plan.minutes+' 分钟'}</p></div>)}
    </details>}
  </div>;
}
