import { useEffect, useRef, useState } from 'react';
import { Check, X } from 'lucide-react';
import { saveTheme, themes, type Theme } from './theme';

// 墙面与书案共用底图，只给明亮且偏粉的墙面叠色。
export function StudyWall({theme}: {theme: Theme}) {
  if (theme.id === 'pink') return null;
  const [red, green, blue] = theme.id === 'celadon' ? [.075, .205, .205] : [.282, .278, .255];
  return <svg width="0" height="0" aria-hidden="true" style={{position:'absolute'}}>
    <defs>
      <filter id="study-wall" x="0" y="0" width="100%" height="100%" colorInterpolationFilters="sRGB">
        <feColorMatrix in="SourceGraphic" result="wall" values={`
          .16 .65 .19 0 ${red}
          .16 .65 .19 0 ${green}
          .16 .65 .19 0 ${blue}
          2   0   6   0 -2.2`}/>
        <feColorMatrix in="SourceGraphic" result="rose" values="
          0 0 0 0 0
          0 0 0 0 0
          0 0 0 0 0
          14 -39 25 0 -.04"/>
        <feComposite in="wall" in2="rose" operator="in"/>
      </filter>
    </defs>
  </svg>;
}

type Props = {theme: Theme; change: (theme: Theme) => void; close: () => void};

export default function Settings({theme, change, close}: Props) {
  const modal = useRef<HTMLDialogElement>(null);
  const [saved, setSaved] = useState(true);
  useEffect(() => {
    const dialog = modal.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);

  return <dialog className="settings" ref={modal} aria-labelledby="settings-title" onCancel={close}
    onClick={event => { if (event.target === event.currentTarget) close(); }}>
    <div>
      <h2 id="settings-title">设置<button aria-label="关闭设置" onClick={close}><X size={20}/></button></h2>
      <h3 id="theme-title">主题颜色</h3>
      <div className="settings__themes" role="group" aria-labelledby="theme-title">
        {themes.map(option => <button key={option.id} aria-pressed={theme.id === option.id}
          onClick={() => {change(option); setSaved(saveTheme(option));}}>
          <span style={{backgroundColor:option.color}}>
            {theme.id === option.id && <Check size={18} aria-hidden/>}
          </span>
          {option.name}
        </button>)}
      </div>
      {!saved && <p role="status">浏览器未能保存设置，所选主题仅在本次打开时生效。</p>}
    </div>
  </dialog>;
}
