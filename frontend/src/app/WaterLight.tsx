import { useEffect, useRef } from 'react';

type Ripple = { x: number; y: number; born: number; strength: number };

// 反光从侧面斜落到墙上。只在折射线聚拢的地方增加白光，间隙完全透出原景。
function paintLight(frame: ImageData, time: number, ripple: Ripple | null) {
  const {width, height, data} = frame;
  const phase = time * .24;
  const age = ripple ? time - ripple.born : 0;
  for (let row = 0; row < height; row++) {
    const y = row / height;
    const drift = row * .097;
    const swell = Math.sin(drift * .48 + phase) + .52 * Math.cos(drift - phase * .69);
    for (let col = 0; col < width; col++) {
      const x = col / width;
      const slope = y - x * .105;
      const upper = (slope - .14) / .12;
      const lower = (slope - .62) / .135;
      const light = (.56 * Math.exp(-upper * upper) + Math.exp(-lower * lower)) * (1 - .44 * x);
      let wave = drift - col * .038;
      if (ripple && age < 1.9) {
        const distance = Math.hypot(col - ripple.x, (row - ripple.y) * 1.7);
        const offset = distance - age * 45;
        wave += ripple.strength * Math.sin(offset * .34) * Math.exp(-offset * offset / 180) * (1 - age / 1.9);
      }
      const u = col * .051 + swell + .53 * Math.sin(wave * .67 + phase);
      const v = wave + .85 * Math.sin(u - phase) + .53 * Math.cos(wave * .75 - u + phase);
      const crossing = Math.sin(u + Math.sin(v * .78)) + Math.cos(v - phase * .5 + Math.sin(u * .85));
      const focus = Math.max(0, 1 - Math.abs(crossing) * 1.8);
      const alpha = (row * width + col) * 4 + 3;
      data[alpha] = 174 * light * focus * focus;
    }
  }
}

export default function WaterLight() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    const rail = canvas?.parentElement;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !rail || !ctx) return;

    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    let surface: ImageData | undefined;
    let ripple: Ripple | null = null;
    let visible = false;
    let frame = 0;
    let last = 0;

    const draw = (now: number) => {
      if (!surface) return;
      if (ripple && now / 1000 - ripple.born >= 1.9) ripple = null;
      paintLight(surface, reduced.matches ? 2 : now / 1000, ripple);
      ctx.putImageData(surface, 0, 0);
      last = now;
    };
    const tick = (now: number) => {
      if (now - last >= (ripple ? 40 : 75)) draw(now);
      frame = requestAnimationFrame(tick);
    };
    const refresh = () => {
      cancelAnimationFrame(frame);
      if (!visible || document.hidden || !surface) return;
      ripple = null;
      draw(performance.now());
      if (!reduced.matches) frame = requestAnimationFrame(tick);
    };
    const resize = new ResizeObserver(() => {
      canvas.width = Math.max(1, Math.ceil(canvas.clientWidth / 2));
      canvas.height = Math.max(1, Math.ceil(canvas.clientHeight / 2));
      surface = ctx.createImageData(canvas.width, canvas.height);
      surface.data.fill(255);
      refresh();
    });
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      refresh();
    });
    const touch = (e: PointerEvent) => {
      if (reduced.matches) return;
      const rect = canvas.getBoundingClientRect();
      ripple = {
        x:(e.clientX - rect.left) * canvas.width / rect.width,
        y:(e.clientY - rect.top) * canvas.height / rect.height,
        born:performance.now() / 1000,
        strength:e.type === 'pointerdown' ? .55 : .23,
      };
    };
    resize.observe(rail);
    observer.observe(canvas);
    rail.addEventListener('pointerenter', touch);
    rail.addEventListener('pointerdown', touch);
    reduced.addEventListener('change', refresh);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      observer.disconnect();
      rail.removeEventListener('pointerenter', touch);
      rail.removeEventListener('pointerdown', touch);
      reduced.removeEventListener('change', refresh);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, []);
  return <canvas className="rail__water" ref={ref} aria-hidden="true"/>;
}
