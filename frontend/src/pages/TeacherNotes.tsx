import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, BookOpenText, Check, ChevronRight, Pencil, Trash2, X } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { api, type LearningMemory, type MemoryProfile, type TeachingRules } from '../app/api';
import { errorText, useStudent } from '../app/student';
import PlanPage from './Plan';
import './teacher-notes.css';

const sections = [
  ['goals', '学习目标'],
  ['memory', '学情画像'],
  ['rules', '伴学规则'],
] as const;

type Props = {
  section: string | null;
  change: (section: string | null) => void;
  talk: () => void;
  busy: boolean;
  onClear: () => void;
};

export default function TeacherNotes({section, change, talk, busy, onClear}: Props) {
  const {voice, dialogue, overview} = useStudent();
  const panel = useRef<HTMLElement>(null);
  const selected = sections.find(([id]) => id === section)?.[0] || 'book';
  const open = section !== null;
  const book = voice === 'male' ? '先生手记' : '才女手记';
  const rules = useRules(open);
  const memories = useMemories(open && !busy, selected === 'memory');
  useEffect(() => {
    if (open) panel.current?.focus({preventScroll:true});
  }, [open, selected]);
  return <section hidden={!open} className="journal" aria-label={book} ref={panel} tabIndex={-1}>
    <header className="journal__head">
      {selected === 'book' ? <h2><BookOpenText aria-hidden size={23}/>{book}</h2> : <>
        <button aria-label="返回手记" onClick={() => change('book')}><ArrowLeft size={19}/></button>
        {sections.map(([id, label]) =>
          <button key={id} aria-pressed={id === selected} onClick={() => change(id)}>{label}</button>)}
      </>}
      <button aria-label="合上手记" onClick={() => change(null)}><X size={19}/></button>
    </header>
    {open && selected === 'book' && <Index change={change} rules={rules.saved} unavailable={!!rules.error}
      memory={memories.preview} />}
    {open && <div className="journal__page" hidden={selected !== 'goals'} tabIndex={0}>
      {dialogue && overview ? <PlanPage inNotes /> : <p>正在读取计划…</p>}
    </div>}
    {open && selected === 'memory' && <div className="journal__page" tabIndex={0}>
      <Memory memories={memories} talk={talk} busy={busy} onClear={onClear} />
    </div>}
    {open && selected === 'rules' && <Rules {...rules}/>}
  </section>;
}

function Index({change, rules, unavailable, memory}: Pick<Props,'change'> & {
  rules:TeachingRules | null;
  unavailable:boolean;
  memory:string;
}) {
  const {me, dialogue} = useStudent();
  const {plan} = me;
  let goal = '写下想学的内容，约个时间';
  if (dialogue?.semester) goal = '待核对 · ' + (dialogue.semester.goal || '每日学习安排');
  else if (plan?.semester) goal = (plan.paused ? '计划已暂停 · ' : '每日任务 · ') + plan.goal;
  else if (plan) goal = (plan.paused ? '已暂停 · ' : '') + plan.goal;
  else if (dialogue?.suggestion) goal = '待确认 · ' + dialogue.suggestion.goal;

  const entries = {
    goals: plan || dialogue ? goal : '正在读取计划…',
    memory,
    rules: rules ? rules.text || '告诉我你喜欢的讲法' : unavailable ? '暂时无法读取规则' : '正在读取规则…',
  };
  return <div className="journal__index">
    {sections.map(([id, label]) =>
      <button key={id} aria-label={label} onClick={() => change(id)}>
        <strong>{label}</strong><span>{entries[id]}</span><ChevronRight size={18}/>
      </button>)}
  </div>;
}

const kinds = [
  ['progress', '学习进展'],
  ['habit', '学习习惯'],
  ['difficulty', '薄弱点'],
  ['preference', '学习偏好'],
] as const;
const sources = {home:'首页交流', classroom:'课堂提问', practice:'随堂练习'};

function useMemories(active: boolean, detail: boolean) {
  const [profile, setProfile] = useState<MemoryProfile | null>(null);
  const [action, setAction] = useState<'' | 'review' | 'save' | 'delete' | 'clear'>('');
  const [error, setError] = useState('');
  const [reviewed, setReviewed] = useState(false);

  // 索引只读取摘要。整理和修改共用一份结果，切换页签时等待在途请求。
  useEffect(() => {
    if (!active) {
      setProfile(null);
      setError('');
      return;
    }
    if (profile || action || error) return;
    let current = true;
    void api.memories().then(data => {
      if (current) setProfile(data);
    }).catch(err => { if (current) setError(errorText(err)); });
    return () => { current = false; };
  }, [active, profile, action, error]);

  useEffect(() => {
    if (!detail) setReviewed(false);
    if (!active || !detail || !profile?.pending || action || reviewed || error) return;
    setReviewed(true);
    setAction('review');
    void api.reviewMemories().then(setProfile)
      .catch(err => setError(errorText(err)))
      .finally(() => setAction(''));
  }, [active, detail, profile, action, reviewed, error]);

  function reload() {
    setError('');
    setProfile(null);
    setReviewed(false);
  }

  function review() {
    setError('');
    setReviewed(false);
  }

  let preview = '正在读取学习记忆…';
  if (profile) {
    preview = profile.items[0]?.text || (profile.pending ? '打开画像，整理最近的学习记忆' : '和老师聊聊你的学习习惯和偏好');
  } else if (error) preview = '暂时无法读取学习记忆';
  return {profile, setProfile, action, setAction, error, reload, review, reviewed, preview};
}

type MemoryEditor = {mode:'edit' | 'delete'; item:LearningMemory; text:string};

function Memory({memories, talk, busy, onClear}: Pick<Props, 'talk' | 'busy' | 'onClear'> & {
  memories: ReturnType<typeof useMemories>;
}) {
  const {learn, dialogue, setDialogue, refresh} = useStudent();
  const navigate = useNavigate();
  const {profile, setProfile, action, setAction, error, reload, review, reviewed} = memories;
  const [editor, setEditor] = useState<MemoryEditor | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [failure, setFailure] = useState('');
  const [notice, setNotice] = useState('');
  const feedback = useRef<HTMLParagraphElement>(null);
  const reviewing = action === 'review' || (profile?.pending && !reviewed && !error);
  const locked = busy || !!action || reviewing;
  const canStart = !locked && !editor && !confirmClear;
  const length = Array.from(editor?.text || '').length;
  const text = editor?.text.trim() || '';
  const hasHistory = dialogue?.history.some(line => line.role === 'user');
  const hasAnswers = Boolean(learn?.evidence.submissions);

  useEffect(() => {
    if (failure) feedback.current?.scrollIntoView({block:'nearest'});
  }, [failure]);

  function reset() {
    setEditor(null);
    setConfirmClear(false);
    setFailure('');
    setNotice('');
  }

  async function commit() {
    if (!editor || locked) return;
    const {item, mode} = editor;
    setAction(mode === 'edit' ? 'save' : 'delete');
    setFailure('');
    try {
      const updated = mode === 'edit'
        ? await api.saveMemory(item.id, text, item.revision)
        : await api.deleteMemory(item.id, item.revision);
      setProfile(updated);
      refresh();
      setEditor(null);
      setNotice(mode === 'edit' ? '记忆已更新' : '已删除这条记忆');
    } catch (err) {
      setFailure(errorText(err));
    } finally {
      setAction('');
    }
  }

  async function clear() {
    if (locked) return;
    setAction('clear');
    setFailure('');
    try {
      const cleared = await api.clearDialogue();
      onClear();
      setDialogue(cleared);
      setConfirmClear(false);
      setNotice('对话已清除，学情画像已保留');
      reload();
    } catch (err) {
      setFailure(errorText(err));
    } finally {
      setAction('');
    }
  }

  function begin(item: LearningMemory, mode: MemoryEditor['mode']) {
    reset();
    setEditor({mode, item, text:item.text});
  }

  const empty = profile && !profile.items.length && !profile.pending;
  return <div className="journal__memory" onKeyDown={event => {
    if (event.key === 'Escape' && (editor || confirmClear)) {
      event.stopPropagation();
      if (!locked) reset();
    }
  }}>
    {notice && <p role="status" className="memory-notice">{notice}</p>}
    {error ? <p role="alert">{error}
      <button disabled={!canStart} onClick={profile ? review : reload}>{profile ? '重新整理' : '重新读取'}</button>
    </p> : !profile ? <p role="status">{busy ? '交流结束后更新学习记忆…' : '正在读取学习记忆…'}</p>
      : reviewing && <p role="status">正在整理学习记忆…</p>}
    {empty && <div className="memory-empty">
      <h2>还没有学习记忆</h2>
      <p>和老师聊聊平时怎么学、哪里容易卡住，或你喜欢的讲解方式。</p>
      <button onClick={talk}>和老师聊聊<ArrowRight size={16}/></button>
    </div>}
    {profile && kinds.map(([kind, label]) => {
      const items = profile.items.filter(item => item.kind === kind);
      if (!items.length) return null;
      return <section className="memory-group" key={kind} aria-label={label}>
        <h2>{label}</h2>
        <div>{items.map(item => {
          const active = editor?.item.id === item.id;
          return <article className="memory-entry" key={item.id}>
            {active && editor.mode === 'edit' ?
              <textarea autoFocus aria-label="记忆内容" aria-invalid={length > 120} rows={3} disabled={locked}
                value={editor.text} onChange={event => setEditor({...editor, text:event.target.value})}/>
              : <p>{item.text}</p>}
            {active ? <>
              <div className="memory-controls">
                {editor.mode === 'edit'
                  ? <span role={length > 120 ? 'alert' : undefined}>{length} / 120</span>
                  : <span>删除这条记忆？</span>}
                <button autoFocus={editor.mode === 'delete'} disabled={locked} onClick={reset}>取消</button>
                {editor.mode === 'edit' ?
                  <button className="sh-btn sh-btn--primary sh-btn--sm" disabled={locked || !text || length > 120 || text === item.text}
                    onClick={commit}>{action === 'save' ? '保存中…' : '保存修改'}</button> :
                  <button disabled={locked} onClick={commit}>{action === 'delete' ? '删除中…' : '确认删除'}</button>}
              </div>
              {failure && <p ref={feedback} role="alert">{failure}
                <button onClick={() => {reset(); reload();}}>重新读取</button>
              </p>}
            </> : <div className="memory-controls">
              <span>{sources[item.source]}{item.edited && ' · 已由我修改'}</span>
              <button aria-label="编辑记忆" title="编辑记忆" disabled={!canStart}
                onClick={() => begin(item, 'edit')}><Pencil size={16}/></button>
              <button aria-label="删除记忆" title="删除记忆" disabled={!canStart}
                onClick={() => begin(item, 'delete')}><Trash2 size={16}/></button>
            </div>}
          </article>;
        })}</div>
      </section>;
    })}
    {profile?.pending && reviewed && !error && !reviewing && <p className="memory-more">
      还有更早的交流待整理。<button disabled={!canStart} onClick={review}>继续整理</button>
    </p>}
    {(hasAnswers || hasHistory) && <footer className="memory-footer">
      {hasAnswers && <button onClick={() => navigate('/learn')}>查看作答依据<ArrowRight size={16}/></button>}
      {hasHistory && (confirmClear ? <div>
        <p>将永久清除首页和课堂的全部对话记录。学情画像、学习计划、伴学规则和答题记录都会保留。</p>
        <button disabled={locked} onClick={clear}>{action === 'clear' ? '清除中…' : '确认永久清除对话'}</button>
        <button autoFocus disabled={locked} onClick={reset}>取消</button>
        {failure && <p ref={feedback} role="alert">{failure}</p>}
      </div> : <button disabled={!canStart} onClick={() => {reset(); setConfirmClear(true);}}>清除对话记录</button>)}
    </footer>}
  </div>;
}

function useRules(open: boolean) {
  const [saved, setSaved] = useState<TeachingRules | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (!open) {
      if (draft === null) {
        setSaved(null);
        setNotice('');
      }
      return;
    }
    if (saved) return;
    let current = true;
    void api.teachingRules().then(rules => {
      if (!current) return;
      setSaved(rules);
      setError('');
    }).catch(err => { if (current) setError(errorText(err)); });
    return () => { current = false; };
  }, [open, saved, draft, retry]);

  async function save() {
    if (!saved || busy || draft === null) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const updated = await api.saveTeachingRules({text:draft.trim(),revision:saved.revision});
      setSaved(updated);
      setDraft(null);
      setNotice(updated.text ? '已保存' : '已清空');
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }
  function edit(text: string) {
    setDraft(text === saved?.text ? null : text);
    setNotice('');
  }
  function reload() {
    setError('');
    setSaved(null);
    setDraft(null);
    setRetry(n => n+1);
  }
  return {saved, text:draft ?? saved?.text ?? '', busy, notice, error, save, edit, reload};
}

function Rules({saved, text, busy, notice, error, save, edit, reload}: ReturnType<typeof useRules>) {
  return <div className="journal__page" tabIndex={0}>
    <div className="journal__rules">
      <h2><label htmlFor="teaching-rules">你希望我怎么讲？</label></h2>
      <p>首页交流和课堂答疑时，先生与才女都会参考这份偏好。</p>
      {saved ? <>
        <textarea id="teaching-rules" rows={3} maxLength={300} disabled={busy} value={text}
          placeholder="例如，先用日常的例子讲，遇到难题先给我一点提示。"
          onChange={e => edit(e.target.value)} />
        <div className="journal__actions">
          <span>{text.length} / 300</span>
          <span role="status">{notice}</span>
          <button className="sh-btn sh-btn--primary" disabled={busy || text.trim()===saved.text} onClick={save}>
            <Check size={16}/>{busy ? '正在保存…' : !text.trim() && saved.text ? '清空规则' : '保存规则'}
          </button>
        </div>
      </> : !error && <p>正在读取规则…</p>}
      {error && <p role="alert">{error}<button onClick={reload}>{saved && text !== saved.text ? '放弃本次修改，重新读取' : '重新读取'}</button></p>}
    </div>
  </div>;
}
