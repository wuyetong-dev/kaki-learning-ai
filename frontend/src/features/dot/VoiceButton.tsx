import { useEffect, useRef, useState } from 'react';
import { LoaderCircle, Mic, Square } from 'lucide-react';
import { api } from '../../app/api';
import { startAction } from '../../app/telemetry';
import { errorText } from '../../app/student';
import { monitorSpeech, type VoiceActivity } from './speechEndpoint';
import './voice.css';

type Props = {
  onStart: () => void;
  onText: (value: string) => void;
  onEnd?: () => void;
  onProcessing?: (busy: boolean) => void;
  disabled?: boolean;
  className?: string;
};

export default function VoiceButton({ onStart, onText, onEnd, onProcessing, disabled, className }: Props) {
  const [stage, setStage] = useState<'ready' | 'request' | 'recording' | 'upload'>('ready');
  const [activity, setActivity] = useState<VoiceActivity>('waiting');
  const [message, setMessage] = useState('');
  const active = useRef<AbortController>();
  const recorder = useRef<MediaRecorder>();
  const processing = useRef(false);
  const callbacks = useRef({ onText, onEnd, onProcessing });
  callbacks.current = { onText, onEnd, onProcessing };

  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    if (!message) return;
    const timer = window.setTimeout(() => setMessage(''), 5200);
    return () => window.clearTimeout(timer);
  }, [message]);

  function finish() {
    if (!active.current) return;
    active.current.abort();
    active.current = undefined;
    recorder.current = undefined;
    setStage('ready');
    if (processing.current) {
      processing.current = false;
      callbacks.current.onProcessing?.(false);
    }
    callbacks.current.onEnd?.();
  }

  function toggle() {
    if (stage === 'recording') {
      if (recorder.current?.state === 'recording') recorder.current.stop();
      return;
    }
    if (active.current) {
      finish();
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      setMessage('此浏览器暂时无法录音，请用文字交流。');
      return;
    }
    onStart();
    setMessage('');
    setStage('request');
    const controller = new AbortController();
    active.current = controller;
    const { signal } = controller;
    const cancel = (event: KeyboardEvent) => {
      if (event.key === 'Escape') finish();
    };
    window.addEventListener('keydown', cancel, { signal });
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
      .then(stream => {
        const release = () => stream.getTracks().forEach(track => track.stop());
        if (signal.aborted) return release();
        signal.addEventListener('abort', release);
        const mic = new MediaRecorder(stream);
        recorder.current = mic;
        const chunks: Blob[] = [];
        mic.ondataavailable = event => chunks.push(event.data);
        function stop() {
          if (mic.state === 'recording') mic.stop();
        }
        const started = performance.now();
        let heard: VoiceActivity = 'waiting';
        const disconnect = monitorSpeech(stream, (state) => {
          heard = state;
          setActivity(state);
        }, stop);
        const limit = window.setTimeout(stop, 29000);
        function stopCapture() {
          window.clearTimeout(limit);
          disconnect();
          release();
          signal.removeEventListener('abort', stopCapture);
        }
        signal.removeEventListener('abort', release);
        signal.addEventListener('abort', stopCapture);
        mic.onstop = async () => {
          if (signal.aborted) return;
          stopCapture();
          const audio = new Blob(chunks, { type: mic.mimeType });
          if (heard === 'waiting' || !audio.size || performance.now() - started < 200) {
            finish();
            setMessage('没有听清，请靠近麦克风再说一次。');
            return;
          }
          processing.current = true;
          callbacks.current.onProcessing?.(true);
          setStage('upload');
          try {
            const result = await api.transcribe(audio, signal);
            if (signal.aborted) return;
            const phrase = result.text.trim();
            finish();
            if (phrase) {
              recognized();
              callbacks.current.onText(phrase);
            } else setMessage('没听清，请再说一次。');
          } catch (error) {
            if (signal.aborted) return;
            finish();
            setMessage(errorText(error));
          }
        };
        mic.onerror = () => {
          if (signal.aborted) return;
          finish();
          setMessage('录音中断，请再试一次。');
        };
        mic.start();
        const recognized = startAction('voice');
        setStage('recording');
        // 预热失败时仍保留本次录音，交由正式转写请求处理和提示。
        void api.prepareSpeechRecognition(signal).catch(() => {});
      })
      .catch(error => {
        if (signal.aborted) return;
        finish();
        setMessage(error.name === 'NotAllowedError' ? '麦克风权限未开启，仍可打字交流。' : '未能打开麦克风，仍可打字交流。');
      });
  }

  const hint = {
    ready: message, request: '等待麦克风授权，点击取消',
    recording: activity === 'manual' ? '正在听，再按一次说完' : '说完自动发送，点击可提前结束',
    upload: '正在识别，点击取消',
  }[stage];
  return <button type="button" className={className} data-voice={stage} onClick={toggle}
    data-speech={stage === 'recording' ? activity : undefined}
    aria-pressed={stage === 'recording'} aria-label={hint || '语音输入'} title={hint || '语音输入'}
    disabled={disabled && stage === 'ready'}>
    {stage === 'ready' ? <Mic /> : stage === 'recording' ? <Square fill="currentColor" /> : <LoaderCircle />}
    {hint && <span className="voice-hint" role="status">{hint}</span>}
  </button>;
}
