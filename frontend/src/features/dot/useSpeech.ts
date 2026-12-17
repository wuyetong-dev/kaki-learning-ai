import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type SpeechTrack, type Voice } from '../../app/api';
import { attachMeter, useArticulation } from './articulation';

export function useSpeech(voice: Voice) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const meter = useRef<ReturnType<typeof attachMeter> | null>(null);
  const active = useRef<AbortController>();
  const level = useRef(0);
  const [track, setTrack] = useState<(SpeechTrack & {text:string}) | null>(null);
  const [status, setStatus] = useState<'idle' | 'loading' | 'speaking' | 'error'>('idle');
  const [muted, setMuted] = useState(() => localStorage.getItem('kaki:quiet') === 'yes');
  const articulation = useArticulation(audio, track, status === 'speaking', track?.text ?? '');

  const stop = useCallback(() => {
    active.current?.abort();
    active.current = undefined;
    level.current = 0;
    setStatus('idle');
    setTrack(null);
  }, []);

  useEffect(() => {
    stop();
    return () => {
      active.current?.abort();
      void meter.current?.context.close();
      meter.current = null;
      audio.current = null;
    };
  }, [voice, stop]);

  function prepare() {
    if (!audio.current) {
      audio.current = new Audio();
      try {
        meter.current = attachMeter(audio.current);
      } catch {
        // 原生媒体元素仍可使用随语音返回的发音时间。
      }
    }
    void meter.current?.context.resume().catch(() => {});
    return audio.current;
  }

  async function play(text: string, prepared?: Partial<SpeechTrack>) {
    stop();
    if (!text) return;
    const element = prepare();
    const controller = new AbortController();
    const {signal} = controller;
    active.current = controller;
    setStatus('loading');
    let frame = 0;
    let timeout = 0;
    function fail() {
      if (signal.aborted) return;
      stop();
      setStatus('error');
    }
    function wait() {
      cancelAnimationFrame(frame);
      level.current = 0;
      setStatus('loading');
      window.clearTimeout(timeout);
      timeout = window.setTimeout(fail, 15000);
    }
    function tick() {
      level.current = meter.current?.read() ?? 0;
      frame = requestAnimationFrame(tick);
    }
    signal.addEventListener('abort', () => {
      window.clearTimeout(timeout);
      cancelAnimationFrame(frame);
      element.pause();
      element.removeAttribute('src');
      element.load();
    }, { once: true });
    wait();
    try {
      const clip = prepared?.audioUrl
        ? { ...prepared, audioUrl: prepared.audioUrl, audioMs: prepared.audioMs ?? 0 }
        : await api.speech(text, voice, signal);
      if (signal.aborted) return;
      setTrack({...clip, text});
      element.addEventListener('waiting', wait, {signal});
      element.addEventListener('error', fail, {signal});
      element.addEventListener('ended', stop, {signal});
      element.addEventListener('playing', () => {
        if (element.paused) return;
        window.clearTimeout(timeout);
        cancelAnimationFrame(frame);
        setStatus('speaking');
        tick();
      }, {signal});
      element.src = clip.audioUrl;
      await element.play();
    } catch {
      fail();
    }
  }

  function toggle() {
    localStorage.setItem('kaki:quiet', muted ? 'no' : 'yes');
    if (!muted) stop();
    setMuted(!muted);
  }

  return { play, prepare, stop, muted, toggle, status, level, articulation };
}
