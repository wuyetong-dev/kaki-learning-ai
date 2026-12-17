import React, { useEffect, useRef, useState } from 'react';
import { ChevronRight, X } from 'lucide-react';
import { request } from './client';
import './operations.css';

const groups = {lesson:'讲义与讲稿', question:'题目', grade:'批改结果'};
const states = ['待受理', '处理中', '已解决', '已关闭'];
const verdicts = ['通过', '需修订', '已处理'];
const topics = ['学习计划', '课程与资料', '课堂体验', '练习批改', '账号问题', '意见建议', '其他'];
const dates = value => value?.slice(0,16).replace('T',' ') || '暂无记录';
const initial = {
  accounts: {scope:'全部', keyword:''},
  feedback: {category:'', state:''},
  review: {kind:'lesson', status:''},
};

function Options({values, blank}) {
  return <>
    {blank && <option value="">{blank}</option>}
    {values.map(value => <option key={value}>{value}</option>)}
  </>;
}

function Filters({page, filter, change}) {
  if (page === 'accounts') return (
    <form className="opsFilters" onSubmit={event => {
      event.preventDefault();
      change({keyword:event.currentTarget.elements.keyword.value.trim()});
    }}>
      <select aria-label="账号类型" value={filter.scope} onChange={e => change({scope:e.target.value})}>
        <Options values={['全部', '正式账号', '已停用', '访客']} />
      </select>
      <input type="search" name="keyword" maxLength={50} aria-label="账号搜索" placeholder="账号名或编号"
        onChange={e => { if (!e.target.value && filter.keyword) change({keyword:''}); }}/>
      <button className="btn">搜索</button>
    </form>
  );
  if (page === 'feedback') return (
    <div className="opsFilters">
      <select aria-label="反馈状态" value={filter.state} onChange={e => change({state:e.target.value})}>
        <Options values={states} blank="全部状态" />
      </select>
      <select aria-label="反馈类型" value={filter.category} onChange={e => change({category:e.target.value})}>
        <Options values={topics} blank="全部类型" />
      </select>
    </div>
  );
  return <div className="opsFilters">
    <div className="switch">
      {Object.entries(groups).map(([kind,name]) =>
        <button type="button" key={kind} aria-pressed={kind === filter.kind}
          onClick={() => change({kind})}>{name}</button>)}
    </div>
    <select aria-label="复核状态" value={filter.status} onChange={e => change({status:e.target.value})}>
      <Options values={['待复核',...verdicts]} blank="全部状态" />
    </select>
  </div>;
}

function Summary({page, item}) {
  if (page === 'accounts') return <>
    <div><b>{item.label}</b><small>编号 {item.id.slice(0,10)}</small></div>
    <div>{item.visits} 次访问<small>最近访问 {dates(item.lastVisit)}</small></div>
    <div>{Math.round(item.duration/60000)} 分钟学习<small>交卷 {item.submissions} 次</small></div>
    <span className={item.disabled ? 'opsFlag' : ''}>{item.guest ? '访客' : item.disabled ? '已停用' : '正常'}</span>
  </>;
  if (page === 'feedback') return <>
    <div><b>{item.category}</b><small>编号 {item.id.slice(0,8)}</small></div>
    <div className="opsPreview">{item.message}</div>
    <div>{dates(item.created_at)}<small>学生 {item.account}</small></div>
    <span className={item.state === '待受理' ? 'opsFlag' : ''}>{item.state}</span>
  </>;
  return <>
    <div><b>{item.title}</b><small>样本 {item.id.slice(0,8)}</small></div>
    <div>{item.created && <span>交卷 {dates(item.created)}</span>}
      <small>{item.updated ? '复核于 ' + dates(item.updated) : '尚未复核'}</small></div>
    <span className={item.verdict === '需修订' ? 'opsFlag' : ''}>{item.verdict}</span>
  </>;
}

function SampleContent({sample}) {
  if (!sample.content.length) return <p>未能读取原始内容，请检查该版本的记录。</p>;
  return <div className="opsExcerpt">
    {sample.content.map((block,i) => <div key={i}>
      <small>{block.label}</small>
      <p>{block.text}</p>
    </div>)}
  </div>;
}

function AccountForm({item}) {
  return <>
    <p>{item.label} · {item.id.slice(0,10)} · {item.guest ? '访客' : item.disabled ? '已停用' : '正常'}</p>
    <p>首次建立身份 {dates(item.created)}<br />最近访问 {dates(item.lastVisit)}<br/>
      共访问 {item.visits} 次，累计学习 {Math.round(item.duration/60000)} 分钟，提交 {item.submissions} 次。</p>
    {item.note && <p className="notice">上次处理于 {dates(item.changed)}<br/>{item.note}</p>}
    {!item.guest && <>
      <p>{item.disabled ? '恢复后，学生可重新登录并继续学习。' : '停用后，该账号在所有设备的会话都会失效，学习记录保留。'}</p>
      <label>处理原因<textarea required name="note" rows={3} maxLength={400} /></label>
    </>}
  </>;
}

function FeedbackForm({item, sample, openSample}) {
  return <>
    <small>反馈编号 {item.id.slice(0,8)} · 学生 {item.account} · {dates(item.created_at)}</small>
    <p className="opsMessage">{item.message}</p>
    {item.sample && (sample ? <details open>
      <summary>关联批改 · {sample.verdict || '待复核'}</summary>
      <SampleContent sample={sample}/>
      <button type="button" className="textbtn" onClick={() => openSample(sample)}>复核这份批改</button>
    </details> : <p>读取关联批改中…</p>)}
    <label>处理状态<select name="state" defaultValue={item.state}><Options values={states}/></select></label>
    <label>回复学生<textarea name="reply" rows={3} maxLength={1000} defaultValue={item.reply}
      placeholder="学生可在“我的反馈”中查看，办结前请填写处理结果。"/></label>
    <label>内部处理记录<textarea name="note" rows={2} maxLength={500} defaultValue={item.note}/></label>
  </>;
}

function ReviewForm({sample}) {
  if (!sample) return <p>正在读取样本…</p>;
  return <>
    <small>样本 {sample.id.slice(0,8)}{sample.updated && ' · 上次复核 ' + dates(sample.updated)}</small>
    <SampleContent sample={sample}/>
    <label>复核结果<select required name="verdict" defaultValue={sample.verdict}>
      <Options values={verdicts} blank="选择复核结果"/>
    </select></label>
    <label>复核结论<textarea name="note" rows={3} maxLength={1000} defaultValue={sample.note} required/></label>
    <label>处置措施<textarea name="action" rows={2} maxLength={500} defaultValue={sample.action}
      placeholder="记录需调整的地方或已经采取的措施。"/></label>
    <p>复核记录供教学团队跟进，学生原始作答和评分保留。</p>
  </>;
}

function Editor({page, item, close, saved}) {
  const dialog = useRef(null);
  const [error, report] = useState('');
  const [saving, busy] = useState(false);
  const [sample, show] = useState(null);
  const [reviewLinked, openReview] = useState(false);
  const [gradeSaved, markGrade] = useState(false);
  const reviewing = page === 'review' || reviewLinked;
  const title = reviewing ? (sample?.title || item.title) : page === 'accounts' ? '账号详情' : item.category;
  const readOnly = page === 'accounts' && item.guest;
  useEffect(() => {
    const box = dialog.current;
    box.showModal();
    return () => box.close();
  }, []);
  useEffect(() => {
    const path = page === 'review' ? item.kind + '/' + item.id : item.sample && 'grade/' + item.sample;
    if (!path) return;
    const controller = new window.AbortController();
    request('reviews/' + path, {signal:controller.signal})
      .then(data => { if (!controller.signal.aborted) show(data); })
      .catch(err => { if (!controller.signal.aborted) report(err.message); });
    return () => controller.abort();
  }, [item, page]);
  function cancel() {
    if (saving) return;
    if (reviewLinked) {
      openReview(false);
      report('');
    } else close();
  }
  async function submit(event) {
    event.preventDefault();
    if (saving || readOnly) return;
    const data = Object.fromEntries(new window.FormData(event.currentTarget));
    data.revision = reviewing ? sample.revision : item.revision;
    if (page === 'accounts') data.disabled = !item.disabled;
    const path = reviewing ? 'reviews/' + sample.kind + '/' + sample.id : page + '/' + item.id;
    busy(true);
    report('');
    try {
      await request(path, {method:'PUT', body:JSON.stringify(data)});
      if (reviewLinked) {
        show({...sample, ...data, revision:sample.revision+1});
        markGrade(true);
        openReview(false);
      } else saved();
    } catch (err) {
      report(err.message);
    } finally {
      busy(false);
    }
  }
  const saveLabel = reviewing ? '保存复核' : page === 'feedback' ? '保存处理结果' :
    item.disabled ? '恢复账号' : '停用账号';
  return <dialog ref={dialog} aria-labelledby="opsTitle" className="opsDialog" onCancel={event => {
    event.preventDefault();
    cancel();
  }}>
    <div className="dialogBody">
      <div className="spread">
        <h2 id="opsTitle">{title}</h2>
        <button type="button" className="smallIcon" aria-label="关闭" disabled={saving} onClick={cancel}><X size={18}/></button>
      </div>
      {page === 'feedback' && <form hidden={reviewLinked} onSubmit={submit} id="feedbackUpdate">
        <FeedbackForm item={item} sample={sample} openSample={() => {openReview(true); report('');}}/>
        {gradeSaved && <p role="status">关联批改的复核记录已保存。</p>}
      </form>}
      {page === 'accounts' && <form id="accountUpdate" onSubmit={submit}><AccountForm item={item}/></form>}
      {reviewing && <form id="reviewUpdate" onSubmit={submit}><ReviewForm sample={sample}/></form>}
      <div className="sticky">
        {error && <p role="alert">{error}</p>}
        <div className="actions">
          <button className="btn" type="button" disabled={saving} onClick={cancel}>
            {reviewLinked ? '返回反馈' : '关闭窗口'}
          </button>
          {!readOnly && <button form={reviewing ? 'reviewUpdate' : page === 'feedback' ? 'feedbackUpdate' : 'accountUpdate'}
            className={'btn primary' + (page === 'accounts' && !item.disabled ? ' opsDanger' : '')}
            disabled={saving || (reviewing && !sample?.content.length)}>
            {saving ? '保存中…' : saveLabel}
          </button>}
        </div>
      </div>
    </div>
  </dialog>;
}

export default function Operations({page, refreshKey}) {
  const [filter, update] = useState({...initial[page], page:1});
  const [data, show] = useState(null);
  const [item, edit] = useState(null);
  const [error, report] = useState('');
  const [notice, notify] = useState('');
  const [version, refresh] = useState(0);
  useEffect(() => {
    const controller = new window.AbortController();
    const signal = controller.signal;
    const list = page === 'accounts'
      ? request('accounts/search', {method:'POST', body:JSON.stringify(filter), signal})
      : request((page === 'feedback' ? 'feedback?' : 'reviews?') + new window.URLSearchParams(filter), {signal});
    show(null);
    report('');
    list.then(result => {
      if (signal.aborted) return;
      if (!result.items.length && filter.page > 1) update({...filter,page:filter.page-1});
      else show(result);
    }).catch(err => { if (!signal.aborted) report(err.message); });
    return () => controller.abort();
  }, [filter, page, version, refreshKey]);
  function change(fields) {
    notify('');
    update({...filter, page:1, ...fields});
  }
  function saved() {
    edit(null);
    notify(page === 'feedback' ? '处理结果已保存。' : page === 'review' ? '复核记录已保存。' :
      item.disabled ? '账号已恢复。' : '账号已停用。');
    refresh(n => n + 1);
  }
  return <section className="panel operations">
    <div className="opsBar">
      <Filters page={page} filter={filter} change={change}/>
      <small>{data && '共 ' + data.total + ' 条'}</small>
    </div>
    {page === 'review' && <p className="fine">仅抽查非个人上传课程的教学内容。样本已隐藏身份和常见联系方式。</p>}
    {page === 'accounts' && <p className="fine">访问按采集启用后的会话统计，学习时长与交卷包含此前的记录。访客可查看使用情况。</p>}
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p className="blank">正在读取…</p>}
    {data?.items.length === 0 && <p className="blank">暂无符合条件的记录</p>}
    {data?.items.map(row => <button className={'opsRow opsRow-' + page} key={row.id} onClick={() => {
      edit(row);
      notify('');
    }}>
      <Summary page={page} item={row}/><ChevronRight size={17}/>
    </button>)}
    {data?.total > 20 && <div className="opsPager">
      <button className="btn" disabled={filter.page <= 1} onClick={() => change({page:filter.page-1})}>上一页</button>
      <small>{filter.page} / {Math.ceil(data.total/20)}</small>
      <button className="btn" disabled={filter.page*20 >= data.total} onClick={() => change({page:filter.page+1})}>下一页</button>
    </div>}
    {item && <Editor page={page} item={item} close={() => edit(null)} saved={saved}/>}
  </section>;
}
