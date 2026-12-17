import { memo, useMemo } from 'react';
import type { BoardElement, BoardSize, Pt, Rect } from './types';
import { charJitter, charWidth, layoutLine, wobbleEllipse, wobblePath } from './chalk';
import './material.css';
import styles from './board.module.css';

const baseStroke = {
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  fill: 'none' as const,
};

function ChalkStroke({
  make,
  color,
  width,
  fresh,
}: {
  make: (seedOffset: number) => string;
  color: string;
  width: number;
  fresh: boolean;
}) {
  const d = make(0);
  if (!d) return null;
  return (
    <g>
      <path d={make(733)} {...baseStroke} stroke={color} strokeWidth={width * 1.75} opacity={0.13} filter="url(#bdDust)" />
      <path
        d={d}
        {...baseStroke}
        stroke={color}
        strokeWidth={width}
        filter="url(#bdStroke)"
        pathLength={1}
        className={fresh ? styles.drawIn : undefined}
      />
    </g>
  );
}

function ArrowHead({ points, color, width, seed }: { points: Pt[]; color: string; width: number; seed: number }) {
  const [x1, y1] = points[points.length - 2];
  const [x2, y2] = points[points.length - 1];
  const a = Math.atan2(y2 - y1, x2 - x1);
  const len = Math.max(16, width * 5.2);
  return (
    <path
      d={wobblePath(
        [
          [x2 - Math.cos(a - 0.42) * len, y2 - Math.sin(a - 0.42) * len],
          [x2, y2],
          [x2 - Math.cos(a + 0.42) * len, y2 - Math.sin(a + 0.42) * len],
        ],
        seed + 91,
      )}
      {...baseStroke}
      stroke={color}
      strokeWidth={width}
      filter="url(#bdStroke)"
    />
  );
}

function ChalkText({ el, fresh }: { el: BoardElement; fresh: boolean }) {
  const r = el.render;
  const size = r.size ?? 30;
  const color = el.color ?? 'var(--chalk)';
  const lineH = size * 1.34;
  const lines = String(r.text ?? '').split('\n');

  return (
    <g fill={color} stroke={color} strokeWidth={size * .014} strokeLinejoin="round"
       filter={size >= 44 ? 'url(#bdText)' : undefined}>
      {lines.map((line, li) => (
        <g key={li}>
          {layoutLine(line, size).map(({ ch, x }, ci) => {
            const j = charJitter(el.seed, li * 137 + ci);
            return (
              <text
                key={ci}
                x={(r.x ?? 0) + x + j.dx}
                y={(r.y ?? 0) + li * lineH + size * 0.88 + j.dy}
                fontSize={size}
                opacity={Math.max(.92, j.opacity)}
                className={fresh ? styles.charIn : undefined}
                style={{
                  fontFamily: 'var(--chalk-font)',
                  transformBox: 'fill-box',
                  transformOrigin: 'center',
                  transform: `rotate(${j.rot * .75}deg)`,
                  animationDelay: fresh ? `${Math.min(0.4, ci * 0.035 + li * 0.12)}s` : undefined,
                }}
              >
                {ch}
              </text>
            );
          })}
        </g>
      ))}
    </g>
  );
}

/** 围着字画一圈手绘框：切角不超过 10px，保证不压到字 */
function loopPoints(cx: number, cy: number, rx: number, ry: number): Pt[] {
  const cut = Math.max(2, Math.min(10, rx * 0.4, ry * 0.4));
  const left = cx - rx;
  const right = cx + rx;
  const top = cy - ry;
  const bottom = cy + ry;
  return [
    [left + cut, top],
    [right - cut, top],
    [right, top + cut],
    [right, bottom - cut],
    [right - cut, bottom],
    [left + cut, bottom],
    [left, bottom - cut],
    [left, top + cut],
  ];
}

function ElementView({ el, fresh }: { el: BoardElement; fresh: boolean }) {
  const r = el.render;
  const color = el.color ?? '#f2f4ee';
  const width = el.width ?? 3.4;

  if (el.type === 'text') return <ChalkText el={el} fresh={fresh} />;

  if (el.type === 'annotate') {
    if (r.rx != null && r.cy != null) {
      return (
        <ChalkStroke
          make={(off) => wobblePath(loopPoints(r.cx ?? 0, r.cy ?? 0, r.rx ?? 0, r.ry ?? r.rx ?? 0), el.seed + off, { closed: true })}
          color={color}
          width={el.width || 3.8}
          fresh={fresh}
        />
      );
    }
    if (r.points?.length) {
      return (
        <ChalkStroke
          make={(off) => wobblePath(r.points ?? [], el.seed + off)}
          color={color}
          width={el.width || 3.4}
          fresh={fresh}
        />
      );
    }
    return null;
  }

  if (r.points?.length) {
    return (
      <g>
        <ChalkStroke
          make={(off) => wobblePath(r.points ?? [], el.seed + off, { closed: el.type === 'polygon' })}
          color={color}
          width={width}
          fresh={fresh}
        />
        {el.type === 'arrow' && r.points.length >= 2 && <ArrowHead points={r.points} color={color} width={width} seed={el.seed} />}
      </g>
    );
  }

  if (r.cx != null && r.r != null) {
    return (
      <ChalkStroke
        make={(off) => wobbleEllipse(r.cx ?? 0, r.cy ?? 0, r.r ?? 0, r.r ?? 0, el.seed + off)}
        color={color}
        width={width}
        fresh={fresh}
      />
    );
  }

  return null;
}

type Props = {
  size: BoardSize;
  elements: BoardElement[];
  freshIds: Set<string>;
  pointer: Rect | null;
  reading?: Rect;
  className?: string;
  paused?: boolean;
  enlarged?: boolean;
};

// 在重排前找到原板书上的目标字。换行后由浏览器给出该字实际显示的位置。
function readingIndex(word: BoardElement, reading?: Rect) {
  if (!reading) return -1;
  const { text = '', size = 30, x = word.bbox.x, y = word.bbox.y } = word.render;
  const dx = reading.x + reading.w / 2 - x;
  const dy = reading.y + reading.h / 2 - y;
  const lines = text.split('\n');
  const row = Math.floor(dy / (size * 1.34));
  if (dx < 0 || !lines[row]) return -1;
  const column = layoutLine(lines[row], size).findIndex(glyph => dx < glyph.x + charWidth(glyph.ch, size));
  if (column < 0) return -1;
  return column + lines.slice(0, row).reduce((offset, line) => offset + Array.from(line).length + 1, 0);
}

/** 窄屏按原有左右栏依次阅读，圈注映射到文字。放大时可查看原始笔迹。 */
function ReadingBoard({ elements, size, reading }: Pick<Props, 'elements' | 'size' | 'reading'>) {
  const words = useMemo(() => elements.filter((el) => el.type === 'text').sort((a, b) => {
    const column = (el: BoardElement) => Number(el.bbox.x >= size.w / 2);
    return column(a) - column(b) || a.bbox.y - b.bbox.y;
  }), [elements, size]);
  const circles = elements.filter((el) => el.render.style === 'circle');
  return (
    <div className={styles.reader} aria-label="重排板书">
      {words.map((word) => {
        const box = word.bbox;
        const size = word.render.size ?? 32;
        const circle = circles.find(({ render }) => render.cx != null && render.cy != null
          && render.cx >= box.x && render.cx < box.x + box.w && render.cy >= box.y && render.cy < box.y + box.h);
        const target = circle ? Math.floor((circle.render.cx! - box.x) / size) : -1;
        const text = word.render.text ?? '';
        const focus = readingIndex(word, reading);
        return (
          <p key={word.id} style={{ color: word.color, fontSize: Math.max(16, Math.min(26, size * 0.36)) }}>
            {target < 0 && focus < 0 ? text : Array.from(text, (ch, index) => {
              const glyph = index === target ? <mark key={index}>{ch}</mark> : ch;
              return index === focus ? <span key={index} data-reading>{glyph}</span> : glyph;
            })}
          </p>
        );
      })}
    </div>
  );
}

function Board({ size, elements, freshIds, pointer, reading, className, paused, enlarged }: Props) {

  return (
    <div className={[styles.wrap, className, paused && styles.paused, enlarged && styles.enlarged].filter(Boolean).join(' ')}>
      {!enlarged && <ReadingBoard elements={elements} size={size} reading={reading} />}
      <svg
        className={styles.svg}
        viewBox={`0 0 ${size.w} ${size.h}`}
        preserveAspectRatio="xMidYMid meet"
        role="img"
        aria-label={`黑板板书 ${elements.map((el) => el.render.text).filter(Boolean).join(' ')}`}
      >
        <defs>
          <filter id="bdStroke" x="-14%" y="-14%" width="128%" height="128%">
            <feTurbulence type="fractalNoise" baseFrequency="0.72" numOctaves="3" seed="9" result="fray" />
            <feDisplacementMap in="SourceGraphic" in2="fray" scale="2.3" xChannelSelector="R" yChannelSelector="G" result="disp" />
            <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="4" seed="31" result="n" />
            <feColorMatrix
              in="n"
              type="matrix"
              values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1.9 -0.5"
              result="mask"
            />
            <feComposite in="disp" in2="mask" operator="in" result="grainy" />
            <feGaussianBlur in="disp" stdDeviation="0.55" result="soft" />
            <feMerge>
              <feMergeNode in="soft" />
              <feMergeNode in="grainy" />
            </feMerge>
          </filter>

          <filter id="bdDust" x="-30%" y="-30%" width="160%" height="160%">
            <feGaussianBlur stdDeviation="2.6" />
          </filter>

          <filter id="bdText" x="-8%" y="-8%" width="116%" height="116%">
            <feTurbulence type="fractalNoise" baseFrequency=".26 .31" numOctaves="2" seed="13" result="grain" />
            <feDisplacementMap in="SourceGraphic" in2="grain" scale="1.35" xChannelSelector="R" yChannelSelector="G" result="edge" />
            <feComponentTransfer in="grain" result="powder">
              <feFuncA type="table" tableValues=".19 .24 .56 .95 1 1 1" />
            </feComponentTransfer>
            <feComposite in="edge" in2="powder" operator="in" />
          </filter>

        </defs>

        {elements.map((el) => (
          <ElementView key={el.id} el={el} fresh={freshIds.has(el.id)} />
        ))}

        {reading && (
          <ellipse cx={reading.x+reading.w/2} cy={reading.y+reading.h}
            rx={Math.min(26,reading.w*.39)} ry={2.7} fill="#ffd490" />
        )}
        {pointer && (
          <rect
            className={styles.pointerRing}
            x={pointer.x - 14}
            y={pointer.y - 14}
            width={pointer.w + 28}
            height={pointer.h + 28}
            rx={10}
          />
        )}
      </svg>
    </div>
  );
}

export default memo(Board);
