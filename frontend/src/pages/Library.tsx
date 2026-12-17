import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowLeft, ArrowRight, ArrowUpRight, BookOpen, ChevronRight, FileText, FileUp, NotebookPen, Search, Video, X } from 'lucide-react';
import { api, type LearnPage, type ResourceDetail, type ResourceItem, type SearchHit } from '../app/api';
import { startAction } from '../app/telemetry';
import { errorText, firstLessonId, lessonAction, sourceLink, useStudent } from '../app/student';
import { CourseButton, PreparationStatus } from './CoursePicker';
import './library.css';

function readingLink(params: URLSearchParams, resourceId: string, chunkId?: string) {
  const next = new URLSearchParams(params);
  next.set('rid', resourceId);
  if (chunkId) next.set('chunk', chunkId);
  else next.delete('chunk');
  return { search: next.toString() };
}

// 资料库的「炼字判断」只对应基础课里比较「到」与「绿」的那一道题。
const basePracticeId = 'p-dao-vs-lv';

function basePracticePending(learn: LearnPage) {
  return learn.position.done && learn.practiceId === basePracticeId && !learn.submission;
}

function readingSuggestion(learn: LearnPage) {
  const { position, submission, followUp, topicTitle } = learn;
  const latest = followUp?.submitted ?? submission;
  const independent = latest?.correct && !latest.usedHint;
  let stage = position.updatedAt ? '随课阅读' : '课前预读';
  if (position.done) stage = '课后阅读';
  if (latest) stage = independent ? '延伸阅读' : '练习回看';

  if (topicTitle === '借景抒情') {
    return independent
      ? {id:'r-hongmai', ord:1, stage, reason:'把「又」和「何时」连起来读。春天回来了，诗人还在等什么？'}
      : {id:'r-jiangyi', ord:4, stage, reason:'再读最后一句。诗人看见什么，又借眼前的景物问出了怎样的心事？'};
  }
  if (topicTitle === '远近与归心') {
    return independent
      ? {id:'r-jiangyi', ord:4, stage, reason:'钟山似乎离得很近。读到末句，诗人为什么还要问「何时」？'}
      : {id:'r-jiangyi', ord:2, stage, reason:'读前两句，画出船、两岸和钟山的位置，再圈出写距离的词。'};
  }
  if (topicTitle === '读出节奏') {
    return {
      id:'r-hongmai', ord:1, stage,
      reason:independent
        ? '慢慢读出「何时」，再把这两个字轻轻带过。哪种读法更能听出盼归的心情？'
        : '试着把每句分成三拍，听一听，停顿前后的意思都完整吗？',
    };
  }
  if (independent) {
    return {
      id:'r-hongmai', ord:3, stage,
      reason:'换到黄庭坚笔下，把「抱」「占」「用」分别放回诗句，想想他为什么舍「抱」而取「用」。',
    };
  }
  if (latest) {
    if (latest.practiceId?.startsWith('p-you-vs-zheng')) {
      return {id:'r-jiangyi', ord:4, stage, reason:'把「又」和「何时」连起来读。春天又来了，诗人等的是什么？'};
    }
    return {
      id:'r-jiangyi', ord:3, stage,
      reason:'读完这段，闭上眼想一想。风吹过江岸，和风吹绿江岸，眼前的画面有什么不同？',
    };
  }
  if (basePracticePending(learn)) {
    return {
      id: 'r-lianxi', ord: 1, stage: '课后练习',
      reason: '《泊船瓜洲》已经读完了。试着把初稿和定稿放在一起，再回课堂提交你的判断。',
    };
  }
  if (position.updatedAt) {
    return {
      id:'r-hongmai', ord:2, stage,
      reason:'看看洪迈笔下，诗人如何一步步选定了「绿」。每次改字，眼前的江岸有什么不同？',
    };
  }
  return {
    id:'r-hongmai', ord:1, stage,
    reason: '初读《泊船瓜洲》，先在诗里找到三个地名。诗人身在何处，心又在何处？',
  };
}

function useReading(id: string) {
  const [data, setData] = useState<ResourceDetail | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setError('');
    setData(null);
    if (id === '.' || id === '..') {
      setError('没有这份资料。');
      return;
    }
    api.resource(encodeURIComponent(id)).then(result => {
      if (active) setData(result);
    }).catch(reason => {
      if (active) setError(errorText(reason));
    });
    return () => { active = false; };
  }, [id, attempt]);
  return { data, error, retry: () => setAttempt(n => n + 1) };
}

function Recommendation({ suggestion }: { suggestion: ReturnType<typeof readingSuggestion> }) {
  const { data } = useReading(suggestion.id);
  const [params] = useSearchParams();
  const chunk = data?.chunks.find(c => c.ord === suggestion.ord);
  if (!data || !chunk) return null;
  return (
    <Link className="lib__suggestion" to={readingLink(params, data.id, chunk.id)}>
      <div>
        <span className="lib__stage"><BookOpen size={17} />{suggestion.stage}</span>
        <h2>{data.title}</h2>
        <p>{suggestion.reason}</p>
        <span className="lib__read">读这一段 <ArrowRight size={17} /></span>
      </div>
      <blockquote>{chunk.text}</blockquote>
    </Link>
  );
}

function Highlight({ text, query }: { text: string; query: string }) {
  if (!query) return <>{text}</>;
  const parts = text.split(query);
  return <>{parts.map((part, i) => <span key={i}>{i > 0 && <mark>{query}</mark>}{part}</span>)}</>;
}

function Reader({ id, onRead }: { id: string; onRead: () => void }) {
  const { learn, courses, activateCourse } = useStudent();
  const navigate = useNavigate();
  const [selecting, setSelecting] = useState(false);
  const [selectionError, setSelectionError] = useState('');
  const [params, setParams] = useSearchParams();
  const { data, error, retry } = useReading(id);
  const next = lessonAction(learn, data?.lessonId || (id.startsWith('r-') ? firstLessonId : undefined));
  const url = sourceLink(data?.url);
  const selected = params.get('chunk');
  const query = params.get('q')?.trim() ?? '';
  const heading = useRef<HTMLHeadingElement>(null);
  const chunks = data?.chunks ?? [];
  const focused = chunks.find(c => c.id === selected);

  async function startPublicLesson() {
    if (!data?.publicCourse || !courses || selecting) return;
    setSelecting(true);
    setSelectionError('');
    try {
      const selected = await api.selectCourse({
        course:data.publicCourse, title:data.publicChapter || data.publicCourse,
        major:courses.major, level:courses.level, goal:'',
      });
      activateCourse(selected);
      navigate('/courses');
    } catch (err) {
      setSelectionError(errorText(err));
      setSelecting(false);
    }
  }

  useEffect(() => {
    if (!data) return;
    onRead();
    const target = focused ? document.getElementById('chunk-' + focused.id) : heading.current;
    target?.focus({ preventScroll: true });
    if (focused) target?.scrollIntoView({ block: 'center' });
    else window.scrollTo(0, 0);
  }, [data, focused, onRead]);

  function close() {
    const next = new URLSearchParams(params);
    next.delete('rid');
    next.delete('chunk');
    setParams(next, { replace: true });
  }

  return (
    <section className="lib lib__reader">
      <div className="lib__toolbar">
        <button className="lib__close" onClick={close} aria-label="关闭资料，返回学习资源">
          <ArrowLeft size={18} /> 学习资源
        </button>
        {data?.publicCourse && !data.lessonId
          ? <button disabled={!courses || selecting} onClick={startPublicLesson}>
              {selecting ? '正在选课…' : '选课并备课'}<ArrowRight size={17}/>
            </button>
          : data && <Link to={next.path}>{next.label} <ArrowRight size={17}/></Link>}
      </div>
      {selectionError && <p className="lib__status" role="alert">{selectionError}</p>}
      {error && <p className="lib__status" role="alert">{error} <button onClick={retry}>重试</button></p>}
      {!data && !error && <p className="lib__status" role="status">正在打开正文…</p>}
      {data && (
        <article className="lib__detail">
          <header>
            <p className="lib__stage">{[data.publicCourse, data.publicChapter, data.kind].filter(Boolean).join(' · ')}
              {chunks.length > 0 && ' · ' + chunks.length + ' 段'}</p>
            <h1 ref={heading} tabIndex={-1}>{data.title}</h1>
            <p className="lib__source">{data.source || '来源待核实'}</p>
            {url && <a className="lib__read" href={url} target="_blank" rel="noopener noreferrer">
              {externalLabel(data.kind)}<ArrowUpRight size={16}/></a>}
            {!url && id === 'r-hongmai' && <a className="lib__read"
              href="https://www.shidianguji.com/book/NGJ89241199901937038680/chapter/1lui0s91pdssp"
              target="_blank" rel="noopener noreferrer">对读《容斋续笔》卷八 · 识典古籍<ArrowRight size={16}/></a>}
          </header>
          {selected && !focused && <p role="status">暂时找不到引用的段落，已打开当前可读的正文。</p>}
          {!chunks.length && !url && <p className="lib__status">这份资料暂时没有可读的正文。</p>}
          {chunks.map(chunk => (
            <section key={chunk.id} id={'chunk-' + chunk.id} tabIndex={-1}
              className={'lib__chunk' + (focused === chunk ? ' is-focus' : '')}>
              <span className="lib__ord" aria-label={'第 ' + chunk.ord + ' 段'}>{chunk.ord}</span>
              <p><Highlight text={chunk.text} query={query}/></p>
            </section>
          ))}
          {id === 'r-lianxi' && learn && basePracticePending(learn) &&
            <Link className="lib__read" to={next.path}>去课堂作答 <ArrowRight size={16} /></Link>}
          <footer>{data.license || '授权情况待核实'}</footer>
        </article>
      )}
    </section>
  );
}

function externalLabel(kind: string) {
  if (kind === '检索入口') return '前往检索';
  return kind === '教学视频' ? '观看视频' : '查看原文';
}

function Catalog({ onRead }: { onRead: () => void }) {
  const [params, setParams] = useSearchParams();
  const { learn, courses, course, preparing } = useStudent();
  const [items, setItems] = useState<ResourceItem[] | null>(null);
  const [matches, setMatches] = useState<SearchHit[]>([]);
  const [error, setError] = useState('');
  const [searchError, setSearchError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [searching, setSearching] = useState(false);
  const raw = params.get('q') ?? '';
  const query = raw.trim();
  const kind = params.get('kind');
  const all = params.get('scope') === 'all';
  const selected = params.get('lesson');
  const lessonId = all ? undefined : selected || course?.id;
  const scopeCourse = selected ? courses?.items.find(item => item.id === selected) : course;
  const suggestion = learn && lessonId === firstLessonId && readingSuggestion(learn);

  useEffect(() => {
    let active = true;
    setError('');
    setItems(null);
    api.resources('',lessonId).then(result => {
      if (active) setItems(result.items);
    }).catch(reason => {
      if (active) setError(errorText(reason));
    });
    return () => { active = false; };
  }, [attempt, lessonId, course?.prepared, preparing]);

  useEffect(() => {
    setMatches([]);
    setSearchError('');
    setSearching(Boolean(query));
    if (!query) return;
    let active = true;
    const timer = window.setTimeout(() => {
      api.search(query,lessonId).then(result => {
        if (active) setMatches(result.hits);
      }).catch(reason => {
        if (active) setSearchError(errorText(reason));
      }).finally(() => {
        if (active) setSearching(false);
      });
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [query, attempt, lessonId, course?.prepared, preparing]);

  function filter(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (key === 'scope') next.delete('kind');
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }

  const categories = Array.from(new Set(items?.map(item => item.kind)));
  const results = (items ?? []).flatMap(item => {
    if (kind && item.kind !== kind) return [];
    const hits = query ? matches.filter(hit => hit.resourceId === item.id) : [];
    const metadata = [item.title, item.meta, item.kind, item.source].join(' ').toLowerCase();
    if (!hits.length && !metadata.includes(query.toLowerCase())) return [];
    return [{ item, hits }];
  });

  return (
    <section className="lib">
      <header className="lib__heading">
        <h1>学习资源</h1>
        <div className="lib__search" role="search">
          <Search size={18} />
          <input value={raw} onChange={event => filter('q',event.target.value)}
            placeholder="搜索标题、出处或正文" aria-label="搜索资料" maxLength={120} />
          {raw && <button aria-label="清空搜索" onClick={() => filter('q','')}><X size={17}/></button>}
        </div>
      </header>
      <div className="lib__scope">
        <button aria-pressed={!all} onClick={() => filter('scope','')}>本课 · {scopeCourse?.title || '正在读取'}</button>
        <button aria-pressed={all} onClick={() => filter('scope','all')}>全部课程</button>
        <CourseButton mode="upload"><FileUp size={17}/>上传材料</CourseButton>
      </div>
      {!all && lessonId === course?.id && <PreparationStatus/>}
      {!query && !kind && suggestion && items?.some(item => item.id === suggestion.id) &&
        <Recommendation key={suggestion.id} suggestion={suggestion}/>}
      <nav className="lib__tabs" aria-label="资料类型">
        {['', ...categories].map(category => (
          <button key={category} aria-pressed={(kind ?? '') === category} onClick={() => filter('kind',category)}>
            {category || '全部'}
          </button>
        ))}
      </nav>
      {(error || searchError) && <p role="alert" className="lib__status">
        {error || '正文检索暂时不可用。' + searchError} <button onClick={() => setAttempt(n => n+1)}>重试</button>
      </p>}
      {!error && (!items || searching) && <p role="status" className="lib__status">
        {searching ? '正在检索正文…' : '正在读取资料…'}
      </p>}
      {items && !error && !searching && <>
        {!results.length && !searchError && <p className="lib__status" role="status">
          {items.length ? '没有找到匹配的资料。' : '暂时没有可用的学习资料。'}
          {items.length > 0 && <button onClick={() => {
            const next = new URLSearchParams(params);
            next.delete('q');
            next.delete('kind');
            setParams(next, {replace:true});
          }}>查看全部</button>}
        </p>}
        <ul className="lib__list">
          {results.map(({ item, hits }) => {
            const url = item.kind === '教学视频' || item.kind === '检索入口' ? sourceLink(item.url) : undefined;
            const Icon = resourceIcons[item.kind] || FileText;
            const row = <>
              <span className="lib__icon"><Icon size={22} strokeWidth={1.6}/></span>
              <span>
                <strong><Highlight text={item.title} query={query} /></strong>
                <small>{item.source || '来源待核实'} · {item.kind}</small>
              </span>
              <span className="lib__meta">{item.lessonId && item.lessonId !== firstLessonId ? item.category : item.meta}</span>
              {url ? <span className="lib__external">{externalLabel(item.kind)}<ArrowUpRight size={16}/></span> : <ChevronRight size={18}/>}
            </>;
            return (
              <li key={item.id}>
                {url ? <a className="lib__row" href={url} onClick={onRead} target="_blank" rel="noopener noreferrer">{row}</a>
                  : <Link className="lib__row" to={readingLink(params, item.id, hits[0]?.chunkId)}>{row}</Link>}
                {hits.map(hit => <Link key={hit.chunkId} className="lib__hit"
                  to={readingLink(params, item.id, hit.chunkId)}>
                  <span>第 {hit.ord} 段</span>
                  <span><Highlight text={hit.snippet} query={query}/></span>
                </Link>)}
              </li>
            );
          })}
        </ul>
      </>}
    </section>
  );
}

const resourceIcons = { '阅读材料': BookOpen, '练习': NotebookPen, '教学视频': Video, '检索入口': Search,
  '文件': FileText, '讲义': FileText, '笔记': FileText };

export default function LibraryPage() {
  const [params] = useSearchParams();
  const id = params.get('rid');
  const opened = useRef<() => void>();
  useEffect(() => {
    opened.current ??= startAction('read');
  }, [id]);
  const onRead = useCallback(() => {
    opened.current?.();
    opened.current = undefined;
  }, []);
  return id ? <Reader key={id} id={id} onRead={onRead}/> : <Catalog onRead={onRead}/>;
}
