import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { Bell, BookOpen, CalendarDays, ChevronRight, House, Library, Menu, MessageSquareText, NotebookPen, Settings as SettingsIcon, UserRound, X } from 'lucide-react';
import Feedback from '../product/Feedback';
import ClassroomPage from '../pages/Classroom';
import HomePage from '../pages/Home';
import PlanPage from '../pages/Plan';
import LibraryPage from '../pages/Library';
import LearnPage from '../pages/Learn';
import { api, currentVoice, type Course, type Courses, type Dialogue, type Invite, type LearnPage as Learning, type Overview, type Student, type Voice } from './api';
import { StudentContext, classroomLink, errorText, firstLessonId, lessonAction, useStudent } from './student';
import { leaveClassroom } from './telemetry';
import Account from './Account';
import Settings, { StudyWall } from './Settings';
import { readTheme, type Theme } from './theme';
import WaterLight from './WaterLight';
import './app.css';
import '../styles/base.css';

let sessionRequest: Promise<Student> | undefined;
function loadSession() {
  sessionRequest ??= api.me().finally(() => { sessionRequest = undefined; });
  return sessionRequest;
}

export default function App() {
  const [theme, setTheme] = useState(readTheme);
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme.id;
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme.color);
  }, [theme]);
  const [me, setMe] = useState<Student | null>(null);
  const [failure, setFailure] = useState(false);
  const studentId = me?.id;
  const updateStudent = useCallback((next: Student) => {
    // 切换账号后，丢弃上一个学生仍在途的计划请求。
    setMe(active => active?.id === studentId ? next : active);
  }, [studentId]);
  function connect() {
    setFailure(false);
    void loadSession().then(setMe).catch(() => setFailure(true));
  }
  useEffect(connect, []);
  if (!me) return <main className="connect">
    <div><Brand />{failure && <><p>暂时连不上学习服务</p><button className="sh-btn sh-btn--primary" onClick={connect}>重新连接</button></>}</div>
  </main>;
  return <>
    <StudyWall theme={theme}/>
    <Academy key={me.id} me={me} setMe={updateStudent} theme={theme} setTheme={setTheme}/>
  </>;
}

type AcademyProps = {
  me: Student;
  setMe: (student: Student) => void;
  theme: Theme;
  setTheme: (theme: Theme) => void;
};

function Academy({me, setMe, theme, setTheme}: AcademyProps) {
  const {pathname} = useLocation();
  const navigate = useNavigate();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [learn, setLearn] = useState<Learning | null>(null);
  const [courses, setCourses] = useState<Courses | null>(null);
  const course = courses?.items.find(item => item.id === courses.currentId);
  const [preparations, setPreparations] = useState<Record<string, {busy:boolean; error:string}>>({});
  const preparation = course && preparations[course.id];
  const [dialogue, setDialogue] = useState<Dialogue | null>(null);
  const [voice, selectVoice] = useState<Voice>(currentVoice);
  const [invites, setInvites] = useState<Invite[]>([]);
  const [panel, setPanel] = useState<'account' | 'settings' | 'bell' | 'menu' | 'feedback' | null>(null);
  const [error, setError] = useState('');
  const [noticesError, setNoticesError] = useState('');
  const [responding, setResponding] = useState(false);
  const generation = useRef({version: 0});
  const inClass = pathname.startsWith('/classroom/');
  const onHome = pathname === '/darya' || pathname === '/';

  useEffect(() => {
    if (!inClass) leaveClassroom();
  }, [inClass]);

  function setVoice(value: Voice) {
    localStorage.setItem('kaki:voice', value);
    selectVoice(value);
  }

  const refresh = useCallback(() => {
    const version = ++generation.current.version;
    void Promise.all([api.overview(), api.learn(), api.dialogue(), api.courses()]).then(([overview, learning, history, list]) => {
      if (version !== generation.current.version) return;
      if (overview.current.lessonId !== learning.lessonId || list.currentId !== learning.lessonId) {
        throw new Error('课程刚刚切换，请重新读取。');
      }
      setOverview(overview);
      setLearn(learning);
      setCourses(list);
      setDialogue(history);
      setError('');
    }).catch(err => {
      if (version === generation.current.version) setError(errorText(err));
    });
  }, []);

  function prepare(id: string) {
    if (preparations[id]?.busy) return;
    setPreparations(prev => ({ ...prev, [id]: { busy:true, error:'' } }));
    void api.prepareCourse(id).then(ready => {
      setCourses(prev => prev && {...prev, items:prev.items.map(item => item.id === id ? ready : item)});
      setPreparations(prev => ({ ...prev, [id]: { busy:false, error:'' } }));
    }).catch(err => {
      setPreparations(prev => ({ ...prev, [id]: { busy:false, error:errorText(err) } }));
    });
  }

  function activateCourse(selected: Course) {
    if (selected.id !== course?.id) {
      setLearn(null);
      setOverview(null);
    }
    setCourses(prev => ({
      currentId:selected.id, major:selected.major, level:selected.level, catalog:prev?.catalog ?? [],
      items:[selected, ...(prev?.items ?? []).filter(item => item.id !== selected.id)],
    }));
    refresh();
    if (selected.id !== firstLessonId) prepare(selected.id);
  }

  useEffect(() => {
    setPanel(null);
    if (!inClass && pathname !== '/') refresh();
    const counter = generation.current;
    return () => { counter.version++; };
  }, [pathname, inClass, refresh, me.plan?.revision, me.plan?.semester]);

  useEffect(() => {
    if (inClass || !me.plan?.semester) return;
    let active = true;
    // 交卷后排课会随学情变化，计划版本号可能仍然相同。
    void api.plans().then(({plan}) => {
      if (active && (plan?.revision !== me.plan?.revision || plan?.semester !== me.plan?.semester ||
        plan?.nextAt !== me.plan?.nextAt || plan?.lessonId !== me.plan?.lessonId || plan?.goal !== me.plan?.goal)) {
        setMe({...me, plan});
      }
    }).catch(err => { if (active) setError(errorText(err)); });
    return () => { active = false; };
  }, [inClass, pathname, me, setMe, overview?.appointment?.id]);

  useEffect(() => {
    if (inClass) return;
    let active = true;
    const poll = () => {
      if (document.hidden) return;
      void api.invites().then(({items}) => {
        if (!active) return;
        setInvites(items.filter(i => i.state === 'pending'));
        setNoticesError('');
      }).catch(err => { if (active) setNoticesError(errorText(err)); });
    };
    poll();
    const timer = window.setInterval(poll, 20000);
    document.addEventListener('visibilitychange', poll);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', poll);
    };
  }, [inClass, me.plan?.revision, me.plan?.semester]);

  useEffect(() => {
    if (panel !== 'menu' && panel !== 'bell') return;
    const close = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.stopPropagation();
      setPanel(null);
    };
    window.addEventListener('keydown', close, true);
    return () => window.removeEventListener('keydown', close, true);
  }, [panel]);

  async function respond(id: string, action: 'accepted' | 'deferred' | 'skipped') {
    setResponding(true);
    try {
      const {invite} = await api.respond(id, action);
      setInvites(prev => prev.filter(i => i.id !== id));
      setPanel(null);
      if (action === 'accepted') {
        const notice = invites.find(item => item.id === id);
        const lessonId = invite.lessonId || notice?.lessonId;
        const semester = invite.semester ?? notice?.semester;
        navigate(semester && lessonId ? classroomLink(lessonId) : lessonAction(learn, lessonId).path);
      } else refresh();
    } catch (err) {
      setNoticesError(errorText(err));
    } finally {
      setResponding(false);
    }
  }

  return <StudentContext.Provider value={{
    courses, course, prepare, activateCourse, preparing:!!preparation?.busy,
    prepareError:preparation?.error || '',
    me, voice, overview, learn, dialogue, setDialogue, setVoice, setMe, refresh, openAccount: () => setPanel('account'),
  }}>
    {inClass ? <Routes><Route path="/classroom/:lessonId" element={<ClassroomPage />} /></Routes> :
      <div className={`academy ${onHome ? 'academy--home' : ''}`}>
        {(panel === 'bell' || panel === 'menu') && <button className="academy__shade" aria-label="关闭面板" onClick={() => setPanel(null)} />}
        <Sidebar expanded={panel === 'menu'} close={() => setPanel(null)} feedback={() => setPanel('feedback')} />
        <main className="academy__content">
          <header className="academy__tools">
            <button className="academy__menu" aria-label="展开导航" onClick={() => setPanel('menu')}><Menu size={23} />柿子智学</button>
            <button aria-label="学习邀请" title="学习邀请" aria-expanded={panel === 'bell'} onClick={() => setPanel(panel === 'bell' ? null : 'bell')}>
              <Bell strokeWidth={1.7}/>{invites.length > 0 && <i>{invites.length}</i>}
            </button>
            <button aria-label="设置" title="设置" aria-haspopup="dialog" onClick={() => setPanel('settings')}>
              <SettingsIcon strokeWidth={1.7}/>
            </button>
            <button title={me.guest ? '注册或登录' : me.name} className="academy__user" aria-label="个人账户" onClick={() => setPanel('account')}>
              {me.guest ? <UserRound size={22}/> : me.name.slice(0,1)}
            </button>
          </header>
          {error && <button role="alert" className="academy__error" onClick={refresh}>{error} 点击重试</button>}
          <Routes>
            <Route path="/darya" element={<HomePage />} />
            <Route path="/plan" element={<PlanPage />} />
            <Route path="/courses" element={<LearnPage view="courses" />} />
            <Route path="/learn" element={<LearnPage view="records" />} />
            <Route path="/profile" element={<Navigate to="/darya?notes=memory" replace />} />
            <Route path="/library" element={<LibraryPage />} />
            <Route path="*" element={<Navigate to="/darya" replace />} />
          </Routes>
          {panel === 'bell' && <section className="invites" aria-label="站内通知">
            <h2>学习邀请<button aria-label="关闭邀请" onClick={() => setPanel(null)}><X size={18}/></button></h2>
            {noticesError ? <p role="alert">{noticesError}</p> : !invites.length && <p>暂时没有新的学习邀请。</p>}
            {invites.map(invite => <article key={invite.id}><h3>{invite.title}</h3><p>{invite.message}</p>
              <div><button disabled={responding} onClick={() => respond(invite.id,'accepted')}>进课堂</button>
                <button disabled={responding} onClick={() => respond(invite.id,'deferred')}>稍后</button>
                <button disabled={responding} onClick={() => navigate('/plan')}>改时间</button>
                <button disabled={responding} onClick={() => respond(invite.id,'skipped')}>这次休息</button></div>
            </article>)}
          </section>}
        </main>
        {panel === 'account' && <Account close={() => setPanel(null)}/>}
        {panel === 'feedback' && <Feedback key={me.id} onClose={() => setPanel(null)}/>}
        {panel === 'settings' && <Settings theme={theme} change={setTheme} close={() => setPanel(null)}/>}
      </div>}
  </StudentContext.Provider>;
}

function Brand() {
  return <div className="brand"><i aria-hidden/><span>柿子智学<small>智 能 语 文 伴 学</small></span></div>;
}

const pages = [
  ['/darya', House, '首页'], ['/courses', BookOpen, '我的课程'],
  ['/plan', CalendarDays, '学习计划'],
  ['/learn', NotebookPen, '学习记录'], ['/library', Library, '学习资源'],
] as const;

function Sidebar({expanded, close, feedback}: {expanded: boolean; close: () => void; feedback: () => void}) {
  const navigate = useNavigate();
  const {pathname, search} = useLocation();
  const {voice} = useStudent();
  const notesOpen = pathname === '/darya' && new URLSearchParams(search).has('notes');
  const book = voice === 'male' ? '先生手记' : '才女手记';
  function go(path: string) {
    close();
    navigate(path);
  }
  return <aside className={`rail ${expanded ? 'rail--open' : ''}`}>
    <WaterLight/>
    <button className="rail__brand" onClick={() => go('/darya')}><Brand /></button>
    <nav aria-label="主导航">
      {pages.map(([path, Icon, title]) =>
        <button className="rail__row" key={path} aria-current={pathname===path && !notesOpen?'page':undefined} onClick={() => go(path)}>
          <Icon/>{title}
        </button>)}
      <button className="rail__book" aria-label={book} aria-expanded={notesOpen}
        onClick={() => go(notesOpen ? '/darya' : '/darya?notes=book')}>
        <span>{book}<ChevronRight size={17}/></span>
        <small>目标 · 画像 · 规则</small>
      </button>
      <button className="rail__row rail__feedback" aria-haspopup="dialog" onClick={feedback}>
        <MessageSquareText/>使用反馈
      </button>
    </nav>
  </aside>;
}
