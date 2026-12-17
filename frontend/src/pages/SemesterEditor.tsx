import { useEffect, useRef, useState } from 'react';
import { ArrowRight, FileUp, Plus, Trash2, X } from 'lucide-react';
import { api, type SemesterCourse, type SemesterImport, type SemesterPlan, type SemesterSlot } from '../app/api';
import { courseLabel, errorText, useStudent } from '../app/student';
import { addDays, dateName, todayDate, weekOf } from './semesterDates';

const weekdays = ['周一','周二','周三','周四','周五','周六','周日'];
const importNames = {busy:'学校课表', free:'空闲时间', chapters:'教材目录'};
const examples = {
  busy:'周一 08:00–09:40 1–16周\n周三 14:00–15:40 单周',
  free:'周二、周四 19:00–21:00\n周六 10:00–11:00',
  chapters:'第一章 文字的起源\n第二章 汉字的演变',
};

type ImportKind = keyof typeof importNames;

function ImportButton({kind, count, onApply}: {
  kind: ImportKind;
  count: number;
  onApply: (data: SemesterImport, append: boolean) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [text, setText] = useState('');
  const [file, setFile] = useState<File>();
  const [result, setResult] = useState<SemesterImport>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const title = '导入' + importNames[kind];
  const size = kind === 'chapters' ? result?.chapters.length : result?.slots.length;

  async function read() {
    const input = file || text.trim();
    if (!input || pending) return;
    setPending(true);
    setError('');
    try {
      setResult(await api.importSemester(kind, input));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setPending(false);
    }
  }

  function apply(append: boolean) {
    if (!result || !size) return;
    if (size + (append ? count : 0) > 100) {
      setError('最多支持 100 项，请分批核对或精简内容。');
      return;
    }
    onApply(result, append);
    dialog.current?.close();
    setText('');
    setFile(undefined);
    setResult(undefined);
    setError('');
  }

  return <>
    <button type="button" className="term-link" onClick={() => dialog.current?.showModal()}>
      <FileUp size={17}/>{title}
    </button>
    <dialog ref={dialog} className="term-import" aria-label={title}>
      <header>
        <h2>{title}</h2>
        <button type="button" aria-label="关闭导入" onClick={() => dialog.current?.close()}><X size={21}/></button>
      </header>
      <label className="term-file">
        <FileUp size={24}/>
        <strong>{file?.name || '选择文件或图片'}</strong>
        <span>PDF、DOCX、PPTX、CSV、XLSX、TXT、MD、JPG、PNG · 15 MB 以内</span>
        <input type="file" aria-label={importNames[kind] + '文件'} disabled={pending}
          accept=".pdf,.docx,.pptx,.csv,.xlsx,.txt,.md,.jpg,.jpeg,.png"
          onChange={event => {
            const selected = event.target.files?.[0];
            if (!selected) return;
            setFile(selected);
            setResult(undefined);
            setError('');
            event.target.value = '';
          }}/>
      </label>
      {file ? <button type="button" disabled={pending} className="term-link"
        onClick={() => {setFile(undefined);setResult(undefined);setError('');}}>移除文件，改用粘贴</button> :
        <label>或粘贴{importNames[kind]}
          <textarea rows={4} disabled={pending} value={text} placeholder={examples[kind]}
            onChange={event => {setText(event.target.value);setResult(undefined);setError('');}}/>
        </label>}
      {result && <>
        {result.warnings.length > 0 && <div className="term-warnings" role="status">
          {result.warnings.map((warning, i) => <p key={i}>{warning}</p>)}
        </div>}
        {Boolean(size) && <p>识别出 {size} {kind === 'chapters' ? '个章节' : '个时段'}，填入后可逐项修改。</p>}
        {!!result.extracted && <details>
          <summary>核对提取的原文</summary><pre>{result.extracted}</pre>
        </details>}
      </>}
      {error && <p role="alert">{error}</p>}
      <div className="term-tools">
        {size ? <>
          <button type="button" className="sh-btn sh-btn--primary" onClick={() => apply(false)}>
            {count ? '替换现有内容' : '填入计划'}
          </button>
          {count > 0 && <button type="button" onClick={() => apply(true)}>追加到末尾</button>}
        </> : <button type="button" className="sh-btn sh-btn--primary"
          disabled={pending || (!file && !text.trim())} onClick={() => void read()}>
          {pending ? '正在识别…' : '识别' + importNames[kind]}
        </button>}
      </div>
    </dialog>
  </>;
}

function timeRange(slot: SemesterSlot, weeks: number) {
  const parity = slot.parity === 'odd' ? '单周' : slot.parity === 'even' ? '双周' : '每周';
  if (!slot.fromWeek && !slot.toWeek) return parity;
  return (slot.fromWeek || 1) + '–' + (slot.toWeek || weeks) + ' 周 · ' + parity;
}

function SlotEditor({kind, slots, weeks, change}: {
  kind: 'busy' | 'free';
  slots: SemesterSlot[];
  weeks: number;
  change: (values: SemesterSlot[]) => void;
}) {
  const free = kind === 'free';
  function update(index: number, fields: Partial<SemesterSlot>) {
    change(slots.map((slot, i) => i === index ? {...slot, ...fields} : slot));
  }
  const add = () => change([...slots, {
    day:(slots[slots.length - 1]?.day || 0) % 7 + 1,
    start:free ? '19:00' : '08:00', end:free ? '20:00' : '09:40',
  }]);
  return <section className="term-time">
    <header className="term-split">
      <h3>{free ? '空闲时间' : '学校课表与其他占用'}</h3>
      <ImportButton kind={kind} count={slots.length} onApply={(data, append) =>
        change(append ? slots.concat(data.slots) : data.slots)}/>
    </header>
    {!slots.length && <p className="folio__meta">
      {free ? '写下你想用来学习的时间，可添加多段。' : '选填。安排新课和复习时会避开这些时段。'}
    </p>}
    {slots.map((slot, index) => {
      const name = importNames[kind] + (index + 1);
      return <div className="term-slot" key={index}>
        <select aria-label={name + '星期'} value={slot.day} onChange={e => update(index, {day:Number(e.target.value)})}>
          {weekdays.map((day, i) => <option key={day} value={i + 1}>{day}</option>)}
        </select>
        <div className="term-clock">
          <input aria-label={name + '开始时间'} required type="time" value={slot.start} onChange={e => update(index, {start:e.target.value})}/>
          <span>至</span>
          <input aria-label={name + '结束时间'} required type="time" value={slot.end} onChange={e => update(index, {end:e.target.value})}/>
        </div>
        <details>
          <summary>{timeRange(slot, weeks)}</summary>
          <div className="term-week-range">
            <label>从第几周<input type="number" min={1} max={30} value={slot.fromWeek || ''} placeholder="1"
              onChange={e => update(index, {fromWeek:Number(e.target.value) || undefined})}/></label>
            <label>至第几周<input type="number" min={1} max={30} value={slot.toWeek || ''} placeholder={String(weeks)}
              onChange={e => update(index, {toWeek:Number(e.target.value) || undefined})}/></label>
            <label>频率<select value={slot.parity || ''}
              onChange={e => update(index, {parity:e.target.value as SemesterSlot['parity'] || undefined})}>
              <option value="">每周</option><option value="odd">单周</option><option value="even">双周</option>
            </select></label>
          </div>
        </details>
        <button type="button" aria-label={'删除' + name} className="term-remove"
          onClick={() => change(slots.filter((_, i) => i !== index))}><Trash2 size={17}/></button>
      </div>;
    })}
    <div className="term-tools">
      <button type="button" className="term-link" onClick={add} disabled={slots.length >= 100}>
        <Plus size={16}/>{free ? '添加空闲时段' : '添加占用时段'}
      </button>
      {free && !slots.length && <button type="button" className="term-link"
        onClick={() => change([1,2,3,4,5].map(day => ({day, start:'19:00', end:'20:00'})))}>
        使用工作日 19:00–20:00
      </button>}
    </div>
  </section>;
}

function normalizeCourse(item: SemesterCourse, changedGoal: boolean) {
  const title = (value: string) => value.trim().replace(/^《+|》+$/gu, '').trim();
  const chapters = item.chapters.map(title).filter(Boolean);
  const valid = Object.entries(item.objectives || {})
    .map(([name, objective]) => [title(name), objective])
    .filter(([name]) => chapters.includes(name));
  const objectives = changedGoal || !valid.length ? undefined : Object.fromEntries(valid);
  return {...item, course:item.course.trim(), chapters, objectives};
}

function CourseEditor({items, change, addMaterial}: {
  items: SemesterCourse[];
  change: (courses: SemesterCourse[]) => void;
  addMaterial: (id: string) => Promise<boolean>;
}) {
  const {courses} = useStudent();
  const catalog = courses?.catalog || [];
  const uploads = courses?.items.filter(entry => entry.uploaded && !entry.materialSection) || [];
  const tracks = Array.from(new Set(catalog.map(item => item.track)));
  const [expanded, setExpanded] = useState<number | null>(() => Math.max(0, items.findIndex(item => item.material || !item.chapters.length)));
  const last = useRef<HTMLDetailsElement>(null);
  const added = useRef(false);

  useEffect(() => {
    if (!added.current) return;
    last.current?.scrollIntoView({block:'nearest'});
    added.current = false;
  }, [items.length]);

  function update(index: number, fields: Partial<SemesterCourse>) {
    change(items.map((course, i) => i === index ? {...course, ...fields} : course));
  }

  function add(name: string) {
    const template = catalog.find(item => item.course === name);
    change([...items, {course:name, chapters:template?.chapters || [], level:'normal'}]);
    setExpanded(items.length);
    added.current = true;
  }

  return <section className="term-courses">
    <h2>课程与篇目</h2>
    <div className="term-add-course">
      <select aria-label="从课程目录添加" value="" disabled={items.length >= 12} onChange={e => add(e.target.value)}>
        <option value="" disabled>从课程目录添加</option>
        {tracks.map(track => <optgroup key={track} label={track}>
          {catalog.filter(item => item.track === track).map(item =>
            <option key={item.course} value={item.course} disabled={items.some(entry => entry.course.trim() === item.course)}>
              {item.course} · {item.chapters.length} 章
            </option>)}
        </optgroup>)}
      </select>
      {!!courses?.items.length && <select aria-label="从我的课程添加篇目" value="" onChange={e => {
        const selected = courses.items.find(entry => entry.id === e.target.value);
        if (!selected) return;
        if (selected.uploaded) {
          void addMaterial(selected.id).then(ok => {
            if (ok) setExpanded(items.length);
          });
          return;
        }
        const name = selected.course || '大学语文';
        const index = items.findIndex(item => item.course.trim() === name);
        if (index >= 0) {
          update(index, {chapters:items[index].chapters.concat(selected.title)});
          setExpanded(index);
        } else {
          change([...items, {course:name, chapters:[selected.title], level:'normal'}]);
          setExpanded(items.length);
          added.current = true;
        }
      }}>
        <option value="" disabled>从我的课程添加篇目</option>
        {!!uploads.length && <optgroup label="上传材料 · 按天安排">
          {uploads.map(entry => <option key={entry.id} value={entry.id}
            disabled={items.length >= 12 || items.some(c => c.material?.lessonId === entry.id)}>
            {courseLabel(entry, uploads)}
          </option>)}
        </optgroup>}
        {courses.items.filter(entry => !entry.uploaded).map(entry => {
          const course = items.find(item => item.course.trim() === (entry.course || '大学语文'));
          return <option key={entry.id} value={entry.id}
            disabled={course ? !!course.material || course.chapters.includes(entry.title) || course.chapters.length >= 100 : items.length >= 12}>
            {entry.title}{entry.course && ' · ' + entry.course}
          </option>;
        })}
      </select>}
      <button type="button" className="term-link" disabled={items.length >= 12} onClick={() => add('')}><Plus size={16}/>自填课程</button>
    </div>
    {items.map((item, index) => <details key={index} className="term-course" open={expanded === index}
      ref={index === items.length - 1 ? last : undefined}>
      <summary onClick={e => {e.preventDefault();setExpanded(expanded === index ? null : index);}}>
        {item.course || '填写课程名称'}
        <span>{item.material ? '上传材料' : item.chapters.filter(chapter => chapter.trim()).length + ' 章'} ·
          {item.level === 'weak' ? '基础较弱' : item.level === 'strong' ? '较熟练' : '基础一般'}</span>
      </summary>
      <div className="term-course-body">
        <div className="term-course-fields">
          <label>课程名称<input required maxLength={70} value={item.course} placeholder="例如，中国古代文学"
            onChange={e => update(index, {course:e.target.value})}/></label>
          <label>掌握程度<select value={item.level} onChange={e => update(index, {level:e.target.value as SemesterCourse['level']})}>
            <option value="weak">基础较弱</option><option value="normal">基础一般</option><option value="strong">较熟练</option>
          </select></label>
        </div>
        {item.material ? <>
          <label>分几天学习
            <input type="number" min={1} max={100} required value={item.material.days || ''}
              onChange={e => update(index, {material:{...item.material!, days:Number(e.target.value)}})}/>
          </label>
          {items.length > 1 && <label>本材料的学习重点
            <input maxLength={180} value={item.material.goal} placeholder="例如，重点讲第三章和第四章"
              onChange={e => update(index, {material:{...item.material!, goal:e.target.value}})}/>
          </label>}
          <p className="folio__meta">每个学习日安排一个新选段。预览时会按天数和目标重新切分原文。</p>
        </> : <label>章节或篇目（每行一个，按学习顺序）
          <textarea rows={Math.min(8, Math.max(3, item.chapters.length))}
            value={item.chapters.join('\n')} onChange={e => update(index, {chapters:e.target.value.split('\n')})}
            placeholder="粘贴章节名称，或从教材目录导入"/>
        </label>}
        <div className="term-split">
          {!item.material && <ImportButton kind="chapters" count={item.chapters.filter(chapter => chapter.trim()).length}
            onApply={(data, append) => update(index, {chapters:append ? item.chapters.concat(data.chapters) : data.chapters})}/>}
          <button type="button" className="term-remove" onClick={() => {
            setExpanded(null);
            change(items.filter((_, i) => i !== index));
          }}><Trash2 size={16}/>移除课程</button>
        </div>
      </div>
    </details>)}
  </section>;
}

type EditorProps = {
  initial: SemesterPlan;
  preferDeadline: boolean;
  suggested: boolean;
  busy: boolean;
  preview: (plan: SemesterPlan) => void;
  cancel?: () => void;
};

function endTime(start: string, minutes: number) {
  if (!start || !minutes) return '';
  const [h, m] = start.split(':').map(Number);
  const end = h * 60 + m + minutes;
  return end >= 1440 ? '' : [Math.floor(end / 60), end % 60].map(n => String(n).padStart(2, '0')).join(':');
}

function hasDailySlot(plan: SemesterPlan) {
  return plan.courses.some(item => item.material) && plan.free.length === 7 &&
    plan.free.every((s, i) => s.day === i + 1 && s.start === plan.free[0].start && !s.fromWeek &&
      !s.toWeek && !s.parity && s.end === endTime(s.start, plan.minutes));
}

export default function SemesterEditor({initial, preferDeadline, suggested, busy, preview, cancel}: EditorProps) {
  const [plan, setPlan] = useState(initial);
  const [error, setError] = useState('');
  const [objectiveGoal, setObjectiveGoal] = useState((initial.goal || '').trim());
  const [choosing, setChoosing] = useState(false);
  const [proposal, setProposal] = useState<Awaited<ReturnType<typeof api.recommendCourses>>>();
  const [choiceError, setChoiceError] = useState('');
  const [byDate, setByDate] = useState(Boolean(initial.deadline || preferDeadline));
  const [daily, setDaily] = useState(() => hasDailySlot(initial));
  const onlyMaterial = plan.courses.length === 1 && plan.courses[0].material;
  const deadline = byDate ? plan.deadline : undefined;
  const weeks = deadline && plan.start ? weekOf(plan.start, deadline) : plan.weeks;
  const today = todayDate();
  const first = plan.start > today ? plan.start : today;
  const last = plan.start ? addDays(plan.start, 209) : undefined;
  const end = deadline || (plan.start && weeks > 0 && weeks <= 30 ? addDays(plan.start, weeks * 7 - 1) : '');
  function change(fields: Partial<SemesterPlan>) {
    setError('');
    if ('goal' in fields || 'courses' in fields) {
      setChoiceError('');
      setProposal(undefined);
    }
    const updated = {...plan, ...fields};
    if (onlyMaterial && fields.goal !== undefined && !fields.courses) {
      updated.courses = [{...plan.courses[0], material:{...onlyMaterial, goal:fields.goal}}];
    }
    if (daily && fields.minutes !== undefined) {
      updated.free = plan.free.map(slot => ({...slot, end:endTime(slot.start, updated.minutes)}));
    }
    setPlan(updated);
  }

  async function addMaterial(id: string) {
    setChoosing(true);
    setError('');
    try {
      const {plan: proposed} = await api.materialPlan(id);
      const item = proposed.courses.find(course => course.material?.lessonId === id);
      if (!item) throw new Error('暂时找不到这份材料。');
      if (!plan.courses.length && !plan.goal && !plan.deadline && !plan.free.length && !plan.busy.length &&
          !plan.daysOff?.length && plan.start === initial.start && plan.minutes === initial.minutes && byDate) {
        setByDate(Boolean(proposed.deadline));
        setDaily(hasDailySlot(proposed));
        change({...proposed, courses:[item], major:plan.major, level:plan.level});
      } else {
        const adding = !plan.courses.length && plan.goal ? {...item, material:{...item.material!, goal:plan.goal}} : item;
        change({courses:[...plan.courses, adding], goal:plan.goal || item.material?.goal});
      }
      return true;
    } catch (err) {
      setError(errorText(err));
      return false;
    } finally {
      setChoosing(false);
    }
  }

  async function recommend() {
    const goal = plan.goal?.trim();
    if (!goal) return;
    setChoosing(true);
    setChoiceError('');
    try {
      const result = await api.recommendCourses(goal);
      setProposal(result);
    } catch (err) {
      setChoiceError(errorText(err));
    } finally {
      setChoosing(false);
    }
  }

  function check() {
    if (new Date(plan.start + 'T00:00:00').getDay() !== 1) return setError('起始周请选择周一。');
    if (weeks < 1 || weeks > 30 || end < today) return setError('请核对起始周和完成日期，最长可安排 30 周。');
    if (!plan.free.length) return setError('请先添加空闲时间。');
    if (daily && !plan.free[0].end) return setError('这节课会跨到第二天，请提前开始或调短每次时长。');
    if (!plan.courses.length) return setError('请从课程目录里选择，或自填课程。');
    const changedGoal = (plan.goal || '').trim() !== objectiveGoal;
    const normalized = plan.courses.map(item => normalizeCourse(item, changedGoal));
    for (const item of normalized) {
      if (!item.course) return setError('有一门课还缺少课程名称。');
      if (item.chapters.length > 100 || item.chapters.some(name => Array.from(name).length > 70)) {
        return setError(item.course + '的目录最多 100 章，每个标题最多 70 字。');
      }
    }
    const daysOff = plan.daysOff?.filter(date => date >= plan.start && date <= end);
    preview({...plan, goal:plan.goal?.trim() || undefined, deadline, weeks, daysOff, courses:normalized});
  }

  return <form className="term-form" onSubmit={event => {event.preventDefault(); check();}}>
    {suggested && <p className="term-notice">已根据交流内容预填，请核对目标、篇目和可用时间。</p>}
    <fieldset disabled={busy || choosing}>
      <div className="sheet">
        <h2>目标与时间</h2>
        <label>学习目标
          <textarea rows={2} maxLength={180} value={plan.goal || ''} onChange={e => change({goal:e.target.value})}
            placeholder="例如，能结合诗句解释意象和情感，并独立赏析一首陌生的诗"/>
        </label>
        {!onlyMaterial && <button type="button" className="term-link" disabled={!plan.goal?.trim()} onClick={recommend}>
          {choosing ? '正在按目标选课…' : '请老师按目标选课'}
        </button>}
        {choiceError && <p role="alert">{choiceError}</p>}
        {proposal && <section className="term-recommend" aria-label="推荐课程" aria-live="polite">
          {proposal.source === 'catalog' && <p>根据本地课程目录匹配</p>}
          {proposal.courses.map(item => <div key={item.course}>
            <h3>{item.course}</h3>
            {item.chapters.map(title => <p key={title}><strong>{title}</strong> {item.objectives?.[title]}</p>)}
          </div>)}
          <div className="term-tools">
            <button type="button" className="sh-btn sh-btn--primary" onClick={() => {
              setObjectiveGoal(plan.goal?.trim() || '');
              change({courses:proposal.courses});
            }}>{plan.courses.length ? '用推荐替换当前选课' : '采用推荐'}</button>
            <button type="button" onClick={() => setProposal(undefined)}>收起</button>
          </div>
        </section>}
        <div className="term-dates">
          {byDate ? <label>完成日期（含当天）
            <input type="date" required min={first} max={last} value={plan.deadline || ''}
              onChange={e => change({deadline:e.target.value})}/>
          </label> : <label>学期周数
            <input type="number" min={1} max={30} required value={plan.weeks || ''} onChange={e => change({weeks:Number(e.target.value)})}/>
          </label>}
          <label>每次时长（分钟）<input type="number" min={10} max={120} required value={plan.minutes || ''} onChange={e => change({minutes:Number(e.target.value)})}/></label>
          <button type="button" className="term-link" onClick={() => {
            if (byDate && deadline && weeks > 0 && weeks <= 30) change({weeks});
            else if (!byDate && end) change({deadline:end});
            setByDate(!byDate);
          }}>{byDate ? '改按周数安排' : '指定完成日期'}</button>
        </div>
        <details className="term-settings" open={!byDate || first > (last || '') || undefined}>
          <summary>起始周与个人信息{plan.start && ' · ' + dateName(plan.start) + ' 起'}{!byDate && end && '至 ' + dateName(end, true)}</summary>
          <div className="term-profile">
            <label>第一周的周一<input type="date" required value={plan.start} onChange={e => change({start:e.target.value})}/></label>
            <label>专业<input maxLength={60} value={plan.major} placeholder="例如，汉语言文学" onChange={e => change({major:e.target.value})}/></label>
            <label>年级或基础<input maxLength={30} value={plan.level} placeholder="例如，大一" onChange={e => change({level:e.target.value})}/></label>
          </div>
        </details>
      </div>
      <div className="sheet">
        <CourseEditor items={plan.courses} change={courses => change({courses})} addMaterial={addMaterial}/>
      </div>
      <div className="sheet">
        {daily ? <section className="term-time">
          <h3>空闲时间</h3>
          <div className="term-tools">
            <label>每天开始时间
              <input type="time" required value={plan.free[0].start} onChange={e => {
                const start = e.target.value;
                change({free:plan.free.map(slot => ({...slot, start, end:endTime(start, plan.minutes)}))});
              }}/>
            </label>
            <button type="button" className="term-link" onClick={() => setDaily(false)}>按星期分别设置</button>
          </div>
        </section> : <SlotEditor kind="free" weeks={weeks} slots={plan.free} change={free => change({free})}/>}
        <SlotEditor kind="busy" weeks={weeks} slots={plan.busy} change={slots => change({busy:slots})}/>
        {!!plan.daysOff?.length && <section className="term-time">
          <h3>临时休息日</h3>
          <div className="term-tools">
            {plan.daysOff.map(date => <button key={date} type="button" aria-label={'恢复 ' + date + ' 排课'}
              onClick={() => change({daysOff:plan.daysOff?.filter(day => day !== date)})}>
              {dateName(date, true)}<X size={15}/>
            </button>)}
          </div>
        </section>}
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="term-tools">
        <button className="sh-btn sh-btn--primary">预览每日任务<ArrowRight size={17}/></button>
        {cancel && <button type="button" onClick={cancel}>取消修改</button>}
      </div>
    </fieldset>
  </form>;
}
