import { useEffect, useRef, useState } from 'react';
import { portraits, useStudent } from '../../app/student';
import type { Articulation } from './articulation';
import type { Acting } from './gesture';
import { animatePortrait, prepareRig } from './portrait';
import './dot.css';

export type DotState = 'idle' | 'speaking' | 'thinking' | 'listening' | 'paused';
type Props = Acting & {
  levelRef: React.MutableRefObject<number>;
  articulation: React.MutableRefObject<Articulation>;
};

export default function DotAvatar({levelRef, articulation, ...acting}: Props) {
  const {voice} = useStudent();
  const canvas = useRef<HTMLCanvasElement>(null);
  const image = useRef<HTMLImageElement>(null);
  const current = useRef(acting);
  current.current = acting;
  const [animatedVoice, setAnimatedVoice] = useState<typeof voice | null>(null);
  const [generation,retry] = useState(0);

  useEffect(() => {
    let disposed = false;
    let release: (() => void) | undefined;
    const el = canvas.current!;
    const portrait = image.current!;
    setAnimatedVoice(null);
    function lost(event:Event) {
      event.preventDefault();
      setAnimatedVoice(null);
      release?.();
      release = undefined;
    }
    const restore = () => retry(id=>id+1);
    el.addEventListener('webglcontextlost',lost);
    el.addEventListener('webglcontextrestored',restore);
    void Promise.all([prepareRig(voice), portrait.decode()]).then(([rig]) => {
      if (disposed) return;
      release = animatePortrait(el, portrait, voice, rig, current, levelRef, articulation);
      if (release) setAnimatedVoice(voice);
    }).catch(() => {
      if (disposed) return;
      window.addEventListener('online',restore,{once:true});
    });
    return () => {
      disposed = true;
      el.removeEventListener('webglcontextlost',lost);
      el.removeEventListener('webglcontextrestored',restore);
      window.removeEventListener('online',restore);
      release?.();
    };
  },[levelRef,articulation,voice,generation]);

  return <div className="dot-portrait" data-state={acting.state} data-live={animatedVoice === voice} data-view="portrait">
    <img ref={image} src={portraits[voice]} alt={voice==='male'?'宋风先生':'宋风才女'}/>
    <canvas width="640" height="800" ref={canvas} aria-hidden />
  </div>;
}
