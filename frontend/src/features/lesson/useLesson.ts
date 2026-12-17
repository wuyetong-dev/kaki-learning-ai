import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, type AskTurn, type BoardElement, type Lesson, type Op } from '../../app/api';
import { useCheckpoint, type Cursor } from './useCheckpoint';
import type { LessonEvents } from './lessonEvents';
import { attachMeter, useArticulation, type CompletedMarks } from '../dot/articulation';
import { alignVerse, planPerformance } from './performance';

type Phase = 'ready' | 'loading' | 'playing' | 'paused' | 'thinking' | 'reading' | 'ended';
type Playback = {
  phase: Phase;
  cursor: Cursor;
  reply: AskTurn | null;
  replyMs: number;
  error: string;
};

function applyOps(board: Map<string, BoardElement>, ops: Op[], elapsedMs: number) {
  for (const op of ops) {
    if (op.at > elapsedMs) continue;
    if (op.kind === 'clear') board.clear();
    if (op.kind === 'remove') board.delete(op.id);
    if (op.kind === 'add') board.set(op.element.id, op.element);
  }
}

/** 以实际课位重建板面，临时插问在副本上落笔，不改变原来的课。 */
function useBoard(source: Lesson, playback: Playback, completed: CompletedMarks | null) {
  const lesson = useMemo(() => ({ ...source, segments: source.segments.map(alignVerse) }), [source]);
  const { cursor, reply, replyMs, phase } = playback;
  const segment = lesson.segments[cursor.index];
  const lessonMs = cursor.done || (!reply && phase === 'reading') ? Infinity : cursor.elapsedMs;
  const turnMs = phase === 'reading' ? Infinity : replyMs;
  const count = segment.ops.filter((op) => op.at <= lessonMs).length;
  const replyCount = reply?.ops.filter((op) => op.at <= turnMs).length ?? 0;
  const elements = useMemo(() => {
    const board = new Map<string, BoardElement>();
    for (const seg of lesson.segments.slice(0, cursor.index)) applyOps(board, seg.ops, Infinity);
    applyOps(board, segment.ops.slice(0, count), Infinity);
    if (reply) applyOps(board, reply.ops.slice(0, replyCount), Infinity);
    return [...board.values()];
  }, [lesson, cursor.index, segment, count, reply, replyCount]);

  const track = reply ?? segment;
  const clock = reply ? turnMs : lessonMs;
  const fresh = useMemo(() => {
    const ids = new Set<string>();
    for (const op of track.ops) {
      if (op.kind === 'add') ids.add(op.element.id);
    }
    return ids;
  }, [track]);

  const replyAt = reply ? cursor.elapsedMs : 0;
  const marks = completed?.track === (reply ?? source.segments[cursor.index]) ? completed.marks : track.speechMarks;
  const score = useMemo(() => planPerformance(lesson, cursor.index, track, replyAt, marks),
    [lesson, cursor.index, track, replyAt, marks]);
  return { elements, fresh, ...score(clock) };
}

export function useLesson(lesson: Lesson, studentId: string | number, events: LessonEvents) {
  const { initial, save, retry, unsynced } = useCheckpoint(lesson, studentId);
  const [view, setView] = useState<Playback>({
    phase: initial.done ? 'ended' : 'ready',
    cursor: initial,
    reply: null,
    replyMs: 0,
    error: '',
  });
  const [lastAnswer, setLastAnswer] = useState<AskTurn | null>(null);
  const current = useRef(view);
  const audioRef = useRef<HTMLAudioElement>(null);
  const meter = useRef<ReturnType<typeof attachMeter> | null>(null);
  const levelRef = useRef(0);
  const frame = useRef(0);
  const stallTimer = useRef(0);
  const generation = useRef(0);
  const request = useRef<AbortController | null>(null);
  const returnPhase = useRef<Phase>(view.phase);
  const lastSave = useRef(0);
  const [completed, setCompleted] = useState<CompletedMarks | null>(null);
  const board = useBoard(lesson, view, completed);
  const segment = lesson.segments[view.cursor.index];
  const articulation = useArticulation(audioRef, view.reply ?? segment, view.phase === 'playing',
    view.reply?.answer ?? segment.narration, setCompleted);

  // 异步回调只读取最新的轨道和课位，避免播放旧音频或旧请求的回复。
  const update = useCallback((patch: Partial<Playback>) => {
    current.current = { ...current.current, ...patch };
    setView(current.current);
  }, []);

  const capture = useCallback(() => {
    const audio = audioRef.current;
    const state = current.current;
    if (!audio || state.phase !== 'playing') return;
    const elapsedMs = Math.round(audio.currentTime * 1000);
    if (state.reply) update({ replyMs: elapsedMs });
    else update({ cursor: { ...state.cursor, elapsedMs } });
  }, [update]);

  const stopAudio = useCallback(() => {
    generation.current += 1;
    cancelAnimationFrame(frame.current);
    window.clearTimeout(stallTimer.current);
    levelRef.current = 0;
    const audio = audioRef.current;
    if (audio) {
      audio.onplaying = audio.onwaiting = audio.onended = audio.onerror = null;
      audio.onloadedmetadata = null;
      audio.pause();
    }
  }, []);

  const pause = useCallback((interrupt = false) => {
    const state = current.current;
    if (state.phase !== 'playing' && state.phase !== 'loading') {
      // 打字期间切换镜头再聚焦，保留第一次打断时的续讲意图。
      if (interrupt && !state.reply && state.phase !== 'thinking' && state.phase !== 'paused') {
        returnPhase.current = state.phase;
      }
      return;
    }
    capture();
    stopAudio();
    if (!state.reply) {
      save(current.current.cursor);
      returnPhase.current = interrupt ? 'playing' : 'paused';
    }
    update({ phase: 'paused' });
  }, [capture, stopAudio, save, update]);

  function backToLesson(resume: boolean) {
    request.current?.abort();
    request.current = null;
    stopAudio();
    const previous = returnPhase.current;
    update({ reply: null, replyMs: 0, phase: previous === 'playing' ? 'paused' : previous });
    if (resume && previous === 'playing') play();
  }

  function next(reading = false) {
    stopAudio();
    const { cursor } = current.current;
    if (cursor.index === lesson.segments.length - 1) {
      if (!reading) events.finish();
      const end = { ...cursor, elapsedMs: lesson.segments[cursor.index].audioMs, done: true };
      update({ cursor: end, phase: 'ended' });
      returnPhase.current = 'ended';
      save(end);
      return;
    }
    const point = { index: cursor.index + 1, elapsedMs: 0, done: false };
    update({ cursor: point, phase: reading ? 'reading' : 'paused' });
    returnPhase.current = current.current.phase;
    save(point);
    if (!reading) play();
  }

  function play() {
    const { phase, reply } = current.current;
    if (!reply && (phase === 'ready' || phase === 'reading')) events.click();
    playTrack(false);
  }

  function playTrack(retrying: boolean) {
    const audio = audioRef.current;
    const { cursor, reply, replyMs, phase } = current.current;
    if (!audio || phase === 'thinking' || phase === 'ended') return;
    stopAudio();
    const token = generation.current;
    const track = reply ?? lesson.segments[cursor.index];
    const start = reply ? replyMs : cursor.elapsedMs;
    const fallback = (kind: 'audio_error' | 'play_error') => {
      if (generation.current !== token) return;
      capture();
      stopAudio();
      // 切段或断线时媒体错误和 play() 拒绝可能同时到达。只重载当前音轨一次，
      // 期间的暂停、提问和离开页面都会清掉定时器，不重新发送学生的问题。
      if (!retrying && track.audioUrl && navigator.onLine) {
        update({phase:'loading'});
        stallTimer.current = window.setTimeout(() => playTrack(true), 260);
        return;
      }
      update({ phase: 'reading' });
      if (!reply) {
        events.failed(kind);
        returnPhase.current = 'reading';
      }
    };
    if (!track.audioUrl) {
      fallback('audio_error');
      return;
    }
    try {
      meter.current ??= attachMeter(audio);
      if (meter.current.context.state === 'suspended') {
        void meter.current.context.resume().catch(() => fallback('play_error'));
      }
    } catch {
      // Web Audio 不可用时保留原生音频播放和字幕。
    }
    update({ phase: 'loading', error: '' });
    const waiting = () => {
      cancelAnimationFrame(frame.current);
      if (current.current.phase === 'playing') update({phase:'loading'});
      levelRef.current = 0;
      window.clearTimeout(stallTimer.current);
      stallTimer.current = window.setTimeout(() => {
        fallback(audio.readyState < HTMLMediaElement.HAVE_CURRENT_DATA ? 'audio_error' : 'play_error');
      }, reply ? 12000 : 5500);
    };
    waiting();

    const mediaFailure = () => {
      const error = audio.error;
      fallback(error && error.code !== MediaError.MEDIA_ERR_DECODE ? 'audio_error' : 'play_error');
    };
    audio.onerror = mediaFailure;
    audio.onwaiting = waiting;
    audio.onended = () => {
      if (generation.current !== token || !audio.ended) return;
      if (reply) backToLesson(true);
      else {
        // 后台标签页可能不执行动画帧，用音轨走完确认播放，不补造首声耗时。
        if (audio.currentTime > start / 1000) events.playing(lesson.id, audio);
        next();
      }
    };
    audio.onplaying = () => {
      if (generation.current !== token || audio.paused) return;
      window.clearTimeout(stallTimer.current);
      cancelAnimationFrame(frame.current);
      update({ phase: 'playing' });
      let position = audio.currentTime;
      let advanced = performance.now();
      const tick = () => {
        if (generation.current !== token) return;
        const progressed = audio.currentTime > position && !audio.paused && !audio.seeking;
        // 有些设备触发 playing 后音频时钟仍停在首帧，也没有 waiting 事件。
        if (audio.currentTime !== position || document.hidden) {
          position = audio.currentTime;
          advanced = performance.now();
        } else if (!audio.paused && performance.now() - advanced > 4000) {
          fallback('play_error');
          return;
        }
        levelRef.current = audio.paused ? 0 : meter.current?.read() ?? 0;
        if (!reply && progressed) {
          events.playing(lesson.id, audio, meter.current ? levelRef.current : undefined);
        }
        const now = current.current;
        const ms = now.reply ? now.replyMs : now.cursor.elapsedMs;
        if (Math.abs(audio.currentTime * 1000 - ms) >= 50) capture();
        if (!reply && Date.now() - lastSave.current >= 3000 && audio.currentTime > 0) {
          lastSave.current = Date.now();
          save(current.current.cursor);
        }
        frame.current = requestAnimationFrame(tick);
      };
      frame.current = requestAnimationFrame(tick);
    };

    if (retrying || audio.getAttribute('src') !== track.audioUrl || audio.error) {
      audio.src = track.audioUrl;
      audio.load();
    }
    // 回答结束必须先恢复原音源，再从学生打断的毫秒位置续讲。
    if (start || audio.currentTime) audio.currentTime = start / 1000;
    void audio.play().catch(mediaFailure);
  }

  function readFrom(index: number) {
    if (index < 0 || index >= lesson.segments.length) return;
    stopAudio();
    const cursor = { index, elapsedMs: 0, done: false };
    update({ phase: 'reading', cursor });
    returnPhase.current = 'reading';
    save(cursor);
  }

  function replay() {
    stopAudio();
    update({ phase: 'ready', cursor: { index: 0, elapsedMs: 0, done: false } });
    returnPhase.current = 'ready';
    play();
  }

  async function ask(question: string) {
    if (request.current || !question.trim()) return false;
    if (current.current.phase !== 'paused') pause(true);
    const controller = new AbortController();
    request.current = controller;
    const {id: segmentId, scriptKey} = lesson.segments[current.current.cursor.index];
    update({ phase: 'thinking', reply: null, replyMs: 0, error: '' });
    try {
      const reply = await api.ask({
        lessonId: lesson.id, segmentId, scriptKey, question, requestId: crypto.randomUUID(),
      }, controller.signal);
      if (controller.signal.aborted) return false;
      if (reply.resumeSegmentId !== segmentId || !reply.answer) throw new Error('这条回答没有对应到当前段落。');
      setLastAnswer(reply);
      update({ phase: 'paused', reply });
      play();
      return true;
    } catch {
      if (!controller.signal.aborted) {
        backToLesson(false);
        update({ error: '暂时没能回答，问题已保留，可以重新提问。' });
      }
      return false;
    } finally {
      if (request.current === controller) request.current = null;
    }
  }

  useEffect(() => {
    const audio = audioRef.current;
    const pauseBeforeLeaving = () => pause();
    window.addEventListener('pagehide', pauseBeforeLeaving);
    return () => {
      window.removeEventListener('pagehide', pauseBeforeLeaving);
      const state = current.current;
      if (state.phase === 'playing' && !state.reply && audio) {
        save({ ...state.cursor, elapsedMs: Math.round(audio.currentTime * 1000) });
      }
      request.current?.abort();
      stopAudio();
      audio?.pause();
      void meter.current?.context.close();
      meter.current = null;
    };
  }, [pause, save, stopAudio]);

  const { index, elapsedMs } = view.cursor;
  const spentMs = lesson.segments.slice(0, index).reduce((sum, segment) => sum + segment.audioMs, elapsedMs);
  return {
    ...view, ...board, spentMs, audioRef, levelRef, articulation, lastAnswer, unsynced, retry,
    seg: lesson.segments[index], play, pause, ask, backToLesson, next, readFrom, replay,
  };
}
