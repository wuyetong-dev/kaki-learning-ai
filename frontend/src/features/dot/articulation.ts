import { useEffect, useRef, type RefObject } from 'react';
import type { pinyin as romanize } from 'pinyin-pro';
import { api, type SpeechMark, type SpeechTrack } from '../../app/api';

export function attachMeter(audio: HTMLAudioElement) {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  context.createMediaElementSource(audio).connect(analyser).connect(context.destination);
  const samples = new Float32Array(analyser.fftSize);
  function read() {
    analyser.getFloatTimeDomainData(samples);
    let energy = 0;
    for (const sample of samples) energy += sample * sample;
    return Math.min(1, Math.sqrt(energy / samples.length) * 6);
  }
  return { context, read };
}

// 图集前九格是闭唇、小开口、开口、展唇开口、展唇、圆唇、撮唇、微笑与抿唇。
export const lips = {closed:0, soft:1, open:2, wide:3, spread:4, round:5, purse:6, smile:7, press:8};
type Cue = { at: number; pose: number; emphasis: number };
export type Articulation = {
  from: number; to: number; mix: number; emphasis: number; timed: boolean;
  questioning: boolean; muted?: boolean;
};

function nucleus(sound: string) {
  if (/^(zh|ch|sh|r|z|s|c)i$/.test(sound)) return lips.soft;
  if (/ong|uo|ou|^o$|^bo$|^po$|^mo$|^fo$/.test(sound)) return lips.round;
  if (/a/.test(sound)) return /i|y/.test(sound) ? lips.wide : lips.open;
  // 撮唇图在近景几乎闭合。保留它做起音，发出 u / ü 时放开到圆唇。
  if (/[üu]/.test(sound) && !sound.includes('e')) return lips.round;
  if (/i|ie|üe|^y/.test(sound)) return lips.spread;
  if (sound.includes('e')) return lips.wide;
  return lips.soft;
}

function keyframes(marks: SpeechMark[], pinyin: typeof romanize) {
  const keys: Cue[] = [];
  let previousEnd = -1000;
  for (const mark of marks) {
    const syllables = pinyin(mark.text, {type:'all', toneType:'none'}).filter(item => item.isZh);
    const {startMs:start, endMs:end} = mark;
    if (!syllables.length || end <= start) continue;
    const duration = (end - start) / syllables.length;
    const afterPause = start - previousEnd > 80;
    if (afterPause) {
      keys.push({ at:previousEnd + 25, pose:lips.closed, emphasis:0 });
      keys.push({ at:start - 15, pose:lips.closed, emphasis:0 });
    }
    // 服务端只标记词边界。词内按普通话声母、韵腹和韵尾估算协同发音。
    syllables.forEach(({initial, final, pinyin:sound}, index) => {
      const at = start + duration * index;
      const shape = nucleus(sound);
      const rounded = /^(u|ü)/.test(final);
      let onset = rounded || initial === 'w' ? lips.purse : lips.soft;
      if (/^[bpm]$/.test(initial)) onset = lips.press;
      else if (initial === 'f') onset = lips.closed;
      else if (/^(zh|ch|sh|r)$/.test(initial)) onset = lips.purse;
      else if (afterPause && index === 0) onset = lips.closed;
      const emphasis = index === 0 && start - previousEnd > 180 ? 1 : Math.min(.72, duration / 560);
      // 实播能量低谷在词头附近，元音重心偏后。不要在前一个字仍发声时抢先收口。
      keys.push({ at, pose:onset, emphasis:0 });
      keys.push({ at:at + duration * .5, pose:shape, emphasis });
      let endPose = shape;
      if (/ai$|ei$|ui$/.test(final)) endPose = lips.spread;
      else if (/ao$|ou$|iu$/.test(final)) endPose = lips.purse;
      else if (/n[g]?$/.test(final)) endPose = lips.soft;
      keys.push({ at:at + duration * .82, pose:endPose, emphasis:emphasis * .42 });
    });
    previousEnd = end;
  }
  keys.push({at:previousEnd + 50, pose:lips.closed, emphasis:0});
  return keys;
}

// 合成服务省略标点。把原话中的问号对齐到实际读出的最后一个词。
export function questionEnds(text: string, marks: SpeechMark[]) {
  let cursor = 0;
  const ends: number[] = [];
  for (const mark of marks) {
    const start = text.indexOf(mark.text, cursor);
    if (start < 0) continue;
    cursor = start + mark.text.length;
    if (/^[」』”）\s]*[?？]/.test(text.slice(cursor))) ends.push(mark.endMs);
  }
  return ends;
}

export type CompletedMarks = { track: SpeechTrack; marks: SpeechMark[] };

export function useArticulation(audio: RefObject<HTMLAudioElement>, track: SpeechTrack | null,
  playing: boolean, text: string, onMarks?: (data: CompletedMarks) => void) {
  const articulation = useRef<Articulation>({ from:0, to:0, mix:0, emphasis:0, timed:false, questioning:false });
  useEffect(() => {
    const frame = articulation.current;
    frame.questioning = false;
    if (!playing || !track) {
      frame.timed = false;
      frame.emphasis = 0;
      return;
    }
    let keys: Cue[] = [];
    let questions: number[] = [];
    let index = 1;
    let animation = 0;
    const controller = new AbortController();
    async function update(marks: SpeechMark[]) {
      if (!marks.length) return;
      const {pinyin} = await import('pinyin-pro');
      if (controller.signal.aborted) return;
      keys = keyframes(marks, pinyin);
      questions = questionEnds(text, marks);
      index = 1;
    }
    void update(track.speechMarks ?? []).catch(() => { /* 拼音模块离线时用音量驱动 */ });
    if (track.speechMarksUrl) {
      void api.speechMarks(track.speechMarksUrl, controller.signal).then(data => {
        if (controller.signal.aborted || !data.speechMarks?.length) return;
        onMarks?.({ track, marks: data.speechMarks });
        return update(data.speechMarks);
      }).catch(() => { /* 后续词界缺失时使用实际音量驱动 */ });
    }
    function read() {
      animation = requestAnimationFrame(read);
      const media = audio.current;
      // 用合成帧中真正显示的唇缝校准。提交口型到屏幕显示之间还有一至两帧。
      const time = (media?.currentTime ?? 0) * 1000 - 22;
      frame.muted = media?.muted;
      frame.questioning = questions.some(end => time > end - 860 && time < end + 360);
      frame.timed = Boolean(media && !media.paused && keys.length > 1 && time < keys[keys.length - 1].at);
      if (!frame.timed) {
        frame.emphasis = 0;
        return;
      }
      if (time < keys[index - 1].at) index = 1;
      while (index < keys.length - 1 && time > keys[index].at) index++;
      const left = keys[index - 1];
      const right = keys[index];
      const u = Math.max(0, Math.min(1, (time - left.at) / Math.max(1, right.at - left.at)));
      frame.from = left.pose;
      frame.to = right.pose;
      frame.mix = u * u * (3 - 2 * u);
      frame.emphasis = left.emphasis + (right.emphasis - left.emphasis) * u;
    }
    read();
    return () => {
      controller.abort();
      cancelAnimationFrame(animation);
    };
  }, [audio, track, playing, text, onMarks]);
  return articulation;
}
