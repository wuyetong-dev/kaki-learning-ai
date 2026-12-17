import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { api, type LearningProgress } from '../app/api';
import { classroomLink, courseLabel, dateLabel, errorText, useStudent } from '../app/student';

const levels = {
  pending: '待做迁移题', support: '还需巩固', review: '待独立复习', mastered: '初步掌握',
};
const kinds = {learn: '新课', catchup: '补学', review: '复习'};

function nextStep(item: LearningProgress) {
  const path = classroomLink(item.lessonId);
  const assessment = item.assessment;
  if (assessment?.reviewId) return {label:'复习本课', path:path + '?review=' + encodeURIComponent(assessment.reviewId)};
  if (assessment?.next) return {label: assessment.next === 'transfer' ? '做迁移题' : '做巩固题', path:path + '?practice=next'};
  return {label:item.finished ? '做随堂练习' : '继续上课', path};
}

export default function Progress({showAnswers}: {showAnswers: (id: string) => Promise<void>}) {
  const {courses, learn, overview, me} = useStudent();
  const [items, setItems] = useState<LearningProgress[]>();
  const [focus, setFocus] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const navigate = useNavigate();
  useEffect(() => {
    const controller = new AbortController();
    api.progress(controller.signal).then(data => {
      if (!controller.signal.aborted) setItems(data.items);
    }).catch(err => {
      if (!controller.signal.aborted) setError(errorText(err));
    });
    return () => controller.abort();
  }, [me.id, learn, reload]);

  async function open(id: string) {
    setBusy(true);
    setError('');
    try {
      await showAnswers(id);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  if (error) return <p role="alert">{error} <button onClick={() => { setError(''); setReload(value => value + 1); }}>刷新进度</button></p>;
  if (!items || !courses || !overview || !items.length) return null;
  const rows = items.flatMap(item => {
    const course = courses.items.find(entry => entry.id === item.lessonId);
    return course ? [{...item, course}] : [];
  });
  const practice = rows.filter(item => item.assessment?.level === 'support' || item.assessment?.level === 'review');
  const selection = focus ? practice : rows;
  const attempts = rows.reduce((sum, row) => sum + row.attempts, 0);
  const independent = rows.reduce((sum, row) => sum + row.independent, 0);
  return <section className="progress-book" aria-label="各课进度">
    <header>
      <h2>各课进度</h2>
      <p>本周学习 {overview.learner.daysThisWeek} 天 · 累计交卷 {attempts} 次，独立答对 {independent} 次</p>
    </header>
    <div role="group" aria-label="筛选学习记录">
      <button aria-pressed={!focus} onClick={() => {setFocus(false); setExpanded(false);}}>全部 {rows.length}</button>
      <button aria-pressed={focus} onClick={() => {setFocus(true); setExpanded(false);}}>需巩固或复习 {practice.length}</button>
    </div>
    {!selection.length && <p className="folio__meta">最近的作答中还没有标为需巩固或复习的课程。</p>}
    {selection.slice(0, expanded ? selection.length : 3).map(item => {
      const {course, assessment, upcoming, misses} = item;
      const next = nextStep(item);
      return <article key={item.lessonId}>
        <div className="progress-book__title">
          <h3>{courseLabel(course, courses.items)}</h3>
          <span data-level={assessment?.level}>{assessment
            ? (assessment.newRound ? '上一轮 · ' : '') + levels[assessment.level]
            : item.finished ? '已听讲' : '学习中'}</span>
        </div>
        {assessment && (assessment.newRound || item.lessonId !== learn?.lessonId) && <p>
          {assessment.focus && assessment.focus !== course.title && <b>{assessment.focus} · </b>}{assessment.feedback}
        </p>}
        {misses.length > 0 && <p>历次未答全的要点 · {misses.map(m => m.label + ' ' + m.count + ' 次').join('，')}</p>}
        {upcoming && <button className="progress-book__plan" onClick={() => navigate('/plan?semester=1&day=' + upcoming.at.slice(0,10))}>
          {dateLabel(upcoming.at)} {kinds[upcoming.kind]} · {upcoming.reason}<ArrowRight size={15}/>
        </button>}
        <footer>
          <span>{dateLabel(item.updatedAt)} · {item.attempts ? '提交 ' + item.attempts + ' 次，使用提示 ' + item.hints + ' 次' : '尚未提交练习'}</span>
          {item.attempts > 0 && <button disabled={busy} onClick={() => void open(item.lessonId)}>查看原答</button>}
          <button onClick={() => navigate(next.path)}>{next.label}<ArrowRight size={15}/></button>
        </footer>
      </article>;
    })}
    {selection.length > 3 && <button className="folio__link" onClick={() => setExpanded(!expanded)}>
      {expanded ? '收起' : '展开其余 ' + (selection.length - 3) + ' 节'}
    </button>}
  </section>;
}
