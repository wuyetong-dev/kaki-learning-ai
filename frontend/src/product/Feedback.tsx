import { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { req } from '../app/api';
import { eventId } from '../app/telemetry';
import { errorText } from '../app/student';
import './feedback.css';

type Ticket = {
  id: string;
  category: string;
  message: string;
  state: string;
  reply: string;
  created_at: string;
  updated_at: string;
};
type Inbox = { items: Ticket[]; samples: {id: string; label: string}[]; more: boolean };

export default function Feedback({onClose}: {onClose: () => void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [requestId, setRequestId] = useState(eventId);
  const [category, setCategory] = useState('意见建议');
  const [message, setMessage] = useState('');
  const [sample, setSample] = useState('');
  const [inbox, setInbox] = useState<Inbox>();
  const [page, setPage] = useState(1);
  const [revision, refresh] = useState(0);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [receipt, setReceipt] = useState('');

  useEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    return () => modal.close();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setInbox(undefined);
    setError('');
    void req<Inbox>('/feedback?page=' + page, {signal:controller.signal})
      .then(data => { if (!controller.signal.aborted) setInbox(data); })
      .catch(err => { if (!controller.signal.aborted) setError(errorText(err)); });
    return () => controller.abort();
  }, [page, revision]);

  async function submit() {
    if (busy || !message.trim()) return;
    setBusy(true);
    setError('');
    setReceipt('');
    try {
      const ticket = await req<Ticket>('/feedback', {
        method:'POST', body:JSON.stringify({requestId, message, category, sample}),
      });
      setReceipt('反馈已提交，编号 ' + ticket.id.slice(0, 8) + '。可在下方查看处理进度。');
      setMessage('');
      setSample('');
      setRequestId(eventId());
      setPage(1);
      refresh(value => value + 1);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return <dialog ref={dialog} className="account student-feedback" aria-label="用户反馈"
    onCancel={event => { if (busy) event.preventDefault(); else onClose(); }}>
    <div>
      <h2>用户反馈<button type="button" aria-label="关闭" disabled={busy} onClick={onClose}><X size={20}/></button></h2>
      <form onSubmit={event => {event.preventDefault(); void submit();}}>
        <label>反馈类型
          <select disabled={busy} value={category} onChange={event => {setCategory(event.target.value); setSample('');}}>
            {['意见建议','学习计划','课程与资料','课堂体验','练习批改','账号问题','其他'].map(item =>
              <option key={item}>{item}</option>)}
          </select>
        </label>
        {category === '练习批改' && !!inbox?.samples.length && <label>关联最近的练习（可选）
          <select disabled={busy} value={sample} onChange={event => setSample(event.target.value)}>
            <option value="">只提交文字说明</option>
            {inbox.samples.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
        </label>}
        <label>问题或建议
          <textarea rows={4} required disabled={busy} value={message} maxLength={1000}
            onChange={event => {setMessage(event.target.value); setReceipt('');}}
            placeholder="请描述遇到的问题或希望改进的地方，避免填写个人信息和密码。" />
        </label>
        {error && <p role="alert">{error}</p>}
        {receipt && <p role="status">{receipt}</p>}
        <button className="sh-btn sh-btn--primary" disabled={busy || !message.trim()}>{busy ? '提交中…' : '提交反馈'}</button>
      </form>
      <div className="student-feedback__row">
        <h3>我的反馈</h3>
        <button type="button" disabled={busy} onClick={() => refresh(value => value + 1)}>刷新进度</button>
      </div>
      {!inbox && !error && <p>正在读取反馈…</p>}
      {inbox?.items.length === 0 && <p>暂无反馈记录</p>}
      {inbox?.items.map(item => <article key={item.id}>
        <div><b>{item.category}</b><span>{item.state}</span></div>
        <small>{item.created_at.slice(0,16).replace('T',' ')} · {item.id.slice(0,8)}</small>
        <p>{item.message}</p>
        {item.reply && <blockquote>
          <b>管理端回复</b> <small>{item.updated_at.slice(0,16).replace('T',' ')}</small>
          <p>{item.reply}</p>
        </blockquote>}
      </article>)}
      {(page > 1 || inbox?.more) && <div className="student-feedback__row">
        <button disabled={page <= 1 || busy} onClick={() => setPage(page-1)}>上一页</button>
        <button disabled={!inbox?.more || busy} onClick={() => setPage(page+1)}>下一页</button>
      </div>}
    </div>
  </dialog>;
}
