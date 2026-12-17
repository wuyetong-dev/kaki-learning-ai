import React, { useEffect, useRef, useState } from 'react';
import { ArrowUpRight, Plus, Search, X } from 'lucide-react';
import { request } from './client';
import './catalog.css';

const labels = {
  pending: '待审核',
  returned: '已退回',
  published: '已上架',
  offline: '已下架',
};

function Editor({ title, close, children }) {
  const ref = useRef(null);
  useEffect(() => {
    const box = ref.current;
    box.showModal();
    return () => box.close();
  }, []);
  return (
    <dialog className="cat-dialog" ref={ref} aria-label={title}
      onCancel={e => { e.preventDefault(); close(); }}>
      <div className="dialogBody">
        <div className="spread">
          <h2>{title}</h2>
          <button className="smallIcon" aria-label="关闭" onClick={close}><X size={18}/></button>
        </div>
        {children}
      </div>
    </dialog>
  );
}

function names(text, separator) {
  return text.split(separator).map(value => value.trim()).filter(Boolean);
}

function CourseForm({ row, save, actions }) {
  const builtin = row.id?.startsWith('base-');
  function submit(e) {
    e.preventDefault();
    const fields = e.currentTarget.elements;
    const status = e.nativeEvent.submitter?.value || row.status || 'published';
    save('courses', {
      course: fields.subject.value,
      track: fields.track.value,
      chapters: names(fields.chapters.value, '\n'),
      prerequisites: names(fields.prerequisites.value, '、'),
      status,
    }, status === 'published' ? '已更新学生端课程目录。' : '课程及其公共资料已从学生目录隐藏。');
  }
  return (
    <form onSubmit={submit}>
      <label>课程名称
        <input name="subject" required maxLength={70} readOnly={builtin} defaultValue={row.course}
          placeholder="例如，唐宋散文选读"/>
      </label>
      {builtin && <small>内置课名关联已有学习记录，可调整章节和先修内容。</small>}
      <label>学习方向
        <select name="track" defaultValue={row.track}>
          <option>大学语文通识</option>
          <option>汉语言文学</option>
        </select>
      </label>
      <label>章节或知识点 · 按教学顺序，每行一项
        <textarea name="chapters" required rows={7} defaultValue={row.chapters?.join('\n')}/>
      </label>
      <label>先修内容 · 选填，多项用顿号分开
        <input name="prerequisites" defaultValue={row.prerequisites?.join('、')} placeholder="例如，古代汉语"/>
      </label>
      {row.id && <p className="fine">移除或改名的章节会隐藏原章节下的公共资料，可在资料中重新关联。已保存的学习记录仍按原课名保留。</p>}
      {actions(<>
        <button className="btn primary" value="published">{row.status === 'published' ? '保存更新' : '保存并上架'}</button>
        {row.id && <button className="btn" value="offline">
          {row.status === 'offline' ? '保存为下架' : '保存并下架'}
        </button>}
      </>)}
    </form>
  );
}

function ResourceForm({ row, courses, save, actions }) {
  const [courseId, choose] = useState(row.courseId || courses[0]?.id);
  const course = courses.find(item => item.id === courseId);
  const [kind, setKind] = useState(row.kind || '阅读材料');
  const requireUrl = ['文件', '教学视频'].includes(kind);

  function submit(event) {
    event.preventDefault();
    const fields = event.currentTarget.elements;
    save('resources', {
      title: fields.heading.value,
      courseId, chapter: fields.chapter.value, kind,
      source: fields.source.value, url: fields.url.value,
      license: fields.license.value, body: fields.body.value,
      original: Boolean(fields.original?.checked),
    }, '资料已提交，请打开「审核」核对内容后发布。');
  }

  return (
    <form onSubmit={submit}>
      {row.note && <p className="notice">上次审核 · {row.note}</p>}
      <label>资料标题<input name="heading" required maxLength={140} defaultValue={row.title}/></label>
      <div className="cat-pair">
        <label>所属课程
          <select value={courseId} onChange={e => choose(e.target.value)} required>
            {courses.map(item => <option key={item.id} value={item.id}>
              {item.course}{item.status === 'offline' ? '（已下架）' : ''}
            </option>)}
          </select>
        </label>
        <label>适用章节
          <select key={courseId} name="chapter" required={false}
            defaultValue={courseId === row.courseId ? row.chapter : ''}>
            <option value="">全课程</option>
            {course?.chapters.map(title => <option key={title}>{title}</option>)}
            {courseId === row.courseId && row.chapter && !course?.chapters.includes(row.chapter) &&
              <option value={row.chapter} disabled>原章节已移除，请重选</option>}
          </select>
        </label>
        <label>资料类型
          <select value={kind} onChange={e => setKind(e.target.value)}>
            {['阅读材料', '讲义', '教学视频', '文件'].map(name => <option key={name}>{name}</option>)}
          </select>
        </label>
        <label>出处<input name="source" required maxLength={160} defaultValue={row.source} placeholder="作者、书名或发布机构"/></label>
      </div>
      <label>使用许可<input name="license" required maxLength={100} defaultValue={row.license} placeholder="例如，本站自编、仅限原站阅读"/></label>
      <label>原站链接{!requireUrl && ' · 可只填正文'}
        <input type="url" name="url" required={requireUrl} maxLength={1600} defaultValue={row.url} placeholder="https://"/>
      </label>
      <label>公开正文或内容说明
        <textarea name="body" rows={5} maxLength={40000} defaultValue={row.body}/>
      </label>
      {kind === '阅读材料' &&
        <label className="cat-check"><input type="checkbox" name="original" defaultChecked={row.original}/>
          作为指定章节的精读原文，供课堂引用
        </label>}
      {row.online && <p className="fine">审核通过前，学生仍可查看原上架版本。</p>}
      {actions(<button className="btn primary">提交审核</button>)}
    </form>
  );
}

function Review({ row, course, actions, save }) {
  const [note, setNote] = useState('');
  const review = status => save('review', { status, note }, '资料' + labels[status] + '。');
  return (
    <>
      <h3>{row.title}</h3>
      <p>{course?.course} · {row.chapter || '全课程'} · {row.kind}{row.original && ' · 精读原文'}</p>
      <p className="fine">出处 · {row.source}<br/>使用许可 · {row.license}</p>
      {row.url && <a className="cat-link" target="_blank" rel="noopener noreferrer" href={row.url}>
        打开原站核对 <ArrowUpRight size={15}/></a>}
      {row.body && <p className="cat-body">{row.body}</p>}
      {row.id.startsWith('r-') && <p className="fine">本课配套原件的段落关联讲解或判分，可管理发布状态。</p>}
      {row.note && <p>上次审核 · {row.note}</p>}
      {row.publishedTitle && <p className="notice">当前上架版本 · {row.publishedTitle}</p>}
      <label>处理意见 · 退回时必填
        <textarea maxLength={400} rows={2} value={note} onChange={e => setNote(e.target.value)}/>
      </label>
      {actions(<>
        {row.status === 'pending' && <button className="btn" onClick={() => review('returned')}>退回修改</button>}
        {row.online && <button className="btn" onClick={() => review('offline')}>下架公开版本</button>}
        {['pending', 'offline'].includes(row.status) &&
          <button className="btn primary" onClick={() => review('published')}>审核通过并上架</button>}
      </>)}
    </>
  );
}

const editorTitles = { courses: '课程', resources: '公共资料', review: '审核与发布' };

export default function Catalog({ refreshKey }) {
  const [data, setData] = useState(null);
  const [revision, reload] = useState(0);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [section, setSection] = useState('courses');
  const [filter, filterBy] = useState('');
  const [status, setStatus] = useState('');
  const [query, search] = useState('');
  const [dialog, setDialog] = useState(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState('');
  const isCourse = section === 'courses';

  useEffect(() => {
    let active = true;
    setError('');
    request('catalog').then(next => {
      if (active) setData(next);
    }).catch(reason => {
      if (active) setError(reason.message);
    });
    return () => { active = false; };
  }, [revision, refreshKey]);

  function change(tab, courseId = '') {
    setSection(tab);
    filterBy(courseId);
    search('');
    setStatus('');
    setNotice('');
  }

  function edit(type, row = {}) {
    setDialog({ type, row });
    setFailure('');
    setNotice('');
  }
  function close() {
    if (!busy) setDialog(null);
  }

  async function save(type, body, message) {
    if (busy) return;
    setFailure('');
    setBusy(true);
    const { id = 'new', revision = 0 } = dialog.row;
    const review = type === 'review';
    const path = review ? 'resources/' + id + '/review' : type + '/' + id;
    try {
      await request('catalog/' + path, {
        method: review ? 'POST' : 'PUT',
        body: JSON.stringify({ ...body, revision }),
      });
      setDialog(null);
      setNotice(message);
      if (type === 'resources') {
        setStatus('pending');
        filterBy(body.courseId);
        search('');
      } else if (type === 'courses') {
        setStatus('');
        search('');
      }
      reload(number => number + 1);
    } catch (reason) {
      setFailure(reason.message);
    } finally {
      setBusy(false);
    }
  }

  function actions(children) {
    return <div className="sticky">
      {failure && <p role="alert" className="error">{failure}</p>}
      <fieldset disabled={busy} className="actions">
        <button className="btn" type="button" onClick={close}>取消</button>
        {children}
      </fieldset>
    </div>;
  }

  const subject = id => data.courses.find(course => course.id === id);
  const rows = (data?.[section] || []).filter(row => {
    if ((filter && filter !== row.courseId) || (status && row.status !== status)) return false;
    const fields = isCourse
      ? [row.course, row.track, ...row.chapters, ...row.prerequisites]
      : [row.title, row.source, row.chapter, row.url, subject(row.courseId)?.course];
    return fields.join(' ').toLowerCase().includes(query.trim().toLowerCase());
  }).sort((a, b) => (b.changed || '').localeCompare(a.changed || ''));
  const form = { row: dialog?.row, save, actions };
  return (
    <section className="panel cat-panel">
      <div className="cat-toolbar">
        <div className="cat-tabs">
          <button aria-pressed={isCourse} onClick={() => change('courses')}>课程目录</button>
          <button aria-pressed={!isCourse} onClick={() => change('resources')}>公共资料</button>
        </div>
        <button className="btn primary" disabled={!data} onClick={() => edit(section, isCourse ? {} : {courseId: filter})}>
          <Plus size={16}/>新增{editorTitles[section]}
        </button>
      </div>
      <div className="cat-filters">
        <label><Search size={16}/>
          <input type="search" aria-label="搜索目录" placeholder={isCourse ? '查找课程或知识点' : '查找资料、来源或链接'}
            value={query} onChange={e => search(e.target.value)}/>
        </label>
        {!isCourse && <select aria-label="筛选课程" value={filter} onChange={e => filterBy(e.target.value)}>
          <option value="">全部课程</option>
          {data?.courses.map(item => <option key={item.id} value={item.id}>{item.course}</option>)}
        </select>}
        <select aria-label="筛选状态" value={status} onChange={e => setStatus(e.target.value)}>
          <option value="">全部状态</option>
          {Object.entries(labels).map(([key, name]) =>
            (!isCourse || ['published', 'offline'].includes(key)) && <option key={key} value={key}>{name}</option>)}
        </select>
        {data && <small>{rows.length} {isCourse ? '门课程' : '份资料'}</small>}
      </div>
      {notice && <p role="status" className="cat-success">{notice}</p>}
      {error && <p role="alert" className="notice">{error} <button className="textbtn" onClick={() => reload(n => n+1)}>刷新重试</button></p>}
      {!data && !error && <p role="status">正在读取目录…</p>}
      {data && !rows.length && <p className="cat-empty">没有符合条件的{editorTitles[section]}。</p>}
      {rows.map(row => (
        <article className="cat-row" key={row.id}>
          <div>
            <strong>{isCourse ? row.course : row.title}</strong>
            <span className={'cat-status cat-' + row.status}>{labels[row.status]}</span>
            {row.online && !row.visible && <small>目录已调整，学生端已隐藏</small>}
            {row.publishedTitle && row.visible && <small>上一版仍可见</small>}
            <p>{isCourse ? row.track + ' · ' + row.chapters.length + ' 个章节'
              : [subject(row.courseId)?.course, row.chapter, row.kind, row.source].filter(Boolean).join(' · ')}</p>
            {isCourse && <small>{row.chapters.slice(0, 6).join('、')}{row.chapters.length > 6 && '…'}</small>}
            {row.note && <small>处理意见 · {row.note}</small>}
          </div>
          <div className="actions">
            {isCourse ? <>
              <button className="btn" onClick={() => change('resources', row.id)}>查看资料</button>
              <button className="btn" onClick={() => edit(section, row)}>编辑课程</button>
            </> : <>
              {!row.id.startsWith('r-') && <button className="btn" onClick={() => edit(section, row)}>编辑资料</button>}
              <button className={row.status === 'pending' ? 'btn primary' : 'btn'} onClick={() => edit('review', row)}>
                {row.status === 'pending' ? '审核' : '查看与发布'}
              </button>
            </>}
          </div>
        </article>
      ))}
      {dialog && <Editor close={close} title={(dialog.type === 'review' ? '' : dialog.row.id ? '编辑' : '新增') + editorTitles[dialog.type]}>
        {dialog.type === 'courses' && <CourseForm {...form}/>}
        {dialog.type === 'resources' && <ResourceForm {...form} courses={data.courses}/>}
        {dialog.type === 'review' && <Review {...form} course={subject(dialog.row.courseId)}/>}
      </Editor>}
    </section>
  );
}
