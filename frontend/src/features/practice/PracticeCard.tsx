import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, ArrowRight, Check, Lightbulb, Pencil, RotateCcw } from 'lucide-react';
import { api, type Lesson, type Submission, type FollowUp, type Verse } from '../../app/api';
import './practice.css';

type Props = {
  lesson: Lesson;
  studentId: string | number;
  firstAnswer: Submission | null;
  followUp: FollowUp | null;
  second: boolean;
  onSwitch: () => void;
  onSubmit: (result: Submission, followUp: FollowUp | null, feedback: string) => void;
};

type Draft = { picked: string; answer: string; hint: boolean };
const blank: Draft = { picked: '', answer: '', hint: false };
const answerLimit = 600;

function getDraft(key: string): Draft {
  try {
    const value = JSON.parse(sessionStorage.getItem(key) ?? 'null');
    if (typeof value?.picked === 'string' && typeof value?.hint === 'boolean') {
      return { picked: value.picked, hint: value.hint, answer: typeof value.answer === 'string' ? value.answer : '' };
    }
  } catch {
    // 允许禁用浏览器存储的学生正常作答。
  }
  return blank;
}

export function VerseExcerpt({ verse }: { verse: Verse }) {
  return <figure className="practice-verse">
    <p>{verse.text}</p>
    <figcaption>{verse.author}《{verse.title}》</figcaption>
  </figure>;
}

export function AnswerSummary({ result }: { result: Submission }) {
  if (!result.criteria?.length) return '已评阅';
  const met = result.criteria.filter(item => item.met).length;
  if (met === result.criteria.length) return '要点齐全';
  return met ? `已写出 ${met} 个要点` : '再读一读';
}

export function AnswerCriteria({ criteria }: Pick<Submission, 'criteria'>) {
  if (!criteria?.length) return null;
  return <ul className="practice-criteria" aria-label="分项评语">
    {criteria.map(item => <li key={item.label} data-met={item.met}>
      {item.met ? <Check size={17} aria-hidden/> : <Pencil size={15} aria-hidden/>}
      <span>
        <strong>{item.label}<span className="sh-sr">{item.met ? '已说明' : '可补充'}</span></strong>{item.comment}
        {item.evidence && <small>你的原答「{item.evidence}」</small>}
      </span>
    </li>)}
  </ul>;
}

export default function PracticeCard({ lesson, studentId, firstAnswer, followUp, second, onSwitch, onSubmit }: Props) {
  const practice = second && followUp ? followUp.practice : lesson.practice;
  const submitted = second && followUp ? followUp.submitted : firstAnswer;
  const original = practice.revise ? firstAnswer?.answer : undefined;
  const open = practice.format === 'open';
  const verse = submitted?.verse ?? practice.verse;
  const nextLabel = followUp?.kind === 'transfer' ? '迁移练习' : '巩固练习';
  const storageKey = `edu:draft:${studentId}:${lesson.id}:${practice.id}`;
  const [draft, setDraft] = useState(() => {
    let saved = getDraft(storageKey);
    if (original && saved === blank) saved = { ...blank, answer: original };
    return practice.hintUsed ? { ...saved, hint: true } : saved;
  });
  const [action, setAction] = useState<'hint' | 'submit' | null>(null);
  const busy = action !== null;
  const [error, setError] = useState('');
  const sending = useRef(false);
  const restored = useRef({ submitted: !!submitted, hint: draft.hint });
  const feedback = useRef<HTMLDivElement>(null);
  const hint = useRef<HTMLParagraphElement>(null);
  const notice = useRef<HTMLParagraphElement>(null);
  const picked = submitted?.optionId ?? draft.picked;
  const answer = draft.answer.trim();
  const length = Array.from(answer).length;
  const tooLong = length > answerLimit;
  const canSubmit = open ? length > 0 && !tooLong && answer !== original : practice.options.some(option => option.id === picked);

  useEffect(() => {
    if (error) notice.current?.scrollIntoView({block:'nearest'});
    else if (open && submitted && !restored.current.submitted) feedback.current?.scrollIntoView({block:'nearest'});
    else if (draft.hint && !restored.current.hint) hint.current?.scrollIntoView({block:'nearest'});
  }, [open, submitted, draft.hint, error]);

  function change(next: Draft) {
    setDraft(next);
    setError('');
    try {
      if (next === blank) sessionStorage.removeItem(storageKey);
      else sessionStorage.setItem(storageKey, JSON.stringify(next));
    } catch {
      // 草稿留在当前页面。
    }
  }

  async function showHint() {
    if (sending.current || draft.hint || submitted) return;
    sending.current = true;
    setAction('hint');
    try {
      await api.hint(practice.id, lesson.id);
      change({ ...draft, hint: true });
    } catch {
      setError('提示暂时打不开，请重试。');
    } finally {
      sending.current = false;
      setAction(null);
    }
  }

  async function submit() {
    if (!canSubmit || submitted || sending.current) return;
    sending.current = true;
    setAction('submit');
    setError('');
    try {
      const result = await api.submit({
        lessonId: lesson.id, practiceId: practice.id, usedHint: draft.hint,
        ...(open ? { answer } : { optionId: picked }),
      });
      if (!result.ok || result.correct == null || !result.evidence?.submissionId ||
        (open && !result.answer) ||
        (second && (!result.followUp?.submitted || result.followUp.practice.id !== practice.id))) {
        throw new Error('作答回执不完整，已保留草稿，请重新提交。');
      }
      // 刷新、网络超时重试或多窗口同时交卷，均显示服务器认定的那一份。
      onSubmit({
        id: result.evidence.submissionId,
        optionId: result.optionId,
        answer: result.answer,
        verse: result.verse,
        criteria: result.criteria,
        correct: result.correct,
        usedHint: result.assisted,
        explain: result.explain ?? result.message,
        at: result.evidence.at,
      }, result.followUp, result.feedback);
      change(blank);
    } catch (err) {
      setError(err instanceof Error && /[\u4e00-\u9fff]/.test(err.message)
        ? err.message : '还没收到提交结果。你的作答已保留，请重新提交。');
    } finally {
      sending.current = false;
      setAction(null);
    }
  }

  return (
    <section className={open ? 'pr pr--open' : 'pr'} aria-labelledby="pr-title">
      <div className="pr__step">
        <span>{lesson.topicTitle} · {second ? nextLabel : '随堂一题'}</span>
        {second ? (
          <button className="pr__previous" onClick={onSwitch} disabled={busy}>
            <ArrowLeft size={15} />回看第一题
          </button>
        ) : submitted && followUp && (
          <button className="pr__next" onClick={onSwitch}>
            {followUp.submitted ? '查看第二题' : `下一题 · ${nextLabel}`}<ArrowRight size={15} />
          </button>
        )}
      </div>
      <header className="pr__head">
        {verse && <VerseExcerpt verse={verse}/>}
        <h2 id="pr-title">{practice.prompt}</h2>
      </header>
      {open && !submitted && (
        <div className="pr__write">
          <textarea rows={3} aria-label="我的回答" aria-describedby="pr-count" aria-invalid={tooLong}
            placeholder="用自己的话写下你的理解…" value={draft.answer} readOnly={busy}
            onChange={event => change({...draft, answer: event.target.value})} />
          <div>
            <span>{original ? '在原回答上补充' : practice.source === 'local' ? '预置题' : '课堂简答'}</span>
            <span id="pr-count" role={tooLong ? 'alert' : undefined}>
              {tooLong && '请精简到 600 字以内 · '}{length} / {answerLimit}
            </span>
          </div>
        </div>
      )}
      {open && submitted?.answer && <blockquote className="pr__answer">
        <strong>我的回答</strong>{submitted.answer}
      </blockquote>}
      {!open && <div className="pr__opts" role="radiogroup" aria-labelledby="pr-title">
        {practice.options.map((option) => (
          <label key={option.id} className={`pr__opt${picked === option.id ? ' is-picked' : ''}`}>
            <input
              type="radio"
              name={practice.id}
              checked={picked === option.id}
              onChange={() => change({ ...draft, picked: option.id })}
              disabled={busy || !!submitted}
            />
            <span>{option.text}</span>
          </label>
        ))}
      </div>}

      {submitted ? (
        <div className="pr__fb" ref={feedback} aria-live="polite">
          <div className="pr__verdict">
            <b className={submitted.correct ? 'is-ok' : ''}>
              {open ? <AnswerSummary result={submitted}/> : <>
                {submitted.correct ? <Check size={19} /> : <RotateCcw size={16} />}
                {submitted.correct ? '答对了' : '再想一想'}
              </>}
            </b>
            <span>{submitted.usedHint ? '使用提示' : '独立作答'} · 已提交</span>
            <Link className="pr__go" to="/learn" aria-label="查看学习记录">学习记录 <ArrowRight size={15} /></Link>
          </div>
          <p>{submitted.explain}</p>
          <AnswerCriteria criteria={submitted.criteria}/>
        </div>
      ) : (
        <>
          {draft.hint && <p ref={hint} className="pr__hintText" role="status">{practice.hint}</p>}
          {error && <p ref={notice} role="alert" className="pr__error">{error}</p>}
          <div className="pr__acts">
            <button className="pr__hint" onClick={showHint} disabled={draft.hint || busy}>
              <Lightbulb size={17} />
              {draft.hint ? '已使用提示' : action === 'hint' ? '正在打开…' : '给点提示'}
            </button>
            <button className="sh-btn sh-btn--primary" onClick={submit} disabled={!canSubmit || busy} aria-live="polite">
              {action === 'submit' ? open ? '老师正在评阅…' : '提交中…' : '提交作答'}
            </button>
          </div>
        </>
      )}
    </section>
  );
}
