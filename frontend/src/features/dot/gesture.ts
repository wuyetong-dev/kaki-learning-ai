import { lips, type Articulation } from './articulation';
import type { DotState } from './DotAvatar';

export type Acting = {
  state: DotState;
  expression: 'welcome' | 'explain' | 'praise' | 'ask' | 'coach' | 'answer';
  gaze?: {x:number; y:number} | null;
  point?: boolean;
  approach?: boolean;
  present?: boolean;
};
const between = (min:number, max:number) => min + Math.random() * (max - min);
const clamp = (v:number) => Math.min(1, Math.max(0,v));
function smooth(v:number) {
  const x = clamp(v);
  return x*x*(3-2*x);
}

// 依照课堂近景的实际内唇缝调整下颌开度，展唇比撮唇开得更大。
const aperture = [0, .32, 1, .86, .44, .58, .12, .1, 0];

// 先生指读时由眼睛跟踪板书，头部保留讲解重音和倾听时的点头。
export function createGesture(faceStudent = false) {
  let nextBlink = between(1.1,3.6);
  let nextLook = 1;
  let lastGlance: Acting['gaze'] = null;
  let glanceUntil = 0;
  let lookX = 0, lookY = 0, blink = 0;
  let turn = 0, tilt = 0, pitch = 0, approach = 0;
  let eyeX = 0, eyeY = 0, trunk = 0, relax = .17, beat = 0;
  let lean = 0, gesture = 0, side = 0, wrist = 0;
  let smile = 0, brow = 0, energy = 0, talking = 0;
  let measured = false, quiet = 0;
  let lastChange = 0, nextBeat = .45, accent = -10, strength = 0;
  let previousState: DotState = 'idle';
  let previousExpression = '';
  let last = 0;

  return function sample(time:number, acting:Acting, sound:Articulation, amplitude:number, reduce:boolean, boardAbove=false) {
    const dt = Math.min(.09,Math.max(.001,time-last));
    last = time;
    const ease = (old:number, goal:number, seconds:number) => old+(goal-old)*(1-Math.exp(-dt/seconds));
    const {state, expression} = acting;
    const speaking = state === 'speaking';
    const listening = state === 'listening';
    const coaching = expression==='coach' && state==='idle';
    const thinking = state === 'thinking' || coaching;
    const question = speaking && (sound.questioning || (!sound.timed && expression === 'ask'));
    const target = speaking && !question ? acting.gaze : null;
    const praising = expression === 'praise' && state==='idle';
    const greeting = expression === 'welcome';
    if (state !== previousState || expression !== previousExpression) {
      lastChange = time;
      nextLook = time;
      nextBeat = time+.22;
      if (thinking) nextBlink = Math.min(nextBlink,time+.12);
      previousState = state;
      previousExpression = expression;
    }
    const age = time - lastChange;
    if (faceStudent && target) {
      // 手可以停在一个字上继续讲解，眼神短暂停留后回到学生。跨词或换行再看一眼。
      if (!lastGlance || (time > glanceUntil+.65 && Math.hypot(target.x-lastGlance.x,target.y-lastGlance.y)>.075)) {
        glanceUntil = time+(lastGlance ? .74 : 1.05);
        lastGlance = target;
      }
      nextLook = time+.55;
      lookX = 0;
      lookY = 0;
    } else {
      lastGlance = null;
    }
    if (time > nextLook) {
      const aside = speaking && !target && expression!=='answer' && age > .9 && Math.abs(lookX)<2 && Math.random()<.24;
      nextLook = time + (aside ? between(.36,.67) : between(1.1,2.6));
      lookX = aside ? between(2.8,4.1) : between(-1.65,1.65);
      lookY = aside ? 1.6 : between(-.74,.82);
    }
    const closing = time - nextBlink;
    blink = smooth(closing/.075) * (1-smooth((closing-.095)/.134));
    if (closing>.24) nextBlink = time+between(listening ? 1.7 : 2.45,5.65);

    const board = target && !faceStudent ? .61+target.x*.35 : 0;
    const reflect = thinking ? 1-smooth((age-(coaching ? .6 : 1.65))/.84) : 0;
    const attention = listening || question || (!speaking && expression==='ask');
    let horizontal = lookX*.69+(reflect*.54+board)*7.6;
    let vertical = lookY+reflect*3.3;
    if (target && (!faceStudent || time < glanceUntil)) {
      vertical = lookY+(target.y-.45)*6;
      if (faceStudent) {
        horizontal = (boardAbove ? 3.5 : 8)+target.x*2.5;
        if (boardAbove) vertical = -3.2;
      }
    }
    eyeX = ease(eyeX, attention ? 0 : horizontal,.043);
    eyeY = ease(eyeY, attention ? 0 : vertical,.054);
    turn = ease(turn,attention ? 0 : board || reflect*.27+lookX*.045,.19);
    const breath = Math.sin(time*1.62 - .55*Math.cos(time*.64));
    const inclination = attention ? -.034 : thinking ? .027 : .006;
    lean = ease(lean, speaking ? side : 0, .48);
    tilt = ease(tilt, inclination + Math.sin(time*1.39)*.009 + board*.024 + lean*.023,.33);
    approach = ease(approach,attention ? .029 : thinking ? -.01 : lean*.013,.39);
    trunk = ease(trunk, (listening?10:0) + turn*12 + 4*Math.sin(time*.87) + lean*11,.48);
    energy = ease(energy,speaking ? amplitude : 0,amplitude > energy ? .022 : .063);
    talking = ease(talking,speaking ? 1 : 0,.08);
    if (time > nextBeat && (listening || (speaking && (sound.emphasis > .54 || (!sound.timed && energy>.53))))) {
      strength = listening ? .38 : between(.55,1);
      accent = time;
      side = between(-1,1);
      gesture = between(.12,.9);
      nextBeat = time + (listening ? between(2,4.8) : between(1.45,3.3));
    }
    const since = time-accent;
    const accentShape = strength*smooth(since/.16)*(1-smooth((since-.16)/.37));
    const nod = praising ? 14*smooth(age/.27)*(1-smooth((age-.29)/.41)) : 0;
    const trackHeight = target && !faceStudent ? (target.y-.46)*14 : 0;
    pitch = ease(pitch,(listening ? 3 : reflect*9)+accentShape*6+nod+trackHeight,.096);
    const wave = strength*smooth(since/.28)*(1-smooth((since-.38)/.8));
    const handTarget = speaking ? (target ? -.18 : .3 + gesture*.65) : greeting ? .28 : .98;
    relax = ease(relax,handTarget,.48);
    beat = ease(beat,speaking ? wave : 0,.095);
    wrist = ease(wrist,beat,.105);
    const joy = praising ? .86 : listening || coaching ? .26 : greeting ? .18 : expression==='answer' ? .14 : .045;
    smile = ease(smile,joy*(1-reflect)+accentShape*.14,.18);
    brow = ease(brow,(question ? .53 : attention ? .29 : .06)+accentShape*.36+(thinking ? .21 : 0),.13);

    const timed = speaking && sound.timed;
    // 静音或未取得过音量时，保留完整的词界口型。短时弱音收颌，响起时更快放开。
    measured = speaking && !sound.muted && (measured || amplitude > .015);
    const softness = measured && timed ? 1 - clamp(amplitude * 3) : 0;
    quiet = measured && timed ? ease(quiet,softness,softness > quiet ? .032 : .018) : 0;
    const fallback = energy>.55 ? lips.open : lips.soft;
    const from = timed ? sound.from : lips.closed;
    const to = timed ? sound.to : fallback;
    // 音量调节两帧间的过渡。响音向开口侧移动，轻声向收口侧移动，端点保留辅音。
    const change = aperture[to] - aperture[from];
    const pressure = measured ? .85 - 1.8*quiet : 0;
    const mix = timed ? sound.mix + change*pressure*sound.mix*(1-sound.mix) : clamp(energy*1.8);
    const jaw = (aperture[from] + change*mix) * (1 - .45*quiet) * talking;
    const movement = reduce ? 0 : 1;
    return {
      mouth: [from,to,mix,jaw],
      head: [turn*movement,tilt*movement,pitch*movement,approach*movement],
      attention: [eyeX*movement,eyeY*movement,blink*movement,0],
      body: [trunk*movement,breath*4*movement,relax*movement,beat*movement],
      shoulder: [lean*movement,wrist*movement,0,0],
      expression: [smile*movement,brow*movement,talking,0],
    };
  };
}
