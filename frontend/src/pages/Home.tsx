import { useEffect, useRef, useState } from 'react';
import { ArrowRight, AudioLines, BookOpenText, ChevronRight, Headphones, Keyboard, LoaderCircle, Send, Square, UsersRound, VolumeX, X } from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '../app/api';
import { expectToday, startAction } from '../app/telemetry';
import { classroomLink, dateLabel, errorText, firstLessonId, lessonAction, useStudent } from '../app/student';
import DotAvatar from '../features/dot/DotAvatar';
import { useSpeech } from '../features/dot/useSpeech';
import VoiceButton from '../features/dot/VoiceButton';
import TeacherNotes from './TeacherNotes';
import { CourseButton } from './CoursePicker';
import './home.css';

function LearningRecap() {
  const {me, overview, learn, dialogue, course, courses, preparing, prepareError, prepare} = useStudent();
  const navigate = useNavigate();
  const {plan} = me;
  const {position, followUp, submission, topicTitle, feedback} = learn || {};
  const started = Boolean(position?.updatedAt || submission);
  const selected = course && course.id !== firstLessonId;
  const lastMessage = dialogue?.history.filter(line => line.role === 'user').slice(-1)[0];
  const today = overview?.today.filter(task => task.bucket === 'tonight' && !task.done) || [];

  let progress = position?.done ? '随堂练习待完成' : position?.segmentLabel;
  if (followUp?.submitted) progress = '两题都已完成';
  else if (followUp) progress = followUp.kind === 'transfer' ? '迁移练习待完成' : '巩固练习待完成';
  else if (submission) progress = '随堂练习已提交';

  let schedule = '';
  if (plan?.paused) schedule = '计划已暂停';
  else if (plan?.semester) schedule = plan.nextAt ? '下次学习 · ' + dateLabel(plan.nextAt) : '查看每日安排';
  else if (plan?.lessonId && plan.lessonId !== course?.id) {
    const planned = courses?.items.find(item => item.id === plan.lessonId);
    schedule = '下次学习 · ' + (planned?.title || plan.goal);
  }
  else if (today.length) schedule = '今天 · ' + today.map(task => task.title).join('、');
  else if (overview?.appointment) schedule = '下次学习 · ' + dateLabel(overview.appointment.at);
  else if (plan) schedule = '每次 ' + plan.minutes + ' 分钟';

  if (plan?.semester && !plan.paused && today.length) {
    return <>
      <span>今日任务 · 还有 {today.length} 节</span>
      <h2>{today[0].title}</h2>
      <p>{today[0].minutes} 分钟 · {today[0].kind === 'learn' ? '阅读材料、听讲、提问和练习' : today[0].reason}</p>
      {today.length > 1 && <p>接下来还有 {today.slice(1).map(t => t.title).join('、')}</p>}
    </>;
  }
  return <>
    <span>{submission ? '上次练习' : started ? '上次读到' : selected ? course.course || '本次学习' : plan?.semester ? '每日任务' : plan ? '我们的约定' : '上次聊到'}
      {started && topicTitle && topicTitle !== course?.title && ' · ' + topicTitle}
    </span>
    <h2>{started || selected ? course?.title || overview?.current.title : plan?.goal || lastMessage?.text}</h2>
    {selected && !started && (prepareError
      ? <button onClick={() => prepare(course.id)}>备课暂未完成，点击重试</button>
      : <p role="status">{preparing ? '老师正在备课…' : overview?.current.goal || course.goal}</p>)}
    {started && (feedback
      ? <button onClick={() => navigate('/learn')}>{progress} · 查看评语<ChevronRight size={16}/></button>
      : <p>{progress}</p>)}
    {plan && <p>{schedule}{plan.nextTask && ' · ' + plan.nextTask}</p>}
  </>;
}

export default function HomePage() {
  const {voice, setVoice, me, overview, learn, dialogue, setDialogue, course, activateCourse, preparing, prepareError} = useStudent();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const section = params.get('notes');
  const notesOpen = section !== null;
  const teacherButton = useRef<HTMLButtonElement>(null);
  const [active, setActive] = useState(false);
  const [draft, setDraft] = useState('');
  const [listening, setListening] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [waiting, setWaiting] = useState('');
  const [error, setError] = useState('');
  const input = useRef<HTMLInputElement>(null);
  const board = useRef<HTMLDivElement>(null);
  const call = useRef<AbortController>();
  const pending = useRef<{text: string; id: string}>();
  const speech = useSpeech(voice);
  const playback = useRef({voice, muted:speech.muted});
  playback.current = {voice, muted:speech.muted};
  const started = Boolean(learn?.position.updatedAt || learn?.submission);
  const hasHistory = Boolean(dialogue?.history.length);
  const canContinue = started || Boolean(me.plan) || Boolean(course && course.id !== firstLessonId);
  const next = lessonAction(learn, course?.id);
  const reply = dialogue?.reply || '';
  const speaking = speech.status === 'speaking';
  const reading = speaking || speech.status === 'loading';
  const suggestion = dialogue?.suggestion;
  const semester = me.plan?.semester || dialogue?.semester;
  const viewPlan = () => semester ? navigate('/plan?semester=1') : changeNotes('goals');
  const planLabel = dialogue?.semester ? '核对目标计划' : me.plan?.semester ? '查看每日任务' : suggestion ? '查看建议计划' : '';
  const daily = me.plan?.semester && !me.plan.paused
    ? overview?.today.find(task => task.bucket === 'tonight' && !task.done) : undefined;
  const [opening, setOpening] = useState(false);
  async function openToday() {
    if (!daily || opening) return;
    const done = startAction('today');
    setOpening(true);
    setError('');
    try {
      const {lessonId} = await api.openSession(daily.id);
      expectToday(lessonId, done);
      navigate(classroomLink(lessonId));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setOpening(false);
    }
  }
  const showSchedule = Boolean(semester && !started && (!course || course.id === firstLessonId));
  const dailyLesson = daily?.lessonId;
  const materials = dailyLesson
    ? <button onClick={() => navigate('/library?lesson=' + encodeURIComponent(dailyLesson))}>本课资料<ChevronRight size={16}/></button>
    : !daily && course && course.id !== firstLessonId && (prepareError
    ? <CourseButton mode="upload">补充材料</CourseButton>
    : <button onClick={() => navigate('/library')}>本课资料<ChevronRight size={16}/></button>);

  useEffect(() => () => call.current?.abort(), []);
  useEffect(() => {
    if (!params.has('talk')) return;
    setActive(true);
    setParams({}, {replace:true});
    window.requestAnimationFrame(() => input.current?.focus());
  }, [params, setParams]);
  useEffect(() => {
    if (board.current) board.current.scrollTop = board.current.scrollHeight;
  }, [dialogue, waiting, active, notesOpen, prepareError]);

  function changeNotes(page: string | null) {
    setParams(page ? {notes:page} : {}, {replace:true});
    if (page === null) teacherButton.current?.focus({preventScroll:true});
  }

  function talk() {
    if (notesOpen) changeNotes(null);
    setActive(true);
    window.requestAnimationFrame(() => input.current?.focus());
  }

  useEffect(() => {
    if (!notesOpen) return;
    function close(event: KeyboardEvent) {
      if (event.key !== 'Escape' || document.querySelector('dialog[open], .academy__shade')) return;
      setParams({}, {replace:true});
      teacherButton.current?.focus({preventScroll:true});
    }
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [notesOpen, setParams]);

  function start() {
    talk();
    setError('');
    if (!speech.muted && !hasHistory) void speech.play(reply);
  }

  function cancel() {
    call.current?.abort();
    speech.stop();
    setWaiting('');
    setError('');
  }

  async function send(value: string) {
    const text = value.trim();
    if (!text || !dialogue) return;
    cancel();
    setDraft('');
    setWaiting(text);
    if (!speech.muted) speech.prepare();
    const controller = new AbortController();
    call.current = controller;
    if (pending.current?.text !== text) pending.current = {text, id: crypto.randomUUID()};
    try {
      const answer = await api.talk(text, pending.current.id, controller.signal, speech.muted ? undefined : voice);
      if (controller.signal.aborted) return;
      pending.current = undefined;
      setDialogue(answer);
      if (answer.target && !answer.semester) activateCourse(answer.target);
      if (!playback.current.muted && playback.current.voice === voice) void speech.play(answer.reply, answer);
    } catch (err) {
      if (controller.signal.aborted) return;
      setError(errorText(err));
      setDraft(text);
    } finally {
      if (!controller.signal.aborted) setWaiting('');
    }
  }

  const teacher = voice === 'male' ? '先生' : '才女';
  const change = voice === 'male' ? '切换到才女' : '切换到先生';
  const state = processing || waiting ? 'thinking' : listening ? 'listening' : speaking ? 'speaking' : 'idle';
  const notice = processing ? '正在识别…' : listening ? '我在听。' : waiting ? '让我想一想…' : error || reply;
  return <section className="meeting" aria-label="与老师会面">
    <div className="meeting__portrait"><DotAvatar state={state} levelRef={speech.level} articulation={speech.articulation}
      expression={!hasHistory ? 'welcome' : reply.endsWith('？') ? 'ask' : 'explain'}/>
      <button ref={teacherButton} className="meeting__teacher" aria-label={notesOpen ? '收起老师手记' : '打开老师手记'}
        aria-expanded={notesOpen} onClick={() => changeNotes(notesOpen ? null : 'book')}>
        <span><BookOpenText size={16}/>{teacher}<ChevronRight size={14}/></span>
      </button>
    </div>
    <div className="meeting__desk" />
    <span className="study-sign" aria-hidden>柿子智学</span>
    <section className="slate" aria-label="黑板">
      <TeacherNotes section={section} change={changeNotes} talk={talk} busy={!!waiting || listening || processing}
        onClear={() => {cancel(); pending.current = undefined;}} />
      {!notesOpen && <div className="slate__inner">
        {active ? <>
          <header><span>与{teacher}交流{course && ' · ' + course.title}{preparing && ' · 备课中'}</span>
            <button title="收起对话" aria-label="收起对话" disabled={listening} onClick={() => {cancel(); setActive(false);}}><X size={22}/></button>
          </header>
          <div className="slate__log" ref={board} tabIndex={0} aria-label="对话记录">
            {!hasHistory && !waiting && <div className="slate__first">
              <p>告诉我你的专业和想学的内容</p>
              {['我是汉语言文学专业，想读《赤壁赋》。','我想在两周内读懂《师说》和《赤壁赋》，每天晚上八点学二十分钟。'].map(text =>
                <button key={text} onClick={() => {setDraft(text);input.current?.focus();}}>{text}<ChevronRight size={17}/></button>)}
            </div>}
            {dialogue?.history.map((message,i) =>
              <div className={`line line--${message.role}`} key={i}>
                <small>{message.role === 'user' ? '我' : teacher}{message.source === 'local' && ' · 本地讲解'}</small>
                <p>{message.text}</p>
              </div>)}
            {waiting && <div className="line line--user"><small>我</small><p>{waiting}</p></div>}
            {prepareError && !waiting && <p role="alert">{prepareError}</p>}
          </div>
          <div className="slate__links">
            <button onClick={viewPlan}>{planLabel || (me.plan ? '调整计划' : '一起定计划')}<ChevronRight size={16}/></button>
            {materials}
            {daily ? <button disabled={!!waiting || opening} onClick={openToday}>开始今日任务<ChevronRight size={16}/></button>
              : !showSchedule && <button disabled={!!waiting} onClick={() => navigate(next.path)}>{next.label}<ChevronRight size={16}/></button>}
          </div>
        </> : canContinue || hasHistory ? <div className="slate__today">
          <LearningRecap />
          {!!me.plan?.unplaced && !me.plan.paused && <button onClick={() => navigate('/plan?semester=1')}>
            还有 {me.plan.unplaced} 项排不进计划，调整时间<ChevronRight size={16}/>
          </button>}
          <div className="slate__actions">
            {canContinue && (!showSchedule || daily) && <button onClick={talk}><Keyboard size={17}/>继续交流</button>}
            {materials}
            <button onClick={viewPlan}>{planLabel || (me.plan ? '查看学习目标' : '定个学习目标')}<ChevronRight size={16}/></button>
          </div>
        </div> : overview && <div className="slate__opening">
          <p>{overview.current.author} 《{overview.current.title}》</p>
          <h2>春风又<em>绿</em>江南岸，<br/>明月何时照我还？</h2>
          <div className="slate__actions">
            <button onClick={() => navigate(next.path)}>读这首诗<ArrowRight size={17}/></button>
            <CourseButton>选课<ChevronRight size={16}/></CourseButton>
            <button onClick={() => changeNotes('goals')}>定个学习目标<ChevronRight size={16}/></button>
            <button className="term-opening" onClick={() => navigate('/plan?semester=1')}>按天排计划<ChevronRight size={16}/></button>
          </div>
        </div>}
      </div>}
    </section>
    <div className="meeting__speech">
      <button className="speech-play" aria-label={reading ? '停止朗读' : '朗读老师的话'} disabled={!reply || !!waiting || listening}
        onClick={() => reading ? speech.stop() : void speech.play(reply)}>
        {speech.status==='loading'?<LoaderCircle size={22}/>:speaking?<Square size={19} fill="currentColor"/>:<AudioLines/>}
      </button>
      <div key={notice} role="status" className={notice.length > 58 ? 'speech-text speech-text--long' : 'speech-text'}>
        {dialogue && !waiting && !listening && !error && dialogue.source==='local' && <small>本地讲解 · </small>}
        {notice || '正在准备见面…'}
        {speech.status==='error' && <small> 朗读暂时不可用，可点击重试。</small>}
      </div>
    </div>
    <div className="meeting__controls">
      <button title={change} aria-label={change} disabled={listening || !!waiting} onClick={() => { speech.stop(); setVoice(voice === 'male'?'female':'male'); }}><UsersRound/></button>
      <VoiceButton className="meeting__mic" disabled={!dialogue}
        onStart={() => {
          cancel();
          if (!speech.muted) speech.prepare();
          if (notesOpen) changeNotes(null);
          setActive(true);
          setListening(true);
        }}
        onProcessing={setProcessing} onEnd={() => setListening(false)}
        onText={text => { if (draft.trim()) setDraft(draft + text); else void send(text); }}/>
      <button aria-label={speech.muted?'开启自动朗读':'关闭自动朗读'} title={speech.muted?'开启自动朗读':'关闭自动朗读'} onClick={speech.toggle}>
        {speech.muted?<VolumeX/>:<Headphones/>}
      </button>
    </div>
    {active && !notesOpen ? <form className="meeting__compose" onSubmit={e => { e.preventDefault(); void send(draft); }}>
      <input aria-label="给老师留言" ref={input} value={draft} onChange={e => setDraft(e.target.value)}
        onKeyDown={e => {if(e.key==='Escape'){cancel();setActive(false);}}}
        placeholder="专业、课程或想问的问题…" maxLength={600} disabled={!!waiting || listening} />
      {waiting ? <button type="button" aria-label="停止等待" onClick={() => {setDraft(waiting);cancel();}}><Square size={17}/></button>
        : <button disabled={!draft.trim() || !dialogue || listening} aria-label="发送"><Send size={20}/></button>}
    </form> : <button className="meeting__begin" disabled={!dialogue || opening}
      onClick={() => notesOpen ? talk() : daily ? openToday() : canContinue && !showSchedule ? navigate(next.path) : start()}>
      {notesOpen ? '与老师交流' : daily ? '开始今日任务' : canContinue && !showSchedule ? next.label : active || hasHistory?'继续交流':'开始交流'}<ArrowRight/>
    </button>}
  </section>;
}
