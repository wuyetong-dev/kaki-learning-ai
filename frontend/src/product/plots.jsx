import React, { useLayoutEffect, useRef, useState } from 'react';
import { group, shift, dateText, num, pct, colors, ratio, sources, devices } from './analytics';

export function Trend({ now, prev, color, small = false, rate = false, days = [], unit = '人' }) {
  const ref = useRef(null);
  const [hover, setHover] = useState(null);
  const format = rate ? pct : num;
  const len = now.length;
  const inset = small ? 0 : 43;
  const right = small ? 0 : 23;
  function indexAt(e) {
    const box = e.currentTarget.getBoundingClientRect();
    const fraction = (e.clientX - box.left - inset) / (box.width - inset - right);
    setHover(Math.min(len - 1, Math.max(0, Math.round(fraction * (len - 1)))));
  }
  useLayoutEffect(() => {
    const canvas = ref.current;
    function draw() {
      const w = canvas.clientWidth,
        h = canvas.clientHeight;
      if (!w || !h) return;
      const dpr = window.devicePixelRatio || 1;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      const ctx = canvas.getContext('2d');
      ctx.scale(dpr, dpr);
      const b = h - (small ? 3 : 31),
        t = small ? 3 : 14;
      const values = [...now, ...(prev || [])].filter((n) => n != null);
      const peak = Math.max(...values, 1);
      const order = 10 ** Math.floor(Math.log10(peak / 4));
      const interval = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((n) => n * order * 4 >= peak) * order;
      const step = rate ? Math.min(25, interval) : Math.ceil(interval);
      const min = small ? Math.min(...values, peak) * 0.97 : 0;
      const max = small ? peak : step * 4;
      const x = (i) => inset + ((w - inset - right) * i) / (len - 1);
      const y = (v) => b - ((v - min) * (b - t)) / (max - min);
      if (!small) {
        ctx.font = '12px "Segoe UI",sans-serif';
        ctx.textBaseline = 'middle';
        ctx.fillStyle = '#74847f';
        for (let i = 0; i <= 4; i++) {
          ctx.beginPath();
          ctx.strokeStyle = '#e4eae6';
          ctx.setLineDash(i ? [3, 4] : []);
          ctx.moveTo(inset, y(i * step) + 0.5);
          ctx.lineTo(w - right, y(i * step) + 0.5);
          ctx.stroke();
          ctx.textAlign = 'right';
          ctx.fillText((i * step).toLocaleString() + (rate ? '%' : ''), inset - 10, y(i * step));
        }
        ctx.textAlign = 'center';
        const ticks = Math.min(len, Math.max(3, Math.floor(w / 82)));
        for (let j = 0; j < ticks; j++) {
          const i = Math.round(((len - 1) * j) / (ticks - 1));
          ctx.fillText(dateText(days[i]), x(i), h - 8);
        }
      }
      function line(series, dashed) {
        if (!series) return;
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        ctx.lineWidth = small ? 1.8 : dashed ? 1.8 : 2.6;
        ctx.strokeStyle = dashed ? '#a5b5b1' : color;
        ctx.setLineDash(dashed ? [5, 5] : []);
        ctx.beginPath();
        series.forEach((v, i) => {
          if (v == null) return;
          if (!i || series[i - 1] == null) ctx.moveTo(x(i), y(v));
          else ctx.lineTo(x(i), y(v));
        });
        ctx.stroke();
        series.forEach((v, i) => {
          if (v != null && series[i - 1] == null && series[i + 1] == null) {
            ctx.beginPath();
            ctx.arc(x(i), y(v), small ? 2 : 3, 0, Math.PI * 2);
            ctx.fillStyle = ctx.strokeStyle;
            ctx.fill();
          }
        });
        if (!dashed && series.every((v) => v != null)) {
          ctx.lineTo(x(len - 1), b);
          ctx.lineTo(x(0), b);
          const g = ctx.createLinearGradient(0, t, 0, b);
          g.addColorStop(0, color + '35');
          g.addColorStop(1, color + '02');
          ctx.fillStyle = g;
          ctx.fill();
        }
      }
      line(prev, true);
      line(now, false);
      if (!small) {
        const i = hover ?? len - 1;
        if (hover !== null && hover < len) {
          ctx.beginPath();
          ctx.moveTo(x(i), t);
          ctx.lineTo(x(i), b);
          ctx.strokeStyle = '#93aaa4';
          ctx.lineWidth = 1;
          ctx.stroke();
        }
        if (now[i] != null) {
          ctx.beginPath();
          ctx.arc(x(i), y(now[i]), 4.7, 0, Math.PI * 2);
          ctx.fillStyle = color;
          ctx.fill();
          ctx.strokeStyle = 'white';
          ctx.lineWidth = 2;
          ctx.stroke();
        }
      }
    }
    const ro = new ResizeObserver(draw);
    ro.observe(canvas);
    draw();
    return () => ro.disconnect();
  }, [now, prev, small, days, hover, color, rate, len, inset, right]);
  if (small) return <canvas aria-hidden="true" className="spark" ref={ref} />;
  const label = (i) => format(i) + (rate || i == null ? '' : unit);
  return (
    <div
      className="plot"
      onPointerMove={indexAt}
      onPointerDown={indexAt}
      onPointerLeave={() => setHover(null)}
      onBlur={() => setHover(null)}
      onFocus={() => setHover(len - 1)}
      onKeyDown={(e) => {
        if (['ArrowLeft', 'ArrowRight'].includes(e.key)) {
          e.preventDefault();
          setHover(Math.max(0, Math.min(len - 1, (hover ?? len - 1) + (e.key === 'ArrowLeft' ? -1 : 1))));
        }
        if (e.key === 'Escape') setHover(null);
      }}
    >
      <canvas
        ref={ref}
        tabIndex="0"
        role="img"
        aria-label={'按左右键查看每日数值。最近一天为 ' + label(now[len - 1])}
      />
      {hover !== null && hover < len && (
        <div role="status" className="tooltip" style={{ left: (hover / (len - 1)) * 62 + 2 + '%' }}>
          <p>
            {dateText(days[hover])} <strong>{label(now[hover])}</strong>
          </p>
          {prev && (
            <p>
              {dateText(shift(days[hover], -len))} <strong>{label(prev[hover])}</strong>
            </p>
          )}
        </div>
      )}
    </div>
  );
}

export function Shares({ stats, dimension, select }) {
  const [hover, focus] = useState(null);
  const names = dimension === 'source' ? sources : devices;
  const groups = names.map((name, i) => {
    const value = group(stats, dimension, i).people;
    return { name, value, percent: ratio(value, stats.people) };
  });
  let start = 0;
  const bands = groups.map(({ percent }, i) => {
    const a = start;
    start += percent;
    return (
      colors[i] +
      ' ' +
      a +
      '% ' +
      Math.max(start - 0.55, a) +
      '%, white ' +
      Math.max(start - 0.55, a) +
      '% ' +
      start +
      '%'
    );
  });
  return (
    <div className="composition">
      <div
        className="ring"
        style={{ background: stats.people ? 'conic-gradient(' + bands.join(',') + ')' : '#eef2f0' }}
      >
        <div>
          <strong>{num(hover === null ? stats.people : groups[hover].value)}</strong>
          <small>{hover === null ? '访问人数' : names[hover]}</small>
        </div>
      </div>
      <div className="shareList">
        {groups.map((g, i) => (
          <button
            key={g.name}
            onMouseEnter={() => focus(i)}
            onMouseLeave={() => focus(null)}
            onFocus={() => focus(i)}
            onBlur={() => focus(null)}
            onClick={() => select(i)}
          >
            <i style={{ background: colors[i] }} />
            {g.name}
            <b>{pct(g.percent)}</b>
          </button>
        ))}
      </div>
    </div>
  );
}
