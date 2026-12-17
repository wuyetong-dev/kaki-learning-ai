import { eventId, todayPlayed, track } from '../../app/telemetry';

/** 一次进入、备课和开播共用同一编号。没有课文、题目或学生标识。 */
export function enterLesson() {
  let id = eventId();
  const enteredAt = performance.now();
  track('enter', id);
  let clickedAt: number | undefined;
  let started = false;
  let submitted = false;

  return {
    prepared() {
      track('prepare_ready', id, Math.round(performance.now() - enteredAt));
    },
    prepareFailed() {
      track('prepare_error', id);
    },
    click() {
      // 显式重试和重听复用已备好的讲稿，自动重载、切段和继续播放沿用原尝试。
      if (clickedAt !== undefined || submitted) {
        id = eventId();
        track('enter', id);
        started = false;
        submitted = false;
      }
      clickedAt = performance.now();
      track('click', id);
    },
    playing(lessonId: string, audio: HTMLAudioElement, level?: number) {
      if (started || clickedAt === undefined) return;
      const muted = audio.muted || audio.volume === 0;
      // 先跳过语音开头的静默帧。没有电平数据时仅确认已播放，不猜测首声耗时。
      if (!muted && level === 0) return;
      started = true;
      const elapsed = level === undefined ? undefined : Math.round(performance.now() - clickedAt);
      if (muted) track('muted', id);
      else track('play', id, elapsed);
      todayPlayed(lessonId);
    },
    failed(kind: 'audio_error' | 'play_error') {
      track(kind, id);
    },
    finish() {
      if (started) track('finish', id);
    },
    submit() {
      if (submitted) return;
      submitted = true;
      track('submit', id);
    },
  };
}

export type LessonEvents = ReturnType<typeof enterLesson>;
