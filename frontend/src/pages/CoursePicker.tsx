import { useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useLocation, useNavigate } from 'react-router-dom';
import { ArrowRight, FileUp, LoaderCircle, X } from 'lucide-react';
import { api, type Course } from '../app/api';
import { classroomLink, courseLabel, errorText, useStudent } from '../app/student';
import './course-picker.css';

const modes = { catalog: '课程目录', custom: '自选篇目', upload: '上传材料' };
type Mode = keyof typeof modes;

export function CourseButton({ mode = 'catalog', children }: { mode?: Mode; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" className="course-trigger" aria-haspopup="dialog" onClick={() => setOpen(true)}>{children}</button>
    {open && createPortal(<CoursePicker initial={mode} close={() => setOpen(false)}/>, document.body)}
  </>;
}

export function CourseSwitch() {
  const { courses, activateCourse } = useStudent();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  if (!courses || courses.items.length < 2) return null;
  async function change(id: string) {
    setError('');
    setBusy(true);
    try {
      activateCourse(await api.selectCourse({id}));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }
  return <div className="course-switch">
    <label>切换课程
      <select value={courses.currentId} disabled={busy} onChange={e => void change(e.target.value)}>
        {courses.items.map(item => <option key={item.id} value={item.id} title={item.goal}>
          {courseLabel(item, courses.items)}
        </option>)}
      </select>
    </label>
    {error && <p role="alert">{error}</p>}
  </div>;
}

export function PreparationStatus() {
  const { course, preparing, prepare, prepareError } = useStudent();
  if (!course || (course.prepared && !prepareError && !preparing)) return null;
  if (preparing) return <p className="course-status" role="status"><LoaderCircle size={16} className="cls__spin"/>老师正在备课，可以先进入课堂。</p>;
  return <div className="course-status">
    {prepareError && <span role="alert">{prepareError}</span>}
    <button type="button" onClick={() => prepare(course.id)}>{prepareError ? '重新备课' : '请老师备课'}</button>
  </div>;
}

function CoursePicker({ initial, close }: { initial: Mode; close: () => void }) {
  const { courses, activateCourse, refresh } = useStudent();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const dialog = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState(initial);
  const [major, setMajor] = useState(courses?.major || '');
  const [level, setLevel] = useState(courses?.level || '');
  const [course, setCourse] = useState('');
  const [title, setTitle] = useState('');
  const [goal, setGoal] = useState('');
  const [file, setFile] = useState<File>();
  const [fileTitle, setFileTitle] = useState('');
  const [fileGoal, setFileGoal] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const catalog = courses?.catalog ?? [];
  const tracks = Array.from(new Set(catalog.map(item => item.track)));
  const [track, setTrack] = useState(() => tracks.find(name => major && name.includes(major)) || tracks[0]);
  const selectedTrack = track || tracks[0];
  const upload = mode === 'upload';
  const canSubmit = upload ? Boolean(file) : Boolean(title.trim() || course.trim());

  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);

  function chooseFile(next?: File) {
    if (!next) return;
    setError('');
    if (next.size > 15 * 1024 * 1024 || !/\.(pdf|pptx|docx|txt|md|jpe?g|png)$/i.test(next.name)) {
      setFile(undefined);
      setFileTitle('');
      setError('请选择 15 MB 以内的 PDF、PPTX、DOCX、TXT、MD、JPG 或 PNG 文件。');
      return;
    }
    setFile(next);
    setFileTitle(Array.from(next.name.replace(/\.[^.]+$/, '')).slice(0,100).join(''));
  }

  async function choose(chapter = title, subject = course, schedule = false) {
    if (busy || (mode !== 'catalog' && !canSubmit)) return;
    setBusy(true);
    setError('');
    const fields = { major:major.trim(), level:level.trim(), course:subject.trim() };
    try {
      let selected: Course;
      if (upload && file) {
        selected = await api.uploadCourse(file, { ...fields, title:fileTitle.trim(), goal:fileGoal.trim() });
        if (schedule) {
          refresh();
          close();
          navigate('/plan?semester=1&material=' + encodeURIComponent(selected.id));
          return;
        }
      } else {
        selected = await api.selectCourse({
          ...fields, title:chapter.trim(), goal:mode === 'custom' ? goal.trim() : '',
        });
      }
      activateCourse(selected);
      close();
      if (pathname.startsWith('/classroom/')) navigate(classroomLink(selected.id));
      if (pathname === '/library') navigate('/library', { replace:true });
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return <dialog className="course-picker" ref={dialog} aria-label="选择课程"
    onCancel={event => {event.preventDefault(); if (!busy) close();}}
    onClick={event => {if (event.target === dialog.current && !busy) close();}}>
    <div className="course-picker__body">
      <header>
        <h2>选择课程</h2>
        <button aria-label="关闭选课" disabled={busy} onClick={close}><X size={21}/></button>
      </header>
      <nav aria-label="选课方式">
        {(Object.keys(modes) as Mode[]).map(value => <button key={value} disabled={busy}
          aria-pressed={mode === value} onClick={() => {setError(''); setMode(value);}}>{modes[value]}</button>)}
      </nav>
      <form onSubmit={event => {event.preventDefault(); if (mode !== 'catalog') void choose();}}>
        <fieldset disabled={busy}>
          <div className="course-picker__pair">
            <label>专业<input maxLength={60} value={major} onChange={e => setMajor(e.target.value)} placeholder="例如，汉语言文学"/></label>
            <label>年级或基础<input maxLength={30} value={level} onChange={e => setLevel(e.target.value)} placeholder="例如，大一"/></label>
          </div>
          {mode === 'catalog' ? <>
            <div className="course-picker__tracks" aria-label="学习方向">
              {tracks.map(name => <button type="button" key={name} aria-pressed={selectedTrack === name}
                onClick={() => setTrack(name)}>{name}</button>)}
            </div>
            {!catalog.length && <p>{courses ? '课程目录暂时为空，可自选篇目。' : '正在读取课程…'}</p>}
            {catalog.filter(item => item.track === selectedTrack).map((item, index) =>
              <details key={item.track + item.course} open={index === 0}>
                <summary>{item.course}</summary>
                {!!item.prerequisites.length && <p>先修内容 · {item.prerequisites.join('、')}</p>}
                <div className="course-picker__chapters">
                  {item.chapters.map(chapter => <button key={chapter} type="button" onClick={() => void choose(chapter, item.course)}>
                    {chapter}<ArrowRight size={15}/>
                  </button>)}
                </div>
              </details>)}
          </> : upload ? <>
            <label className="course-picker__file">
              <FileUp size={28} />
              <strong>{file?.name || '选择教材、课件或教材图片'}</strong>
              <span>PDF、PPTX、DOCX、TXT、MD、JPG、PNG · 最大 15 MB</span>
              <input type="file" aria-label="选择教材文件" accept=".pdf,.pptx,.docx,.txt,.md,.jpg,.jpeg,.png"
                onChange={e => {chooseFile(e.target.files?.[0]); e.target.value = '';}}/>
            </label>
            <div className="course-picker__pair">
              <label>课程名称<input maxLength={70} value={course} onChange={e => setCourse(e.target.value)} placeholder="选填"/></label>
              <label>课程标题<input maxLength={100} value={fileTitle} onChange={e => setFileTitle(e.target.value)} placeholder="默认使用文件名"/></label>
            </div>
            <label>学习目标<input maxLength={180} value={fileGoal} onChange={e => setFileGoal(e.target.value)} placeholder="例如，分五天学习，重点讲第三章和第四章"/></label>
          </> : <>
            <p className="course-picker__hint">课程名称和篇目至少填一项。只填课程名称，先上一节入门课。</p>
            <label>课程名称<input maxLength={70} value={course} onChange={e => setCourse(e.target.value)} placeholder="例如，中国古代文学"/></label>
            <label>篇目或章节<input maxLength={100} value={title} onChange={e => setTitle(e.target.value)} placeholder="例如，赤壁赋"/></label>
            <label>学习目标<input maxLength={180} value={goal} onChange={e => setGoal(e.target.value)} placeholder="选填，写下这次想学会什么"/></label>
          </>}
          {mode !== 'catalog' && <div className="course-picker__actions">
            <button className={'sh-btn ' + (upload ? 'sh-btn--quiet' : 'sh-btn--primary')} disabled={!canSubmit}>
              {upload ? '上传并备课' : '选择并备课'}<ArrowRight size={16}/>
            </button>
            {upload && <button type="button" className="sh-btn sh-btn--primary" disabled={!canSubmit}
              onClick={() => void choose(title, course, true)}>上传并分天学<ArrowRight size={16}/></button>}
          </div>}
        </fieldset>
        {busy && <p role="status">{upload ? '正在上传并读取材料…' : '正在切换课程…'}</p>}
        {error && <p role="alert">{error}</p>}
      </form>
    </div>
  </dialog>;
}
