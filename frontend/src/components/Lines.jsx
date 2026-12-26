import { useState } from "react";
import { compressedScale, dayKey, dayLabel, ms, platformName, said, stamp, typeName, valueKey } from "../lib/derive.js";
import { Empty, useTip, useWidth } from "./chart-kit.jsx";

const LANE = 80;
const TOP = 34;

/** Each conversation is a line through time. Identifiers hang from the line where the
 *  suspect gave them; an orange thread joins two lines that gave the same one. */
export default function Lines({ data, onOpen }) {
  const [ref, width] = useWidth();
  const [focus, setFocus] = useState(null);
  const tip = useTip();
  const byConv = Map.groupBy(data.messages, (m) => m.conversation_id);
  const lanes = data.conversations.filter((c) => byConv.has(c.conversation_id));
  if (!lanes.length) return <Empty>No conversations in this period.</Empty>;

  const left = width < 640 ? 112 : 184;
  const height = TOP + lanes.length * LANE + 6;
  const x = compressedScale(data.messages.map((m) => m.at), left + 14, Math.max(left + 40, width - 22));
  const laneY = new Map(lanes.map((c, i) => [c.conversation_id, TOP + i * LANE + 24]));
  const { shared } = data;

  const days = [...Map.groupBy(data.messages, (m) => dayKey(m.at)).values()]
    .map((list) => list.reduce((a, b) => (ms(a.at) < ms(b.at) ? a : b)))
    .sort((a, b) => ms(a.at) - ms(b.at));

  // where each value first surfaced in each conversation
  const firstSeen = new Map();
  for (const i of [...data.indicators].sort((a, b) => ms(a.at) - ms(b.at))) {
    const key = `${i.conversation_id}|${valueKey(i)}`;
    if (!firstSeen.has(key) && laneY.has(i.conversation_id)) firstSeen.set(key, i);
  }
  const threads = data.matches.filter((m) => m.decision !== "rejected").flatMap((m) => m.shared.map((s) => {
    const key = `${s.type}|${s.value}`;
    const [a, b] = [m.a, m.b].map((end) => firstSeen.get(`${end.conversation_id}|${key}`));
    return a && b && { id: `${m.hit_id}|${key}`, key, a, b, confirmed: m.decision === "approved" };
  })).filter(Boolean);
  const point = (i) => [x(i.at), laneY.get(i.conversation_id) + 18];
  const dim = (key) => (focus && focus !== key ? 0.15 : 1);
  const labelled = new Set();

  return (
    <div ref={ref}>
      {width > 0 && (
        <svg width={width} height={height} className="lines">
          {days.map((d, i) => {
            const px = x(d.at);
            const next = days[i + 1] ? x(days[i + 1].at) : width;
            return (
              <g key={d.at}>
                <line x1={px - 7} x2={px - 7} y1="20" y2={height} className="grid" />
                {next - px > 44 && <text x={px - 4} y="13">{dayLabel(d.at)}</text>}
              </g>
            );
          })}
          {lanes.map((c) => {
            const list = byConv.get(c.conversation_id);
            const cy = laneY.get(c.conversation_id);
            return (
              <g key={c.conversation_id}>
                <foreignObject x="0" y={cy - 20} width={left - 8} height="46">
                  <button type="button" className="lane-name" onClick={() => onOpen(c.conversation_id)}>
                    <b>{c.account}</b><span>{platformName(c.platform)}</span>
                  </button>
                </foreignObject>
                <line x1={x(list[0].at)} x2={x(list.at(-1).at)} y1={cy} y2={cy} className="lane" />
                {list.map((m) => (
                  <circle key={m.message_id} cx={x(m.at)} cy={cy} r={m.kind === "suspect" ? 5.5 : 4}
                    fill={m.kind === "suspect" ? "var(--suspect)" : "var(--ours)"} stroke="#fff" strokeWidth="1.5"
                    opacity={focus ? 0.35 : 1}
                    {...tip(<><strong>{m.kind === "suspect" ? c.account : m.kind === "ai" ? "AI reply" : "Officer reply"}</strong>
                      <span>{said(m)}</span><small>{stamp(m.at)}</small></>)} />
                ))}
              </g>
            );
          })}
          {[...firstSeen.values()].filter((i) => !shared.has(valueKey(i))).map((i) => {
            const [px, py] = point(i);
            return (
              <g key={i.indicator_id} opacity={dim()}>
                <line x1={px} x2={px} y1={py - 13} y2={py - 4} stroke="var(--muted)" strokeWidth="1.5" />
                <circle cx={px} cy={py} r="4" fill="#fff" stroke="var(--muted)" strokeWidth="2"
                  {...tip(<><strong>{i.value}</strong><span>{typeName(i.type)}, given once</span><small>{stamp(i.at)}</small></>)} />
              </g>
            );
          })}
          {threads.map((t) => {
            const [ax, ay] = point(t.a);
            const [bx, by] = point(t.b);
            const bend = Math.max(30, Math.abs(bx - ax) * 0.45) * Math.sign(bx - ax || 1);
            return (
              <path key={t.id} d={`M${ax},${ay}C${ax + bend},${ay} ${bx - bend},${by} ${bx},${by}`}
                fill="none" stroke="var(--shared)" strokeWidth={focus === t.key ? 3.5 : 2.5}
                strokeDasharray={t.confirmed ? undefined : "6 4"} opacity={focus ? dim(t.key) : 0.85} />
            );
          })}
          {[...firstSeen.values()].filter((i) => shared.has(valueKey(i))).map((i) => {
            const [px, py] = point(i);
            const key = valueKey(i);
            const first = !labelled.has(key);
            labelled.add(key);
            const handlers = tip(<><strong>{i.value}</strong>
              <span>{typeName(i.type)}, given by {shared.get(key).conversations.size} accounts</span><small>{stamp(i.at)}</small></>,
            `${i.value}, shared by ${shared.get(key).conversations.size} accounts`);
            return (
              <g key={i.indicator_id} opacity={dim(key)}>
                <line x1={px} x2={px} y1={py - 13} y2={py - 4} stroke="var(--shared)" strokeWidth="2" />
                <circle cx={px} cy={py} r="7" fill="var(--shared)" stroke="#fff" strokeWidth="2" />
                {first && <text x={Math.min(px, width - 70)} y={py + 23} className="catch" textAnchor="middle">{i.value}</text>}
                <circle cx={px} cy={py} r="13" fill="transparent" {...handlers}
                  onPointerEnter={(e) => { setFocus(key); handlers.onPointerEnter(e); }}
                  onPointerLeave={(e) => { setFocus(null); handlers.onPointerLeave(e); }} />
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}
