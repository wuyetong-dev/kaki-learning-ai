import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import {
  ArrowLeft, ArrowRight, BookOpen, Captions, Check, ChevronRight, LoaderCircle, Maximize2,
  MessageCircleQuestion, Pause, Play, RotateCcw, Send, Volume2, VolumeX, X,
} from 'lucide-react';
import { api, type AskTurn, type FollowUp, type Lesson, type Segment, type Submission } from '../app/api';
import { dateLabel, errorText, firstLessonId, sourceLink, useStudent } from '../app/student';
import { CourseButton } from './CoursePicker';
import Board from '../features/board/Board';
import DotAvatar, { type DotState } from '../features/dot/DotAvatar';
import VoiceButton from '../features/dot/VoiceButton';
import { enterLesson, type LessonEvents } from '../features/lesson/lessonEvents';
import { useLesson } from '../features/lesson/useLesson';
import PracticeCard from '../features/practice/PracticeCard';
import './classroom.css';

function mmss(ms: number) {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return [Math.floor(seconds / 60), seconds % 60].map((n) => String(n).padStart(2, '0')).join(':');
}

export default function ClassroomPage() {
  const { lessonId = '' } = useParams();
  const { me, voice } = useStudent();
  return <LoadLesson key={`${me.id}-${voice}-${lessonId}`} lessonId={lessonId} />;
}

type LoadedLesson = { lesson: Lesson; events: LessonEvents };

function LoadLesson({ lessonId }: { lessonId: string }) {
  const {courses, refresh} = useStudent();
  const selected = useRef(courses?.currentId);
  const [search, setSearch] = useSearchParams();
  const [reviewId, setReviewId] = useState(() => search.get('review'));
  const [loaded, setLoaded] = useState<LoadedLesson | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setError('');
    async function load() {
      if (lessonId !== selected.current) {
        await api.selectCourse({id:lessonId});
        if (!active) return;
        selected.current = lessonId;
        refresh();
      }
      if (reviewId) await api.reviewLesson(lessonId, reviewId);
      if (!active) return;
      const data = await api.lesson(lessonId);
      if (!data.segments?.length) throw new Error('这节课还没有可读的讲解。');
      return data;
    }
    // 跳过同一轮已卸载的课堂，包括严格模式的首次试挂载。
    queueMicrotask(() => {
      if (!active) return;
      const events = enterLesson();
      load().then(lesson => {
        if (!active || !lesson) return;
        events.prepared();
        setLoaded({ lesson, events });
      }).catch(err => {
        if (!active) return;
        events.prepareFailed();
        setError(errorText(err));
      });
    });
    return () => { active = false; };
  }, [lessonId, attempt, reviewId, refresh]);

  useEffect(() => {
    if (loaded && search.has('review')) setSearch({}, { replace: true });
  }, [loaded, search, setSearch]);

  if (loaded) return <Stage {...loaded} onReview={() => {
    setSearch({}, { replace: true });
    setReviewId(loaded.lesson.practice.id);
    setLoaded(null);
  }} />;
  return (
    <main className="cls cls--empty">
      {!error && <LoaderCircle className="cls__spin" aria-hidden/>}
      <h1 className="sh-h2" role="status">{error ? '这节课暂时打不开' : '正在准备讲稿和练习…'}</h1>
      <p>{courses?.items.find(item => item.id === lessonId)?.title}</p>
      {error && <>
        <p role="alert">{error}</p>
        {lessonId !== firstLessonId && <CourseButton mode="upload">上传教材或原文</CourseButton>}
        <button className="sh-btn sh-btn--primary" onClick={() => setAttempt(attempt + 1)}>重新加载</button>
      </>}
      <Link to="/library">查看学习资源</Link>
      <Link to="/darya">回到首页</Link>
    </main>
  );
}

const phaseLabels = {
  ready: '准备上课', loading: '正在准备语音', playing: '正在讲解', paused: '已暂停',
  thinking: '正在思考', reading: '语音暂不可用，已切换到文字', ended: '随堂练习',
};


/** 保留整段供回读，长例子读到下一行时只滚动字幕框。 */
function LectureCaption({ segment, elapsedMs }: { segment: Segment; elapsedMs: number }) {
  const ref = useRef<HTMLParagraphElement>(null);
  const { narration, speechMarks, audioMs } = segment;
  let offset = 0;
  if (speechMarks?.length) {
    for (const mark of speechMarks) {
      if (mark.startMs > elapsedMs) break;
      const start = narration.indexOf(mark.text, offset);
      if (start >= 0) offset = start + mark.text.length;
    }
  } else if (audioMs) {
    offset = Math.round(narration.length * elapsedMs / audioMs);
  }
  useLayoutEffect(() => {
    const box = ref.current;
    const text = box?.firstChild;
    if (!box || !(text instanceof Text) || !text.length) return;
    const follow = () => {
      if (box.scrollHeight <= box.clientHeight) return;
      const range = document.createRange();
      const index = Math.max(0, Math.min(offset, text.length) - 1);
      range.setStart(text, index);
      range.setEnd(text, index + 1);
      const word = range.getBoundingClientRect();
      const bounds = box.getBoundingClientRect();
      if (word.bottom > bounds.bottom || word.top < bounds.top) {
        const lineHeight = parseFloat(getComputedStyle(box).lineHeight);
        const row = Math.floor((word.top + word.height / 2 - bounds.top) / lineHeight);
        const visible = Math.round(box.clientHeight / lineHeight);
        box.scrollTop += (row - Math.floor((visible - 1) / 2)) * lineHeight;
      }
    };
    follow();
    const observer = new ResizeObserver(follow);
    observer.observe(box);
    return () => observer.disconnect();
  }, [offset]);
  return <p ref={ref} className="cls__narration">{narration}</p>;
}

function Stage({ lesson, events, onReview }: LoadedLesson & { onReview: () => void }) {
  const { me, refresh } = useStudent();
  const player = useLesson(lesson, me.id, events);
  const { phase, cursor, seg, reply } = player;
  const [muted, setMuted] = useState(() => localStorage.getItem('kaki:quiet') === 'yes');
  const [caption, setCaption] = useState(true);
  const [listening, setListening] = useState(false);
  const [composing, setComposing] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [draft, setDraft] = useState('');
  const [submitted, setSubmitted] = useState<Submission | null>(lesson.submitted ?? null);
  const [followUp, setFollowUp] = useState<FollowUp | null>(lesson.followUp);
  const [feedback, setFeedback] = useState(lesson.feedback);
  const [search, setSearch] = useSearchParams();
  const practiceKey = `edu:practice:${me.id}:${lesson.id}`;
  const [second, setSecond] = useState(() => {
    if (!lesson.submitted || !lesson.followUp) return false;
    if (search.has('practice')) return search.get('practice') === 'next';
    try {
      return sessionStorage.getItem(practiceKey) === lesson.followUp.practice.id;
    } catch {
      return false;
    }
  });
  const activeAnswer = second && followUp ? followUp.submitted : submitted;
  const activePractice = second && followUp ? followUp.practice : lesson.practice;
  const [panel, setPanel] = useState<'outline' | 'zoom' | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const pending = phase === 'thinking';
  const playing = phase === 'playing' || phase === 'loading';
  const ended = phase === 'ended';
  const reading = phase === 'reading';
  const ready = phase === 'ready';
  const resumed = cursor.index > 0 || cursor.elapsedMs > 0;
  const last = cursor.index === lesson.segments.length - 1;
  const longQuestion = draft.length > 600;
  const attending = listening || (composing && !playing && !reply);
  const dotState: DotState = processing || pending || (reply && phase==='loading') ? 'thinking' : attending ? 'listening'
    : phase === 'playing' ? 'speaking' : phase === 'paused' ? 'paused' : 'idle';

  useEffect(() => {
    if (panel) dialog.current?.showModal();
  }, [panel]);

  async function ask(text: string) {
    const question = text.trim();
    setDraft(text);
    if (!question || text.length > 600) return;
    const answered = await player.ask(question);
    if (answered) setDraft('');
  }

  function showPanel(which: 'outline' | 'zoom') {
    if (playing) player.pause();
    setPanel(which);
  }

  function control() {
    if (pending) player.backToLesson(false);
    else if (ended && followUp?.submitted) onReview();
    else if (ended) player.replay();
    else if (playing) player.pause();
    else player.play();
  }

  function switchPractice() {
    if (!followUp) return;
    const next = !second;
    setSecond(next);
    const params = new URLSearchParams(search);
    params.set('practice', next ? 'next' : 'first');
    setSearch(params, { replace: true });
    try {
      sessionStorage.setItem(practiceKey, next ? followUp.practice.id : lesson.practice.id);
    } catch {
      // 当前题目仍可通过地址栏参数恢复。
    }
  }

  function recordAnswer(answer: Submission, following: FollowUp | null, comment: string) {
    events.submit();
    if (!second) setSubmitted(answer);
    setFollowUp(following);
    setFeedback(comment);
    refresh();
  }

  const buttonLabel = pending ? '取消提问' : ended ? '重听本课' : playing ? '暂停' : reading ? '重试语音' : '继续讲';
  const PlaybackIcon = pending ? X : ended || reading ? RotateCcw : playing ? Pause : Play;
  const status = processing ? '正在识别' : pending ? phaseLabels.thinking : attending ? '正在听你说' : reply && phase === 'playing' ? '正在回答' : phaseLabels[phase];
  const line = ended ? feedback || seg.narration : ready ? lesson.goal : reply?.answer ?? seg.narration;
  const focusTitle = lesson.preparation === 'model' ? '为你准备的重点'
    : lesson.preparation === 'local' ? '本课重点 · 预置讲解' : '本课目标';
  const captionTitle = ended ? activeAnswer ? '老师评语' : '想想再作答' : ready ? focusTitle : seg.label;
  const target = player.lookAt;
  const gaze = phase === 'playing' && target ? {
    x: Math.min(1, Math.max(0, (target.x + target.w / 2) / lesson.boardSize.w)),
    y: Math.min(1, Math.max(0, (target.y + target.h / 2) / lesson.boardSize.h)),
  } : null;
  const board = (
    <Board
      size={lesson.boardSize}
      elements={player.elements}
      freshIds={player.fresh}
      pointer={player.pointer}
      reading={phase === 'playing' && player.focus ? target : undefined}
      paused={phase !== 'playing'}
      enlarged={panel === 'zoom'}
    />
  );

  return (
    <main className="cls">
      <header className="cls__top">
        <Link className="cls__back" to="/darya" aria-label="离开课堂" title="返回首页">
          <ArrowLeft size={20} />
        </Link>
        <h1>{lesson.title}</h1>
        <span className="cls__chapter">{seg.label}</span>
        <span className="cls__state" role="status">{status}</span>
        <button className="cls__sideBtn" onClick={() => showPanel('outline')} aria-haspopup="dialog" disabled={listening || pending}>
          <BookOpen size={18} />本课重点
        </button>
        {player.elements.length > 0 && (
          <button className="cls__zoomBtn" onClick={() => showPanel('zoom')} disabled={listening || pending} aria-label="放大板书" title="放大板书">
            <Maximize2 size={18} />
          </button>
        )}
      </header>

      <div className="cls__dot">
        <DotAvatar levelRef={player.levelRef} articulation={player.articulation} state={dotState} gaze={gaze}
          point={player.point} present={player.present} approach={player.approach && !reply}
          expression={ended ? activeAnswer ? activeAnswer.correct ? 'praise' : 'coach' : 'ask'
            : reply ? 'answer' : 'explain'} />
      </div>
      <span className="study-sign" aria-hidden>柿子智学</span>
      <audio ref={player.audioRef} muted={muted} preload="auto" />

      <div className="cls__stage">
        <div className="cls__surface">
          {panel !== 'zoom' && board}
          {ready && (
            <div className={`cls__gate${resumed && player.elements.length ? ' is-resume' : ''}`}>
              <h2 className={!resumed && lesson.title.length > 8 ? 'is-long' : undefined}>{resumed ? '上次停在这里' : lesson.title}</h2>
              <p>{resumed ? seg.label : [lesson.dynasty, lesson.author].filter(Boolean).join(' · ') || lesson.topicTitle}
                {lesson.localVoice && ' · 本机朗读'}</p>
              <button className="sh-btn sh-btn--primary" onClick={player.play} disabled={listening}>
                <Play size={18} fill="currentColor" />
                {resumed ? '接着讲' : '开始上课'}
              </button>
            </div>
          )}
          {ended && (
            <PracticeCard
              key={activePractice.id}
              lesson={lesson}
              studentId={me.id}
              firstAnswer={submitted}
              followUp={followUp}
              second={second}
              onSwitch={switchPractice}
              onSubmit={recordAnswer}
            />
          )}
        </div>
      </div>

      <div className="cls__caption" aria-live="polite">
        <div className="cls__captionHead">
          <span>{reply ? (reply.source === 'model' ? '老师答疑' : '本课预置讲解') : captionTitle}</span>
          {ready && lesson.studyGuide && <button onClick={() => showPanel('outline')}>
            {lesson.studyGuide.recap ? '课前回顾' : '时间安排'} <ChevronRight size={15}/>
          </button>}
          {ended && followUp?.submitted && <button onClick={onReview} disabled={listening}>
            {lesson.id === firstLessonId ? '复习这首诗' : '复习本课'} <ArrowRight size={15} />
          </button>}
          {reply && (
            <button onClick={() => player.backToLesson(true)} disabled={listening}>回到课堂 <ArrowRight size={15} /></button>
          )}
          {pending && <button onClick={() => player.backToLesson(false)}>取消提问</button>}
          {player.unsynced && <button onClick={player.retry}>课位未同步，点此重试</button>}
        </div>
        {pending ? <p>正在思考你的问题…</p>
          : caption && !reply && !ended && !ready && !reading
            ? <LectureCaption key={seg.id} segment={seg} elapsedMs={cursor.elapsedMs} />
            : <p key={line}>{caption || reading || ready || (ended && feedback) ? line : '字幕已关闭'}</p>}
        {reading && !reply && (
          <div className="cls__read">
            <button disabled={!cursor.index || listening} onClick={() => player.readFrom(cursor.index - 1)}>上一段</button>
            <button disabled={listening} onClick={() => player.next(true)}>
              {last ? '开始练习' : '下一段'} <ArrowRight size={14} />
            </button>
          </div>
        )}
      </div>

      <div className="cls__desk">
        <div className="cls__bar">
          {!ready && (
            <button className="cls__play" onClick={control} aria-label={buttonLabel} title={buttonLabel} disabled={listening}>
              <PlaybackIcon size={20} fill={playing || (!pending && !ended && !reading) ? 'currentColor' : 'none'} />
            </button>
          )}
          <span className="cls__clock sh-num">{mmss(player.spentMs)}</span>
          <div className="cls__ticks" role="img" aria-label={`第 ${cursor.index + 1} 段，共 ${lesson.segments.length} 段`}>
            {lesson.segments.map((segment, i) => (
              <span key={segment.id} className={cursor.done || i < cursor.index ? 'is-done' : i === cursor.index ? 'is-now' : ''} />
            ))}
          </div>
          <span className="cls__prog sh-num">{cursor.index + 1} / {lesson.segments.length} 段</span>
          <button className="cls__icon" onClick={() => {
            localStorage.setItem('kaki:quiet', muted ? 'no' : 'yes');
            setMuted(!muted);
          }} aria-label={muted ? '打开声音' : '静音'} title={muted ? '打开声音' : '静音'}>
            {muted ? <VolumeX size={20} /> : <Volume2 size={20} />}
          </button>
          <button className="cls__icon" onClick={() => setCaption(!caption)} aria-pressed={caption} aria-label="字幕"
            title="字幕" disabled={reading || ready}>
            <Captions size={21} />
          </button>
        </div>
        <div className="cls__compose">
          <VoiceButton className="cls__mic"
            onStart={() => { player.pause(true); setListening(true); }}
            onProcessing={setProcessing}
            onEnd={() => setListening(false)}
            onText={(text) => { if (draft.trim()) setDraft(draft + text); else void ask(text); }}
            disabled={pending}
          />
          <div className="cls__input">
            {pending ? <LoaderCircle size={19} className="cls__spin" /> : <MessageCircleQuestion size={19} />}
            <input
              value={draft}
              onFocus={() => { player.pause(true); setComposing(true); }}
              onBlur={() => setComposing(false)}
              onChange={(e) => { if (playing) player.pause(true); setDraft(e.target.value); }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.nativeEvent.isComposing) void ask(draft);
              }}
              placeholder="有疑问，随时打断老师…"
              disabled={pending || listening}
              aria-label="向 DOT 提问"
            />
            <button className="sh-btn" onClick={() => ask(draft)} disabled={!draft.trim() || pending || listening || longQuestion}>
              <Send size={16} />提问
            </button>
          </div>
          {(player.error || longQuestion) && <p className="cls__error" role="alert">
            {longQuestion ? '请把问题精简到 600 字以内。' : player.error}
          </p>}
        </div>
      </div>

      {panel && (
        <dialog ref={dialog} onClose={() => setPanel(null)} className={`cls__panel cls__${panel}`}
          onClick={(e) => { if (e.target === dialog.current) dialog.current?.close(); }}
          aria-label={panel === 'zoom' ? '放大板书' : '本课重点'}>
          <div className="cls__panelBody">
            <header>
              <h2>{panel === 'zoom' ? '课堂板书' : '本课重点'}</h2>
              <button onClick={() => dialog.current?.close()} aria-label="关闭"><X size={22} /></button>
            </header>
            {panel === 'zoom' ? (
              <>
                <div className="cls__scroll"><div className="cls__zoomInner">{board}</div></div>
                <p>{line}</p>
              </>
            ) : <Outline lesson={lesson} index={cursor.index} done={cursor.done} answer={player.lastAnswer} />}
          </div>
        </dialog>
      )}
    </main>
  );
}

function StudyGuide({guide}: {guide: NonNullable<Lesson['studyGuide']>}) {
  const {minutes, recap, check} = guide;
  const part = (share: number) => Math.round((minutes || 0) * share);
  const review = part(.1);
  const ask = part(.15);
  const practice = part(.25);
  const read = (minutes || 0) - review * 2 - ask - practice;
  return <section className="cls__guide">
    {recap && <>
      <h3>课前回顾 · {dateLabel(recap.at)}</h3>
      <p>{recap.title}</p>
      <p>{recap.prompt}</p>
      <details>
        <summary>回看我的作答和评语</summary>
        <blockquote>{recap.answer}</blockquote>
        <p>{recap.explain}</p>
      </details>
    </>}
    {minutes && minutes >= 10 && <>
      <h3>时间建议 · {minutes} 分钟</h3>
      <p>{recap ? '回顾' : '预读'} {review} 分钟，阅读和听讲 {read} 分钟，提问和思考 {ask} 分钟，独立练习 {practice} 分钟，核对讲评 {review} 分钟。</p>
    </>}
    {check && <p><strong>课后自查</strong> · {check}</p>}
  </section>;
}

function Outline({ lesson, index, done, answer }: {
  lesson: Lesson; index: number; done: boolean; answer: AskTurn | null;
}) {
  return (
    <div className="cls__details">
      <p>{lesson.goal}</p>
      {lesson.sourceNote && <p className="cls__source">{lesson.sourceNote}</p>}
      {lesson.studyGuide && <StudyGuide guide={lesson.studyGuide}/>}
      {answer && (
        <section className="cls__ask">
          <h3>{answer.question}</h3>
          <p>{answer.answer}</p>
          <small>{answer.source === 'model' ? '老师的回答' : '本课预置讲解'}</small>
          {answer.citations.map((c) => (
            <Link key={c.chunkId} className="cls__cite"
              to={`/library?rid=${encodeURIComponent(c.resourceId)}&chunk=${encodeURIComponent(c.chunkId)}`}>
              <span>{c.title}{c.ord ? ` · 第 ${c.ord} 段` : ''}</span>
              <ChevronRight size={16} />
            </Link>
          ))}
        </section>
      )}
      <ol className="cls__outline">
        {lesson.segments.map((segment, i) => (
          <li key={segment.id} className={done || i < index ? 'is-done' : i === index ? 'is-now' : ''}>
            <span>{i + 1}</span>{segment.label}
            {(done || i < index) && <Check size={17} />}
          </li>
        ))}
      </ol>
      <h3>本课资料</h3>
      {lesson.materials.map(m => {
        const url = sourceLink(m.url);
        const kind = m.kind === '检索入口' ? '前往检索' : m.kind;
        const row = <><span>{m.title}<small>{[kind,m.source || m.meta].filter(Boolean).join(' · ')}</small></span>
          <ChevronRight size={18}/></>;
        return url
          ? <a key={m.id} className="cls__mat" href={url} target="_blank" rel="noopener noreferrer">{row}</a>
          : <Link key={m.id} className="cls__mat" to={`/library?rid=${encodeURIComponent(m.id)}`}>{row}</Link>;
      })}
      <CourseButton mode="upload">上传材料开新课 <ArrowRight size={15}/></CourseButton>
    </div>
  );
}
