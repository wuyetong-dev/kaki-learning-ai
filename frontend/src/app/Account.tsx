import { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { api } from './api';
import { useStudent, errorText, portraits } from './student';

export default function Account({close}: {close: () => void}) {
  const {me, setMe, voice, setVoice, dialogue, learn} = useStudent();
  const modal = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState<'register'|'login'>('register');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const hasActivity = me.plan || learn?.position.updatedAt || dialogue?.history.length;
  useEffect(() => {
    const el = modal.current!;
    el.showModal();
    return () => { el.close(); };
  }, []);
  async function submit(data: FormData) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const student = await api.account(me.guest ? mode : 'logout', String(data.get('name') || '').trim(), String(data.get('password') || ''));
      setMe(student);
      close();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }
  return <dialog className="account" ref={modal} aria-label="个人账户" onCancel={close}
    onClick={e => { if (e.target === e.currentTarget) close(); }}>
    <div>
      <h2>{me.guest ? '选择伴学老师' : me.name}<button aria-label="关闭" onClick={close}><X size={20}/></button></h2>
      <div className="account__teachers">
        {(['male','female'] as const).map(key =>
          <button key={key} aria-pressed={key === voice} onClick={() => setVoice(key)}>
            <img src={portraits[key]} alt="" />{key==='male'?'宋风先生':'宋风才女'}
          </button>)}
      </div>
      <form onSubmit={e => {e.preventDefault(); void submit(new FormData(e.currentTarget));}}>
        {me.guest && <>
          <div className="account__mode">
            <button type="button" aria-pressed={mode==='register'} onClick={() => {setMode('register');setError('');}}>注册</button>
            <button type="button" aria-pressed={mode==='login'} onClick={() => {setMode('login');setError('');}}>登录</button>
          </div>
          {mode === 'login' && hasActivity ? <p>登录后会切换到已有账号。想保留这次访客记录，请先注册。</p> :
            mode === 'register' && <p>注册后可以在其他设备上接着学。</p>}
          <label>用户名<input name="name" minLength={2} maxLength={24} autoComplete="username" placeholder="2 至 24 个字符" required /></label>
          <label>密码<input name="password" type="password" minLength={8} maxLength={128} autoComplete={mode === 'register' ? 'new-password' : 'current-password'} placeholder="至少 8 位" required /></label>
        </>}
        {error && <p role="alert">{error}</p>}
        <button className="sh-btn sh-btn--primary" disabled={busy}>{busy?'请稍候…':me.guest ? mode==='register'?'注册并保留进度':'登录':'退出登录'}</button>
      </form>
    </div>
  </dialog>;
}
