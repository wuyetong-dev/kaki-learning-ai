import { useEffect, useRef, useState } from 'react';
import { ArrowRight, BookOpen, Check, Circle, Clock3, FileUp, PenLine } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { api, type RecordedAnswer } from '../app/api';
import Progress from './Progress';
import { dateLabel, lessonAction, useStudent } from '../app/student';
import { AnswerCriteria, AnswerSummary, VerseExcerpt } from '../features/practice/PracticeCard';
import { CourseButton, CourseSwitch, PreparationStatus } from './CoursePicker';
import './learn.css';

function AnswerReport({result, current}: {result:RecordedAnswer; current:boolean}) {
  const openAnswer = result.verse || result.criteria?.length;
  return <details className="sheet answer-report" open={current}>
    <summary>
      {result.verse && <span className="answer-title">《{result.verse.title}》</span>}
      {result.title || '随堂练习'} · {openAnswer ? <AnswerSummary result={result}/> : result.correct ? '答对' : '未答对'}
      <span className="folio__meta">{dateLabel(result.at)} · {result.usedHint ? '使用提示' : '独立作答'}</span>
    </summary>
    {result.verse && <VerseExcerpt verse={result.verse}/>}
    <p>{result.prompt}</p>
    {result.answer && <blockquote>我的回答 · {result.answer}</blockquote>}
    <p>{result.explain}</p>
    <AnswerCriteria criteria={result.criteria}/>
  </details>;
}

export default function LearnPage({view}: {view:'courses'|'records'}) {
  const {learn, overview, dialogue, course, refresh} = useStudent();
  const navigate = useNavigate();
  const detail = useRef<HTMLHeadingElement>(null);
  const [requested, setRequested] = useState('');
  useEffect(() => {
    if (requested && learn?.lessonId === requested && detail.current) {
      detail.current.focus({preventScroll:true});
      detail.current.scrollIntoView({block:'start'});
      setRequested('');
    }
  }, [requested, learn]);
  async function showAnswers(id: string) {
    if (id !== learn?.lessonId) {
      await api.selectCourse({id});
      refresh();
    }
    setRequested(id);
  }
  if (!learn || !overview) return <p className="folio">正在读取学习记录…</p>;

  const {submission, position, followUp, topicTitle, feedback} = learn;
  const topic = topicTitle === learn.title ? '' : topicTitle;
  const history = learn.history ?? [followUp?.submitted, submission].filter((item): item is RecordedAnswer => !!item);
  const next = lessonAction(learn);
  const enter = <button className="sh-btn sh-btn--primary" onClick={() => navigate(next.path)}>
    {next.label}<ArrowRight size={18}/>
  </button>;

  if (view === 'courses') return <article className="folio">
    <header className="course-heading">
      <h1>我的课程</h1>
      <div className="folio__actions">
        <CourseButton><BookOpen size={17}/>课程目录</CourseButton>
        <CourseButton mode="custom"><PenLine size={17}/>自选篇目</CourseButton>
        <CourseButton mode="upload"><FileUp size={17}/>上传材料</CourseButton>
      </div>
    </header>
    <CourseSwitch/>
    <section className="course">
      <p>{[...new Set([course?.major, course?.level, course?.course || overview.current.domain, topic].filter(value => value && value !== learn.title))].join(' · ')}</p>
      <h2>{overview.current.title}</h2>
      {overview.current.author && <p>{overview.current.author}</p>}
      <p>{overview.current.goal}</p>
      {enter}
    </section>
    <PreparationStatus/>
    <div className="folio__actions">
      <h2>学习安排</h2>
      {position.updatedAt && <p>{position.done?'已读完':'上次读到「'+position.segmentLabel+'」'} · {dateLabel(position.updatedAt)}</p>}
    </div>
    <ol className="course-path">{learn.path.map(item =>
      <li key={item.id} data-progress={item.state}>
        <b>{item.state==='done'?<Check size={20}/>:<Circle size={16}/>}{item.title}</b><p>{item.note}</p>
      </li>)}</ol>
    {feedback && <p className="lesson-feedback">{feedback}</p>}
    <div className="folio__actions">
      <button onClick={() => navigate('/library')}>阅读课内资料<ArrowRight size={15}/></button>
      {course?.uploaded && !course.materialSection && <button onClick={() => navigate('/plan?semester=1&material=' + encodeURIComponent(course.id))}>
        按材料分天学<ArrowRight size={15}/>
      </button>}
      <button onClick={() => navigate('/plan')}>{overview.appointment && overview.appointment.lessonId === learn.lessonId ? '下次学习 · '+dateLabel(overview.appointment.at) : '学习计划'}<ArrowRight size={15}/></button>
    </div>
  </article>;

  return <article className="folio">
    <h1>学习记录</h1>
    <Progress showAnswers={showAnswers}/>
    <CourseSwitch/>
    {!position.updatedAt && !history.length && <p>还没有上课记录。</p>}
    <div className="folio__actions">
      <h2 ref={detail} tabIndex={-1} className="answer-heading">{learn.title}{topic && ' · ' + topic}</h2>
      {enter}
    </div>
    {position.updatedAt && <div className="event">
      <time><Clock3 size={16}/> {dateLabel(position.updatedAt)}</time>
      <p>{position.done ? '已讲完' : '上次读到「' + position.segmentLabel + '」'}</p>
    </div>}
    {feedback && <p className="lesson-feedback"><strong>老师评语</strong> {feedback}</p>}
    {history.map(result => <AnswerReport key={result.id} result={result}
      current={result.id === submission?.id || result.id === followUp?.submitted?.id}/>)}
    {!!dialogue?.history.length && <details><summary>最近的课堂与会面对话</summary>
      {dialogue.history.map((line,index) => <div className="event" key={index}>
        <time>{dateLabel(line.at)} · {line.role==='user'?'我':line.source==='local'?'本地讲解':'老师'}</time><p>{line.text}</p>
      </div>)}
    </details>}
  </article>;

}
