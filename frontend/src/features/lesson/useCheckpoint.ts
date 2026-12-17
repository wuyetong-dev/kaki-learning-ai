import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type Lesson } from '../../app/api';

export type Cursor = { index: number; elapsedMs: number; done: boolean };
type Checkpoint = Required<Parameters<typeof api.savePosition>[1]>;

function pendingPosition(key: string): Checkpoint | null {
  try {
    const point = JSON.parse(sessionStorage.getItem(key) ?? 'null');
    // 旧版离线记录来自原讲稿，补发时也要保留它当时的版本。
    return point ? { ...point, round: point.round ?? 1, scriptKey: point.scriptKey ?? '' } : null;
  } catch {
    return null;
  }
}

function storePending(key: string, point: Checkpoint | null) {
  try {
    if (point) sessionStorage.setItem(key, JSON.stringify(point));
    else sessionStorage.removeItem(key);
  } catch {
    // 禁止浏览器存储时，仍向后端同步。
  }
}

function restore(lesson: Lesson, pending: Checkpoint | null): Cursor {
  const saved = lesson.position;
  const localAhead = pending && pending.updatedMs > (saved?.updatedMs ?? 0)
    && lesson.segments[pending.segmentIndex]?.id === pending.segmentId;
  const point = localAhead ? pending : saved;
  const found = lesson.segments.findIndex((seg) => seg.id === point?.segmentId);
  const index = found >= 0 ? found : 0;
  const segment = lesson.segments[index];
  if (point?.done && index === lesson.segments.length - 1) {
    return { index, elapsedMs: segment.audioMs, done: true };
  }
  const sameScript = (point?.scriptKey ?? '') === (segment.scriptKey ?? '');
  const offset = sameScript ? point?.elapsedMs ?? 0 : 0;
  const elapsedMs = Math.max(0, Math.min(segment.audioMs - 1, offset));
  return { index, elapsedMs, done: false };
}

/** 只缓存尚未确认的课位。刷新碰上上一笔请求仍在路上时，按同一个时间戳重试。 */
export function useCheckpoint(lesson: Lesson, studentId: string | number) {
  const key = `edu:position:${studentId}:${lesson.id}${lesson.round > 1 ? ':' + lesson.round : ''}`;
  const [initial] = useState(() => restore(lesson, pendingPosition(key)));
  const [unsynced, setUnsynced] = useState(false);
  const pending = useRef<Checkpoint | null>(null);
  const latest = useRef(lesson.position?.updatedMs ?? 0);

  const retry = useCallback(async () => {
    const point = pending.current;
    if (!point) return;
    try {
      await api.savePosition(lesson.id, point);
      if (pending.current !== point) return;
      pending.current = null;
      if (pendingPosition(key)?.updatedMs === point.updatedMs) storePending(key, null);
      setUnsynced(false);
    } catch {
      if (pending.current === point) setUnsynced(true);
    }
  }, [lesson.id, key]);

  useEffect(() => {
    const point = pendingPosition(key);
    if (point && point.updatedMs > latest.current && lesson.segments[point.segmentIndex]?.id === point.segmentId) {
      latest.current = point.updatedMs;
      pending.current = point;
      void retry();
    }
    window.addEventListener('online', retry);
    return () => window.removeEventListener('online', retry);
  }, [key, lesson, retry]);

  const save = useCallback((cursor: Cursor) => {
    latest.current = Math.max(latest.current + 1, Date.now());
    const segment = lesson.segments[cursor.index];
    const point = {
      round: lesson.round ?? 1,
      segmentIndex: cursor.index,
      segmentId: segment.id,
      scriptKey: segment.scriptKey ?? '',
      elapsedMs: cursor.elapsedMs,
      done: cursor.done,
      updatedMs: latest.current,
    };
    pending.current = point;
    storePending(key, point);
    void retry();
  }, [key, lesson, retry]);

  return { initial, save, retry, unsynced };
}
