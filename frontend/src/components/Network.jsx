import { useState } from "react";
import { distinctValues, platformName, typeName } from "../lib/derive.js";
import { Empty, useTip, useWidth } from "./chart-kit.jsx";

/** Accounts down both sides. What two accounts share sits between them, what only one gave fans outward. */
export default function Network({ data, onOpen }) {
  const [ref, width] = useWidth();
  const [focus, setFocus] = useState(null);
  const tip = useTip();
  const values = [...distinctValues(data.indicators).values()];
  const strong = data.shared;
  if (!values.length) return <Empty>No identifiers in this period.</Empty>;

  const linksOf = (id) => values.filter((v) => v.conversations.has(id));
  // accounts that share a value sit next to each other
  const order = [];
  const visit = (id) => {
    if (order.includes(id)) return;
    order.push(id);
    linksOf(id).filter((v) => strong.has(v.key)).forEach((v) => v.conversations.forEach(visit));
  };
  data.conversations.forEach((c) => visit(c.conversation_id));
  const convs = order.map((id) => data.conversations.find((c) => c.conversation_id === id)).filter(Boolean);

  // two columns read as a ring: down the right side, back up the left
  const roomy = width > 820; // enough space to name every identifier
  const half = Math.ceil(convs.length / 2);
  const height = Math.max(half * 150, 300);
  const cx = width / 2;
  const cy = height / 2;
  const pos = new Map();
  convs.forEach((c, i) => {
    const right = i < half;
    const count = right ? half : convs.length - half;
    const row = right ? i : convs.length - 1 - i;
    const bow = Math.sin(((row + 0.5) / count) * Math.PI) * width * 0.05;
    const reach = width * (roomy ? 0.23 : 0.26) + bow;
    pos.set(c.conversation_id, { side: right ? 1 : -1, x: cx + (right ? reach : -reach), y: ((row + 0.5) / count) * height });
  });
  const middle = values.filter((v) => v.conversations.size > 1);
  const spots = middle.map((v) => {
    const ends = [...v.conversations].map((id) => pos.get(id)).filter(Boolean);
    const mean = (k) => ends.reduce((sum, p) => sum + p[k], 0) / ends.length;
    return { x: cx + (mean("x") - cx) * 0.5, y: cy + (mean("y") - cy) * 0.75 };
  });
  for (let round = 0; round < 80; round += 1) { // push overlapping values apart
    spots.forEach((a, i) => spots.slice(i + 1).forEach((b) => {
      const dx = (b.x - a.x) / 2.6 || 0.1; // labels are wide, so spread mostly downwards
      const dy = b.y - a.y || 0.1;
      const gap = Math.hypot(dx, dy);
      if (gap < 48) {
        const push = (48 - gap) / 2 / gap;
        a.x -= dx * push; a.y -= dy * push; b.x += dx * push; b.y += dy * push;
      }
    }));
  }
  middle.forEach((v, i) => pos.set(v.key, spots[i]));
  convs.forEach((c) => {
    const own = linksOf(c.conversation_id).filter((v) => v.conversations.size === 1);
    const home = pos.get(c.conversation_id);
    own.forEach((v, i) => pos.set(v.key, {
      side: home.side, x: home.x + home.side * (roomy ? 110 : 46), y: home.y + (i - (own.length - 1) / 2) * 24,
    }));
  });
  const near = (key, id) => !focus || focus === key || focus === id;

  return (
    <div ref={ref}>
      {width > 0 && (
        <svg width={width} height={height} className="network">
          {values.flatMap((v) => [...v.conversations].filter((id) => pos.has(id)).map((id) => {
            const a = pos.get(id);
            const b = pos.get(v.key);
            return <line key={`${v.key}|${id}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y}
              stroke={strong.has(v.key) ? "var(--shared)" : "var(--rule-strong)"}
              strokeWidth={strong.has(v.key) ? 2.5 : 1.5} opacity={near(v.key, id) ? 1 : 0.12} />;
          }))}
          {values.map((v) => {
            const p = pos.get(v.key);
            const isStrong = strong.has(v.key);
            const givers = (strong.get(v.key) || v).conversations.size;
            const many = v.conversations.size > 1;
            const handlers = tip(<><strong>{v.value}</strong><span>{typeName(v.type)}, given by {givers === 1 ? "1 account" : `${givers} accounts`}</span>
              {many && !isStrong && <small>A shared name or place is a weak link.</small>}</>,
            many ? `${typeName(v.type)} ${v.value}, ${v.conversations.size} accounts` : undefined);
            return (
              <g key={v.key} opacity={!focus || focus === v.key || v.conversations.has(focus) ? 1 : 0.2}>
                <circle cx={p.x} cy={p.y} r={isStrong ? 10 : many ? 6 : 4.5} stroke={isStrong ? "#fff" : "var(--muted)"} strokeWidth="2"
                  fill={isStrong ? "var(--shared)" : "#fff"} />
                {many && <text x={p.x} y={p.y + (isStrong ? 25 : 20)} textAnchor="middle" className={isStrong ? "catch" : "halo"}>{v.value}</text>}
                {!many && roomy && <text x={p.x + p.side * 11} y={p.y + 4} textAnchor={p.side > 0 ? "start" : "end"}>{v.value}</text>}
                <circle cx={p.x} cy={p.y} r="13" fill="transparent" {...handlers}
                  onPointerEnter={(e) => { setFocus(v.key); handlers.onPointerEnter(e); }}
                  onPointerLeave={(e) => { setFocus(null); handlers.onPointerLeave(e); }} />
              </g>
            );
          })}
          {convs.map((c) => {
            const p = pos.get(c.conversation_id);
            const open = () => onOpen(c.conversation_id);
            return (
              <g key={c.conversation_id} className="node" role="button" tabIndex={0} aria-label={`Open ${c.account}`}
                onClick={open} onKeyDown={(e) => e.key === "Enter" && open()}
                onPointerEnter={() => setFocus(c.conversation_id)} onPointerLeave={() => setFocus(null)}>
                <circle cx={p.x} cy={p.y} r="15" fill="var(--suspect)" stroke="#fff" strokeWidth="3" />
                <text x={p.x} y={p.y + 32} textAnchor="middle" className="strong halo">{c.account}</text>
                <text x={p.x} y={p.y + 47} textAnchor="middle" className="halo">{platformName(c.platform)}</text>
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}
