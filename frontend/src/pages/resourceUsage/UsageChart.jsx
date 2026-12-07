import { useMemo, useRef, useState } from 'react';
import { formatTime } from './format';

const W = 560;
const H = 180;
const PAD = { top: 12, right: 12, bottom: 24, left: 64 };

// Single-series line chart over the sampler history, with a hover crosshair.
// One series per chart (no dual axis): the title names it, so no legend.
export default function UsageChart({ points, valueKey, format, ariaLabel }) {
  const svgRef = useRef(null);
  const [hover, setHover] = useState(null);

  const geom = useMemo(() => {
    const data = points.filter((p) => p[valueKey] !== null && p[valueKey] !== undefined);
    if (data.length === 0) return null;
    const t0 = new Date(data[0].time).getTime();
    const t1 = new Date(data[data.length - 1].time).getTime();
    const max = Math.max(...data.map((p) => p[valueKey])) || 1;
    const yMax = max * 1.15;
    const iw = W - PAD.left - PAD.right;
    const ih = H - PAD.top - PAD.bottom;
    const x = (t) => PAD.left + (t1 === t0 ? iw : ((t - t0) / (t1 - t0)) * iw);
    const y = (v) => PAD.top + ih - (v / yMax) * ih;
    const xy = data.map((p) => [x(new Date(p.time).getTime()), y(p[valueKey])]);
    const line = xy.map(([px, py], i) => `${i ? 'L' : 'M'}${px.toFixed(1)},${py.toFixed(1)}`).join(' ');
    const area = `${line} L${xy[xy.length - 1][0].toFixed(1)},${PAD.top + ih} L${xy[0][0].toFixed(1)},${PAD.top + ih} Z`;
    const ticks = [0, 0.5, 1].map((f) => ({ v: yMax * f, y: y(yMax * f) }));
    return { data, xy, line, area, ticks, ih };
  }, [points, valueKey]);

  if (!geom) {
    return <div className="ru-chart-empty">Waiting for samples…</div>;
  }

  const onMove = (e) => {
    const rect = svgRef.current.getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * W;
    let best = 0;
    geom.xy.forEach(([x], i) => {
      if (Math.abs(x - px) < Math.abs(geom.xy[best][0] - px)) best = i;
    });
    setHover(best);
  };

  const hp = hover !== null ? geom.data[hover] : null;
  const [hx, hy] = hover !== null ? geom.xy[hover] : [0, 0];
  const last = geom.xy[geom.xy.length - 1];

  return (
    <div className="ru-chart">
      <svg
        ref={svgRef}
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={ariaLabel}
        onMouseMove={onMove}
        onMouseLeave={() => setHover(null)}
      >
        {geom.ticks.map((t) => (
          <g key={t.v}>
            <line x1={PAD.left} x2={W - PAD.right} y1={t.y} y2={t.y} className="ru-grid" />
            <text x={PAD.left - 8} y={t.y + 4} textAnchor="end" className="ru-axis">
              {format(t.v)}
            </text>
          </g>
        ))}
        <text x={PAD.left} y={H - 6} className="ru-axis">
          {formatTime(geom.data[0].time)}
        </text>
        <text x={W - PAD.right} y={H - 6} textAnchor="end" className="ru-axis">
          {formatTime(geom.data[geom.data.length - 1].time)}
        </text>
        <path d={geom.area} className="ru-area" />
        <path d={geom.line} className="ru-line" />
        <circle cx={last[0]} cy={last[1]} r="4" className="ru-dot" />
        {hp && (
          <g>
            <line x1={hx} x2={hx} y1={PAD.top} y2={PAD.top + geom.ih} className="ru-crosshair" />
            <circle cx={hx} cy={hy} r="5" className="ru-dot" />
          </g>
        )}
      </svg>
      {hp && (
        <div className="ru-tooltip" style={{ left: `${(hx / W) * 100}%` }}>
          <span className="ru-tooltip-time">{formatTime(hp.time)}</span>
          <strong>{format(hp[valueKey])}</strong>
          <span className="ru-tooltip-time">{hp.app_pods} pod{hp.app_pods === 1 ? '' : 's'}</span>
        </div>
      )}
    </div>
  );
}
