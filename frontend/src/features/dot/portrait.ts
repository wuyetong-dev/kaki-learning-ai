import type { Voice } from '../../app/api';
import type { Articulation } from './articulation';
import { createGesture, type Acting } from './gesture';
import fragment from './portrait.frag.glsl?raw';

const vertex = `
  attribute vec2 corner;
  varying vec2 vPortrait;
  void main() {
    gl_Position = vec4(corner, 0., 1.);
    vPortrait = vec2(corner.x, -corner.y)*.5+.5;
  }`;

// 原图中的面部区域和对应的 512 坐标系下的双眼中心。
export const anchors = {
  male: {crop:[263,127,1.125], eyes:[208,219,310,223]},
  female: {crop:[184,104,1], eyes:[202,233,305,233]},
};

async function loadRig(voice:Voice) {
  const base = '/assets/academy/'+voice+'-motion-v1';
  const atlas = new Image();
  atlas.src = base+'.webp';
  const [response] = await Promise.all([fetch(base+'.bin'),atlas.decode()]);
  if (!response.ok) throw new Error('动作数据加载失败');
  const fields = new Uint8Array(await response.arrayBuffer());
  if (fields.length !== 128*128*2*13 || atlas.width!==1024 || atlas.height!==864) {
    throw new Error('动作数据与形象不匹配');
  }
  return {atlas,fields};
}

export type Rig = Awaited<ReturnType<typeof loadRig>>;
const cache = new Map<Voice,Promise<Rig>>();
export function prepareRig(voice:Voice) {
  const saved = cache.get(voice);
  if (saved) return saved;
  const pending = loadRig(voice).catch(error => {
    cache.delete(voice);
    throw error;
  });
  cache.set(voice,pending);
  return pending;
}

export function animatePortrait(canvas:HTMLCanvasElement, image:HTMLImageElement, voice:Voice, rig:Rig,
  acting:React.MutableRefObject<Acting>, level:React.MutableRefObject<number>,
  articulation:React.MutableRefObject<Articulation>) {
  const gl = canvas.getContext('webgl', {alpha:true, antialias:false, premultipliedAlpha:false});
  if (!gl) return;
  const program = gl.createProgram()!;
  for (const [type, code] of [[gl.VERTEX_SHADER, vertex],[gl.FRAGMENT_SHADER,fragment]] as const) {
    const shader = gl.createShader(type)!;
    gl.shaderSource(shader,code);
    gl.compileShader(shader);
    gl.attachShader(program,shader);
    gl.deleteShader(shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    console.warn('数字人动画不可用',gl.getProgramInfoLog(program));
    gl.deleteProgram(program);
    return;
  }
  gl.useProgram(program);
  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
  gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,1,1]), gl.STATIC_DRAW);
  const attr = gl.getAttribLocation(program,'corner');
  gl.enableVertexAttribArray(attr);
  gl.vertexAttribPointer(attr,2,gl.FLOAT,false,0,0);

  const textures = ['portrait','shapes','motion'].map((name,i) => {
    const tex = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0+i);
    gl.bindTexture(gl.TEXTURE_2D,tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    if (name==='motion') {
      gl.texImage2D(gl.TEXTURE_2D,0,gl.LUMINANCE_ALPHA,128,128*13,0,gl.LUMINANCE_ALPHA,gl.UNSIGNED_BYTE,rig.fields);
    } else {
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,i===0 ? image : rig.atlas);
    }
    gl.uniform1i(gl.getUniformLocation(program,name),i);
    return tex;
  });
  gl.uniform1f(gl.getUniformLocation(program,'male'),voice==='male' ? 1 : 0);
  gl.uniform3fv(gl.getUniformLocation(program,'crop'),anchors[voice].crop);
  gl.uniform4fv(gl.getUniformLocation(program,'eyes'),anchors[voice].eyes);
  const controls = (['mouth','head','attention','body','shoulder','expression'] as const)
    .map(name=>({name,location:gl.getUniformLocation(program,name)}));
  const sample = createGesture(voice==='male' && !!canvas.closest('.cls'));
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  let animation = 0;
  let last = -100;
  const start = performance.now();
  const resize = new ResizeObserver(() => {
    const width = Math.min(canvas.clientWidth,canvas.clientHeight*.8);
    const pixels = Math.min(960,Math.max(256,Math.round(width*Math.max(1.18,devicePixelRatio))));
    canvas.width = pixels;
    canvas.height = Math.round(pixels*1.25);
    gl.viewport(0,0,canvas.width,canvas.height);
    last = -100;
  });
  resize.observe(canvas);
  const draw = (time:number) => {
    animation = requestAnimationFrame(draw);
    const state = acting.current;
    const active = state.state==='speaking';
    const interval = active ? 1000/45 : 1000/30;
    if (document.hidden || time-last < interval-1) return;
    last = time;
    const pose = sample((time-start)/1000,state,articulation.current,level.current,reduce.matches);
    for (const {name,location} of controls) gl.uniform4fv(location,pose[name]);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
  };
  draw(start);
  return () => {
    resize.disconnect();
    cancelAnimationFrame(animation);
    textures.forEach(texture=>gl.deleteTexture(texture));
    gl.deleteBuffer(buffer);
    gl.deleteProgram(program);
  };
}
