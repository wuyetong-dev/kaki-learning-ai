import type { AskTurn, BoardElement, Lesson, Op, Rect, Segment, SpeechMark } from '../../app/api';
import { charWidth, layoutLine } from '../board/chalk';
import { questionEnds } from '../dot/articulation';

type Word = { at: number; end: number; box: Rect; centers: number[]; source: string; label: boolean };
type Cue = { at: number; until: number; box: Rect; priority: number; source?: string; words?: Word[] };

function erases(op: Op, source?: string) {
  return op.kind === 'clear' || (op.kind === 'remove' && op.id === source)
    || (op.kind === 'add' && op.element.id === source);
}

// 合成器可能将整句诗标成一个词。词与词之间保留真实停顿，只有词内按字数分配时间。
function speechClock(marks: SpeechMark[]) {
  return marks.flatMap(({text, startMs, endMs}) => {
    const duration = (endMs - startMs) / text.length;
    return text.split('').map((ch, i) => ({
      ch, at: startMs + duration * i, end: startMs + duration * (i + 1),
    }));
  });
}

// 有的讲稿只解释句中的地名，不连读全句，后端整句匹配会退回段落中点。
// 提前写出这行诗，沿用真实课位重建时也应看到同一板面。禁止跨过清板或同名替换。
export function alignVerse(segment: Segment): Segment {
  const { ops, speechMarks } = segment;
  if (!speechMarks?.length || !ops.some(op => op.kind === 'add' && op.element.id.startsWith('poem-'))) return segment;
  const clock = speechClock(speechMarks);
  const spoken = clock.map(glyph => glyph.ch).join('');
  const timed = ops.map(op => {
    if (op.kind !== 'add' || !op.element.id.startsWith('poem-')) return op;
    const lead = op.element.render.text?.slice(0, 2);
    if (!lead || lead.length < 2) return op;
    const offset = spoken.indexOf(lead);
    if (offset < 0) return op;
    const onset = clock[offset].at;
    if (onset >= op.at) return op;
    const at = Math.max(0, Math.round(onset - 320));
    if (ops.some(other => other !== op && other.at >= at && other.at <= op.at && erases(other, op.element.id))) return op;
    return { ...op, at };
  });
  return { ...segment, ops: timed.sort((a, b) => a.at - b.at) };
}

function lineTarget(element: BoardElement, word: string): Rect | undefined {
  const { text, size = 30, x = element.bbox.x, y = element.bbox.y } = element.render;
  if (!text?.includes(word)) return;
  for (const [lineNumber, line] of text.split('\n').entries()) {
    const offset = line.indexOf(word);
    if (offset < 0) continue;
    const chars = layoutLine(line, size);
    const start = Array.from(line.slice(0, offset)).length;
    const left = chars[start].x;
    const end = chars[start + word.length - 1];
    const right = end.x + charWidth(end.ch, size);
    return { x: x + left, y: y + lineNumber * size * 1.34, w: right - left, h: size * 1.18 };
  }
}

// 优先原句中的地名和诗眼。改字对照表中单列在行首的字，优先于它在例句中的同名出现。
function targetFor(visible: Map<string, BoardElement>, word: string, compare: boolean) {
  let best: { box: Rect; source: string; rank: number } | undefined;
  for (const element of visible.values()) {
    if (element.type !== 'text' || /^ask-[qa]/.test(element.id)) continue;
    const box = lineTarget(element, word);
    if (!box) continue;
    const label = compare && element.render.text?.startsWith(word + '　');
    const rank = label ? 4 : element.id.startsWith('poem-') ? 3 : element.id.endsWith('title') ? 1 : 2;
    if (!best || rank > best.rank) best = { box, source: element.id, rank };
  }
  return best;
}

// 短词凝视词心，长句按发音中点连续指读。两个临近词只换落点，不收手再举起。
function follow(words: Word[], ms: number) {
  let i = 0;
  while (i + 1 < words.length && ms >= words[i + 1].at) i++;
  const { box, centers, at, end } = words[i];
  const next = words[i + 1];
  let x = box.x + box.w / 2;
  let y = box.y;
  const width = box.w / (centers.length || 1);
  if (centers.length) {
    let index = 0;
    while (index + 1 < centers.length && ms >= centers[index + 1]) index++;
    const duration = (centers[index + 1] ?? centers[index]) - centers[index];
    const progress = duration > 0 ? Math.max(0, (ms - centers[index]) / duration) : 0;
    x = box.x + (index + .5 + progress) * width;
  }
  if (next) {
    const start = Math.max(at, next.at - 420, Math.min(end, next.at - 220));
    if (ms > start) {
      const progress = (ms - start) / (next.at - start);
      const destination = next.box.x + next.box.w / (2 * (next.centers.length || 1));
      const weight = progress ** 2 * (3 - 2 * progress);
      x += (destination - x) * weight;
      y += (next.box.y - y) * weight;
    }
  }
  return { lookAt: { x: x - width / 2, y, w: width, h: box.h }, focus: ms >= words[0].at ? box : null };
}

function erasedBy(cue: Cue, op: Op) {
  return erases(op, cue.source) || cue.words?.some(word => erases(op, word.source));
}

export function planPerformance(lesson: Lesson, index: number, track: Segment | AskTurn, replyAt: number,
  marks: SpeechMark[] = track.speechMarks ?? []) {
  const cues: Cue[] = [];
  const pointers: Cue[] = [];
  const open: number[] = [];
  const visible = new Map<string, BoardElement>();
  function apply(op: Op) {
    if (op.kind === 'clear') visible.clear();
    if (op.kind === 'remove') visible.delete(op.id);
    if (op.kind === 'add') visible.set(op.element.id, op.element);
  }
  for (const segment of lesson.segments.slice(0, index)) segment.ops.forEach(apply);
  if ('answer' in track) {
    for (const op of lesson.segments[index].ops) if (op.at <= replyAt) apply(op);
  }
  for (const op of track.ops) {
    const at = op.at;
    if (op.kind === 'pointer') {
      const source = 'target_element_id' in op && typeof op.target_element_id === 'string' ? op.target_element_id : undefined;
      const pointer = { at, until: at + (op.ms ?? 2000), box: op.bbox, source, priority: 5 };
      pointers.unshift(pointer);
      cues.push(pointer);
    } else if (op.kind === 'add') {
      const { type, render, bbox: box, id: source } = op.element;
      if (type === 'annotate' || type === 'circle' || type === 'arrow') {
        cues.push({ at, until: at + 1450, box, source, priority: render.style === 'underline' ? 2 : 3 });
      } else if (type === 'text') {
        cues.push({ at, until: at + 1000, box, source, priority: 1 });
      }
    }
  }

  const text = 'answer' in track ? track.answer : track.narration;
  const questions = questionEnds(text, marks);
  const waitForAnswer = 'label' in track && index === lesson.segments.length - 1
    && /轮到你|随堂练习|作答/.test(track.label);
  const glyphs = speechClock(marks);
  const spoken = glyphs.map(glyph => glyph.ch).join('');
  let nextOp = 0, consumed = 0;
  let previous: Cue | undefined;
  for (let offset = 0; offset < glyphs.length; offset++) {
    const at = glyphs[offset].at;
    while (nextOp < track.ops.length && track.ops[nextOp].at <= at) {
      const op = track.ops[nextOp++];
      if (previous && erasedBy(previous, op)) previous = undefined;
      apply(op);
    }
    const phrase = spoken.slice(offset, offset + 8);
    if (/^(我们|一起|读一|第一|第二|第三|最后|比如|例如|意思|所以|也就是|换成|你看|想一想|如果|因为|把这|它给|可是|但是|四句)/.test(phrase)
      && at - (open[open.length - 1] ?? -4000) > 3300) open.push(at);
    if (offset < consumed) continue;
    const compare = /^(?:.只[是写]|.是使|.还写)/.test(phrase)
      || /(?:改成|换成|换回|定在|圈掉)$/.test(spoken.slice(Math.max(0, offset - 2), offset));
    const key = compare || phrase[1] === '字' || /(?:注意这个|它说)$/.test(spoken.slice(Math.max(0, offset - 4), offset));
    for (let length = key ? 1 : phrase.length; length >= (key ? 1 : 2); length--) {
      const word = phrase.slice(0, length);
      if (!/^[\u3400-\u9fff]+$/.test(word)) continue;
      const target = targetFor(visible, word, compare);
      if (!target) continue;
      const { box, source } = target;
      const end = glyphs[offset + length - 1].end;
      const centers = length < 4 ? [] : glyphs.slice(offset, offset + length).map(g => (g.at + g.end) / 2);
      const label = target.rank === 4;
      const step = { at, end, box, centers, source, label };
      const priority = key || length >= 4 ? 4 : length >= 3 || target.rank === 3 ? 3 : 2;
      const until = end + (length >= 4 ? 440 : 720);
      const last = previous?.words?.[previous.words.length - 1];
      // 对照讲解时让手指停在同一列，读解释词不来回横跳。
      if (last?.label && !label && length <= 3 && at - last.at < 1800) break;
      const sameLine = last?.source === source && last.box.y === box.y;
      const sameColumn = label && last?.label && last.box.x === box.x;
      if (previous?.words && last && (sameLine || sameColumn) && at - last.end < 1450 && end - previous.at < 4700) {
        previous.words.push(step);
        previous.until = until;
        previous.priority = Math.max(previous.priority, priority);
      } else {
        previous = { at, until, box, source, priority, words: [step] };
        cues.push(previous);
      }
      consumed = offset + length;
      break;
    }
  }
  for (const cue of cues) {
    const erased = track.ops.find(op => op.at > cue.at && erasedBy(cue, op));
    if (erased) cue.until = Math.min(cue.until, erased.at);
  }
  // 整行标记和该行的重点字同时出现时，保留原标记，老师指向字本身。
  for (const pointer of pointers) {
    if (!pointer.source) continue;
    const spokenCue = cues.find(c => c.words && c.source === pointer.source && c.at <= pointer.at && c.until > pointer.at);
    if (spokenCue) pointer.words = spokenCue.words;
  }
  const beats: Cue[] = [];
  for (const cue of cues.sort((a, b) => b.priority - a.priority || a.at - b.at)) {
    if (beats.some(b => Math.abs(b.at - cue.at) < 2600 || (b.at < cue.until && cue.at < b.until))) continue;
    beats.push(cue);
  }
  return (ms: number) => {
    const questioning = questions.some((end, i) => ms >= end - 1060 &&
      (ms < end + 520 || (waitForAnswer && i === questions.length - 1 && ms < track.audioMs)));
    // 两步靠板、转头和抬腕要在读到重点前完成。粉笔标记仍在开口时出现。
    const cue = questioning ? undefined : beats.find(b => ms >= b.at - (b.priority >= 2 ? 720 : 320) && ms < b.until);
    const approach = !questioning && beats.some(b => b.priority >= 2 && ms >= b.at - 1840 && ms < b.until + 580);
    const present = !questioning && open.some(at => ms > at - 160 && ms < at + 1090);
    const aim = cue?.words ? follow(cue.words, ms) : { lookAt: cue?.box, focus: null };
    const marker = pointers.find(p => ms >= p.at && ms < p.until);
    const pointer = questioning ? null : marker?.box ?? aim.focus;
    return { ...aim, pointer, point: !!cue && cue.priority >= 2 && ms >= cue.at - 575, approach, present, questioning };
  };
}
