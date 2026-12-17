import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, CalendarX2, Clock3, Pause, Pencil, Play } from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api, type Courses, type Semester, type SemesterPlan, type SemesterSession } from '../app/api';
import { classroomLink, errorText, useStudent } from '../app/student';
import { expectToday, startAction } from '../app/telemetry';
import SemesterEditor from './SemesterEditor';
import SemesterDays from './SemesterDays';
import { addDays, dateName, lastDay, todayDate } from './semesterDates';

const kinds = {learn:'新课', review:'复习', catchup:'补学'};
const states = {planned:'待上课', started:'学习中', done:'已听讲', missed:'已错过', skipped:'已跳过', continued:'已转入补学'};
const assessments = {pending:'待做迁移题', mastered:'初步掌握', support:'还需巩固', review:'待独立复习'};

function initialPlan(source?: Partial<SemesterPlan>, courses?: Courses | null): SemesterPlan {
  const today = todayDate();
  const offset = (new Date(today + 'T00:00:00').getDay() + 6) % 7;
  const start = addDays(today, -offset);
  return {
    goal:source?.goal, deadline:source?.deadline, daysOff:source?.daysOff,
    start:source?.start || start, weeks:source?.weeks || 16, minutes:source?.minutes || 30,
    major:source?.major || courses?.major || '', level:source?.level || courses?.level || '',
    courses:(source?.courses || []).map(item => ({
      course:item.course, level:item.level || 'normal', objectives:item.objectives, material:item.material,
      chapters:item.chapters?.length ? item.chapters :
        courses?.catalog.find(template => template.course === item.course)?.chapters || [],
    })),
    free:source?.free || [], busy:source?.busy || [],
  };
}

function mergeSuggestion(plan: SemesterPlan, suggestion: Partial<SemesterPlan>): SemesterPlan {
  const changedGoal = suggestion.goal !== undefined && suggestion.goal.trim() !== plan.goal?.trim();
  const proposed = suggestion.courses?.length ? suggestion.courses : undefined;
  return {
    ...plan, ...suggestion,
    courses:(proposed || plan.courses).map(item => {
      const current = plan.courses.find(course => course.course === item.course);
      return {
        ...current, ...item, material:item.material,
        chapters:item.chapters?.length ? item.chapters : current?.chapters || [],
        objectives:proposed && item.objectives || (changedGoal ? undefined : current?.objectives),
      };
    }),
  };
}

function scheduledSessions(data: Semester) {
  const daysOff = new Set(data.plan?.daysOff);
  return data.sessions.filter(item => !daysOff.has(item.at.slice(0, 10)) ||
    (item.state !== 'started' && item.state !== 'planned'));
}

function activeDate(data: Semester) {
  const today = todayDate();
  if (!data.plan) return today;
  const first = data.plan.start, last = lastDay(data.plan);
  const sessions = scheduledSessions(data);
  const current = sessions.find(item => item.at.startsWith(today) && (item.state === 'started' || item.state === 'planned'));
  const next = current || sessions.find(item => item.state === 'planned' && item.at.slice(0, 10) >= today)
    || sessions.find(item => item.state === 'started');
  const day = next?.at.slice(0, 10) || today;
  return day < first ? first : day > last ? last : day;
}

export default function SemesterPage({seed, fallback}: {seed?: Partial<SemesterPlan>; fallback?: Partial<SemesterPlan>}) {
  const {me, setMe, courses, dialogue, refresh} = useStudent();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const materialId = params.get('material');
  const requestedDate = params.get('day');
  const [saved, setSaved] = useState<Semester>();
  const [draft, setDraft] = useState<SemesterPlan>();
  const [preview, setPreview] = useState<Semester>();
  const confirmPreview = useRef<() => void>();
  const [attempt, setAttempt] = useState(0);
  const [date, setDate] = useState(todayDate);
  const [ending, setEnding] = useState(false);
  const [moving, setMoving] = useState<SemesterSession>();
  const [at, setAt] = useState('');
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const feedback = useRef<HTMLDivElement>(null);
  const top = useRef<HTMLDivElement>(null);
  const mounted = useRef(false);
  const schedule = preview || saved;
  const plan = schedule?.plan;
  const suggestion = saved?.suggestion || (!saved?.plan ? dialogue?.semester : undefined);

  useEffect(() => {
    mounted.current = true;
    let active = true;
    void Promise.all([api.semester(), materialId ? api.materialPlan(materialId) : undefined]).then(([data, proposal]) => {
      if (!active) return;
      if (proposal) {
        if (data.revision !== proposal.revision) throw new Error('课表已经更新，请刷新后再加入材料。');
        setDraft(proposal.plan);
        setNotice(data.plan ? '已带入现有计划，确认前可调整这份材料的学习天数和空闲时间。'
          : '已按上传材料预填计划。请核对学习天数、完成日期和空闲时间。');
      }
      setSaved(data);
      const requested = requestedDate && data.sessions.some(item => item.at.startsWith(requestedDate + 'T'));
      setDate(requested && requestedDate ? requestedDate : activeDate(data));
    }).catch(err => { if (active) setError(errorText(err)); });
    return () => {
      active = false;
      mounted.current = false;
    };
  }, [attempt, materialId, requestedDate]);

  useEffect(() => {
    if (error) feedback.current?.scrollIntoView({block:'nearest'});
  }, [error]);

  useEffect(() => {
    if (!saved || !me.plan?.semester || me.plan.revision <= saved.revision || pending || draft || moving) return;
    // 在当前页处理了站内邀请后，重新获取已经顺延或跳过的课次。
    setSaved(undefined);
    setAttempt(n => n + 1);
  }, [saved, me.plan, pending, draft, moving]);

  function resetActions() {
    setError('');
    setNotice('');
    setMoving(undefined);
    setEnding(false);
  }

  function reload() {
    resetActions();
    setPreview(undefined);
    setDraft(undefined);
    setSaved(undefined);
    setAttempt(n => n + 1);
  }

  function beginEditing(source?: Partial<SemesterPlan>) {
    resetActions();
    setDraft(initialPlan(source, courses));
    setPreview(undefined);
    top.current?.scrollIntoView({block:'start'});
  }

  async function run(label: string, action: () => Promise<void>) {
    if (pending) return;
    setPending(label);
    setError('');
    setNotice('');
    try {
      await action();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setPending('');
    }
  }

  function previewPlan(input: SemesterPlan) {
    void run('正在核对空闲时间和章节…', async () => {
      const result = await api.previewSemester(input);
      if (!mounted.current) return;
      if (!result.plan) throw new Error('暂时无法排课，请检查时间和课程。');
      confirmPreview.current = startAction('plan');
      setDraft(result.plan);
      setPreview(result);
      setDate(activeDate(result));
      top.current?.scrollIntoView({block:'start'});
    });
  }

  async function apply(data: Semester, message: string) {
    if (!mounted.current) return;
    const moved = data.sessions.find(item => item.id === moving?.id);
    resetActions();
    setSaved(data);
    setPreview(undefined);
    setDraft(undefined);
    setNotice(message);
    setDate(moved?.at.slice(0, 10) || activeDate(data));
    if (materialId || requestedDate) navigate('/plan?semester=1', {replace:true});
    refresh();
    const current = await api.plans();
    if (!mounted.current) return;
    setMe({...me, plan:current.plan});
    if (!data.plan) navigate('/plan', {replace:true});
    else top.current?.scrollIntoView({block:'start'});
  }

  function changeState(action: 'pause' | 'resume' | 'end') {
    if (!saved) return;
    const labels = {pause:'计划已暂停', resume:'计划已恢复', end:'计划已结束'};
    void run('正在更新计划…', async () => {
      await apply(await api.changeSemester(saved.revision, action), labels[action]);
    });
  }

  function start(item: SemesterSession) {
    void run('正在准备课堂…', async () => {
      const done = item.at.startsWith(todayDate()) ? startAction('today') : undefined;
      const {lessonId} = await api.openSession(item.id);
      if (!mounted.current) return;
      if (done) expectToday(lessonId, done);
      navigate(classroomLink(lessonId));
    });
  }

  function move(item: SemesterSession) {
    if (!saved) return;
    void run('正在改约…', async () => {
      await apply(await api.moveSession(item.id, saved.revision, at), '上课时间已调整');
    });
  }

  function takeDayOff() {
    if (!saved) return;
    void run('正在重新安排剩余任务…', async () => {
      const changed = await api.takeDayOff(saved.revision, date);
      await apply(changed, dateName(date) + ' 已设为休息日。可在编辑计划中恢复排课。');
    });
  }

  const editing = saved && !preview && (Boolean(draft) || !saved.plan);
  const scheduled = schedule ? scheduledSessions(schedule) : [];
  const items = schedule?.sessions.filter(item => item.at.startsWith(date)) || [];
  const dayOff = plan?.daysOff?.includes(date);
  const pendingItems = dayOff ? [] : items.filter(item => item.state === 'planned' || item.state === 'started');
  const previous = plan && schedule?.sessions.filter(item => {
    const day = item.at.slice(0, 10);
    return day < plan.start || day > lastDay(plan);
  });
  const editorSource = draft || seed || suggestion || fallback;
  const busy = Boolean(pending);
  return <div className="term" ref={top}>
    {notice && <p role="status" className="folio__notice">{notice}</p>}
    {(!saved || editing && !courses) && !error && <p role="status">正在读取计划…</p>}
    {editing && courses && <SemesterEditor
      initial={draft || initialPlan(editorSource, courses)}
      preferDeadline={!editorSource?.weeks}
      suggested={Boolean(!draft && !seed && suggestion)}
      busy={busy}
      preview={previewPlan}
      cancel={saved.plan || materialId ? () => {
        resetActions();
        setDraft(undefined);
        setDate(activeDate(saved));
        if (materialId) navigate(saved.plan ? '/plan?semester=1' : '/courses', {replace:true});
      } : undefined}
    />}
    {!editing && saved && schedule && plan && <>
      <section className="term-overview">
        <div>
          <h2>{plan.goal || (preview ? '核对每日任务' : '每日任务')}</h2>
          <p className="term-deadline">
            {preview ? '预览 · ' : schedule.paused ? '计划已暂停 · ' : ''}
            完成日期 · <time dateTime={lastDay(plan)}>{dateName(lastDay(plan), true)}</time>
          </p>
          <p>{plan.courses.length} 门课 · {plan.deadline ? new Set(scheduled.map(item => item.at.slice(0,10))).size + ' 个学习日' : plan.weeks + ' 周'} · 每次 {plan.minutes} 分钟 ·
            {preview ? ' 共 ' + scheduled.length + ' 次' :
              ' 已上课 ' + scheduled.filter(item => item.state === 'done').length + ' / ' + scheduled.length + ' 次'}</p>
        </div>
        {!preview && <div className="term-tools">
          <button disabled={busy} onClick={() => beginEditing(plan)}><Pencil size={16}/>编辑计划</button>
          <button disabled={busy} onClick={() => changeState(schedule.paused ? 'resume' : 'pause')}>
            {schedule.paused ? <Play size={16}/> : <Pause size={16}/>}{schedule.paused ? '恢复' : '暂停'}
          </button>
          <button disabled={busy} onClick={() => {resetActions(); setEnding(true);}}>结束计划</button>
        </div>}
      </section>
      {!preview && suggestion && <button disabled={busy} className="term-link"
        onClick={() => beginEditing(mergeSuggestion(plan, suggestion))}>
        按最近的交流调整计划<ArrowRight size={16}/>
      </button>}
      {ending && <div className="term-confirm" role="group" aria-label="结束计划">
        <p>结束后将停止余下的任务安排，恢复原有单课计划。</p>
        <button className="sh-btn sh-btn--primary" disabled={busy} onClick={() => changeState('end')}>确认结束</button>
        <button disabled={busy} onClick={() => setEnding(false)}>取消</button>
      </div>}
      {!!schedule.warnings.length && <div className="term-warnings" role="status">
        {schedule.warnings.map((warning, i) => <p key={i}>{warning}</p>)}
        {!!plan.unplaced && plan.weeks < 30 && <button className="term-link" disabled={busy} onClick={() =>
          previewPlan({...plan, deadline:addDays(lastDay(plan), 7), weeks:plan.weeks + 1})}>
          试排到 {dateName(addDays(lastDay(plan), 7))}<ArrowRight size={16}/>
        </button>}
      </div>}
      {plan.courses.map(course => course.material && <details key={course.course} className="term-outlines"
        open={!!preview}>
        <summary>{course.course} · {course.material.sections.length} 个选段</summary>
        <div className="term-sections">{course.material.sections.map(part => {
          const slot = schedule.sessions.find(s => s.course === course.course && s.title === part.title &&
            s.kind !== 'review' && ['planned','started','done'].includes(s.state));
          return <p key={part.title}>
            <span>{slot ? dateName(slot.at.slice(0,10)) + ' ' + slot.at.slice(11,16) : '未排新课'}</span>
            <span>{part.focus && <strong>重点 · </strong>}{part.title}</span>
          </p>;
        })}</div>
      </details>)}
      {plan.courses.some(course => !course.material) && <details className="term-outlines">
        <summary>{plan.courses.filter(item => !item.material).map(item => item.course).join('、')}</summary>
        {plan.courses.filter(item => !item.material).map((item, index) => <div key={index}>
          <strong>{item.course} · {item.chapters.length} 章</strong>
          <p>{item.chapters.join('、')}</p>
        </div>)}
      </details>}
      {!!previous?.length && <details className="term-outlines">
        <summary>计划日期以外的学习记录（{previous.length}）</summary>
        {previous.map(item => <p key={item.id}>{dateName(item.at.slice(0, 10), true)} · {item.title} · {states[item.state]}</p>)}
      </details>}
      {preview && <div className="term-confirm">
        <button disabled={busy} onClick={() => beginEditing(plan)}><ArrowLeft size={16}/>返回调整</button>
        <button className="sh-btn sh-btn--primary" disabled={busy || !schedule.sessions.length}
          onClick={() => void run('正在保存计划…', async () => {
            const result = await api.saveSemester(saved.revision, plan);
            confirmPreview.current?.();
            await apply(result, '计划已确认');
          })}>确认计划<ArrowRight size={16}/></button>
        {!schedule.sessions.length && !schedule.warnings.length && <p className="folio__meta">没有排出完整课时，请增加可用时段或缩短每节课。</p>}
        {!saved.plan && me.plan && <p className="folio__meta">确认后将按每日任务发出邀请，结束后恢复单课计划。</p>}
      </div>}
      <section className="sheet term-week" aria-label="每日安排">
        <SemesterDays plan={plan} sessions={scheduled} date={date} busy={busy}
          select={day => {resetActions(); setDate(day);}}/>
        <header className="term-split term-day-heading">
          <h3>{date === todayDate() ? '今天 · ' : ''}{dateName(date)}
            {pendingItems.length > 0 && ' · ' + pendingItems.reduce((sum, item) => sum + item.minutes, 0) + ' 分钟待学'}
          </h3>
          {!preview && !schedule.paused && !dayOff && date >= todayDate() &&
            <button className="term-link" disabled={busy} onClick={takeDayOff}>
              <CalendarX2 size={16}/>这天休息，重排任务
            </button>}
        </header>
        {dayOff && <p className="folio__meta">这天已设为休息日。
          {items.some(item => item.state === 'started') && '已保留学习进度，可以自由选择是否继续。'}
        </p>}
        {!items.length && !dayOff && <p className="folio__meta">这天没有安排学习。</p>}
        {items.map(item => {
          const canStart = !preview && !schedule.paused && (item.state === 'planned' || item.state === 'started');
          const time = item.at.slice(11, 16);
          return <article key={item.id} className="term-session">
            <time dateTime={item.at}>
              <strong>{time} · {item.minutes} 分钟</strong>
            </time>
            <div>
              <p className="folio__meta">
                {item.course} · {kinds[item.kind]}
                {!preview && ' · ' + (item.assessment ? assessments[item.assessment] : states[item.state])}
              </p>
              <h3>{item.title}</h3>
              {item.objective && <p>{item.objective}</p>}
              {item.successCriteria && <p className="term-criteria"><strong>自查</strong> {item.successCriteria}</p>}
              <p className="folio__meta">{item.reason}</p>
            </div>
            {canStart && <div className="term-tools">
              <button className="sh-btn sh-btn--quiet" disabled={busy} onClick={() => start(item)}>
                {item.state === 'started' ? '继续学习' : '进入课堂'}<ArrowRight size={15}/>
              </button>
              {item.state === 'planned' && <button disabled={busy} onClick={() => {
                resetActions();setMoving(item);setAt(item.at.slice(0,16));
              }}><Clock3 size={15}/>改约</button>}
            </div>}
            {moving?.id === item.id && <form className="term-reschedule" onSubmit={event => {event.preventDefault();move(item);}}>
              <label>新的上课时间<input type="datetime-local" value={at} required disabled={busy}
                min={todayDate() + 'T00:00'} max={lastDay(plan) + 'T23:59'}
                onChange={event => setAt(event.target.value)}/></label>
              <button className="sh-btn sh-btn--primary" disabled={busy || at === item.at.slice(0,16)}>确认改约</button>
              <button type="button" disabled={busy} onClick={resetActions}>取消</button>
            </form>}
          </article>;
        })}
      </section>
    </>}
    <div className="term-feedback" ref={feedback}>
      {pending && <p role="status">{pending}</p>}
      {error && <p role="alert">{error}
        {(!saved || /已经更新|已调整|请刷新/.test(error)) && <button onClick={reload}>重新读取计划</button>}
      </p>}
    </div>
  </div>;
}
