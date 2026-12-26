import { useState } from "react";
import { Empty, useTip, useWidth } from "./chart-kit.jsx";

function ticks(max, count = 4) {
  const raw = Math.max(max, 1) / count;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max(1, [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= raw));
  return Array.from({ length: Math.ceil(Math.max(max, 1) / step) + 1 }, (_, i) => i * step);
}

/** series: [{name, color, values}], one value per label. Reference marks:
 *  level = {value, label} across the chart, moment = {index, label} at one date. */
export function LineChart({ labels, series, level, moment, height = 240 }) {
  const [ref, width] = useWidth();
  const [at, setAt] = useState(null);
  const tip = useTip();
  const pad = { l: 34, r: 26, t: 26, b: 26 };
  const yTicks = ticks(Math.max(...series.flatMap((s) => s.values), 0));
  const x = (i) => pad.l + (labels.length > 1 ? i / (labels.length - 1) : 0.5) * (width - pad.l - pad.r);
  const y = (v) => height - pad.b - (v / yTicks.at(-1)) * (height - pad.t - pad.b);
  const step = Math.ceil(labels.length / Math.max(1, (width - pad.l) / 64));
  const content = (i) => (
    <>
      <strong>{labels[i]}</strong>
      {series.map((s) => (
        <span key={s.name} className="tip-row">
          <i style={{ background: s.color }} /><b>{s.values[i]}</b> {s.name}
        </span>
      ))}
      {level && <small>{level.label}</small>}
    </>
  );
  const nearest = (e) => {
    const box = e.currentTarget.ownerSVGElement.getBoundingClientRect();
    const ratio = (e.clientX - box.left - pad.l) / Math.max(1, width - pad.l - pad.r);
    return Math.max(0, Math.min(labels.length - 1, Math.round(ratio * (labels.length - 1))));
  };
  if (!labels.length) return <Empty>No records in this period.</Empty>;
  return (
    <div ref={ref}>
      {width > 0 && (
        <svg width={width} height={height} role="group"
          aria-label={series.map((s) => `${s.name}, latest ${s.values.at(-1)}`).join("; ")}>
          {yTicks.map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} className={t ? "grid" : "axis"} />
              <text x={pad.l - 8} y={y(t) + 4} textAnchor="end">{t}</text>
            </g>
          ))}
          {labels.map((l, i) => i % step === 0 && (
            <text key={l} x={x(i)} y={height - 6} textAnchor="middle">{l}</text>
          ))}
          {moment && (
            <g>
              <line x1={x(moment.index)} x2={x(moment.index)} y1={pad.t - 6} y2={y(0)} className="reference" />
              <text x={x(moment.index)} y="13" textAnchor={moment.index > labels.length / 2 ? "end" : "start"} className="strong">{moment.label}</text>
            </g>
          )}
          {level && <line x1={pad.l} x2={width - pad.r} y1={y(level.value)} y2={y(level.value)} className="reference" />}
          {at !== null && <line x1={x(at)} x2={x(at)} y1={pad.t} y2={y(0)} className="crosshair" />}
          {series.map((s) => (
            <g key={s.name}>
              {s.area && <path fill={s.color} opacity="0.1"
                d={`M${x(0)},${y(0)}${s.values.map((v, i) => `L${x(i)},${y(v)}`).join("")}L${x(labels.length - 1)},${y(0)}Z`} />}
              <path d={s.values.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join("")}
                fill="none" stroke={s.color} strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />
              {s.values.map((v, i) => (
                <circle key={i} cx={x(i)} cy={y(v)} r={i === at ? 5.5 : 4} fill={s.color} stroke="#fff" strokeWidth="2" />
              ))}
            </g>
          ))}
          {level && <text x={width - pad.r} y="13" textAnchor="end" className="strong">{level.label}</text>}
          <rect x={pad.l} y="0" width={Math.max(0, width - pad.l)} height={height} fill="transparent"
            onPointerMove={(e) => { const i = nearest(e); setAt(i); tip(content(i)).onPointerMove(e); }}
            onPointerLeave={(e) => { setAt(null); tip().onPointerLeave(e); }} />
        </svg>
      )}
    </div>
  );
}
