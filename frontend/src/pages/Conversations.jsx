import { useState } from "react";
import { controlEngagement, voiceUrl } from "../api/client.js";
import { Empty } from "../components/chart-kit.jsx";
import StatusPill from "../components/StatusPill.jsx";
import { SLOTS, platformName, reasonName, stamp, typeName, valueKey } from "../lib/derive.js";

const COMMANDS = { pause: "Pause AI", resume: "Resume AI", takeover: "Take over", terminate: "Stop for good" };
const SENDER = { ai: "AI reply", investigator: "Officer reply" };

/** The message with each identifier marked where the suspect wrote it. */
function Marked({ text, found, shared }) {
  // spans count Unicode characters (Python); slicing a JS string counts UTF-16 units
  const chars = [...text];
  const cut = (from, to) => chars.slice(from, to).join("");
  const parts = [];
  let pos = 0;
  for (const i of found.filter((f) => f.span).sort((a, b) => a.span[0] - b.span[0])) {
    const [from, to] = i.span;
    if (from < pos) continue;
    parts.push(cut(pos, from), <mark key={i.indicator_id} className={shared.has(valueKey(i)) ? "shared" : ""} title={typeName(i.type)}>{cut(from, to)}</mark>);
    pos = to;
  }
  return <>{parts}{cut(pos)}</>;
}

// Read-only except for the engagement controls. Approving drafts stays in the
// Module 2 officer console (served by the backend at http://127.0.0.1:8765).
export default function Conversations({ data, selected, open, officer, reload }) {
  const [error, setError] = useState(null);
  const { conversations, messages, indicators, engagements } = data;
  const conv = conversations.find((c) => c.conversation_id === selected) || conversations[0];
  if (!conv) return <><h1>Conversations</h1><Empty>No conversations match these filters.</Empty></>;
  const engagement = engagements.find((e) => e.id === conv.engagement_id);
  const thread = messages.filter((m) => m.conversation_id === conv.conversation_id);
  const found = indicators.filter((i) => i.conversation_id === conv.conversation_id);
  const { shared, names } = data;

  const control = async (command) => {
    if (command === "terminate" && !window.confirm(`Stop ${engagement.target || engagement.id} for good? It cannot be restarted.`)) return;
    setError(null);
    try {
      await controlEngagement(engagement.id, { command, officer_id: officer });
      await reload();
    } catch (e) {
      setError(`The command did not go through: ${e.message}`);
    }
  };

  return (
    <>
      <h1>Conversations</h1>
      <div className="threads">
        <ul className="thread-list">
          {conversations.map((c) => (
            <li key={c.conversation_id}>
              <button type="button" aria-current={c === conv} onClick={() => open(c.conversation_id)}>
                <b>{c.account}</b>
                <span>{platformName(c.platform)}, {messages.filter((m) => m.conversation_id === c.conversation_id).length} messages</span>
              </button>
            </li>
          ))}
        </ul>
        <section className="thread">
          <header>
            <div><h2>{conv.account}</h2><p className="note">{platformName(conv.platform)}, case {conv.case_ref}</p></div>
            {engagement && (
              <div className="controls">
                <StatusPill state={engagement.state} />
                {engagement.allowed_commands.map((c) => (
                  <button key={c} type="button" className={c === "terminate" ? "danger" : "second"} onClick={() => control(c)}>{COMMANDS[c] || c}</button>
                ))}
              </div>
            )}
          </header>
          {error && <p className="error" role="alert">{error}</p>}
          <ol>
            {thread.map((m) => (
              <li key={m.message_id} className={m.kind}>
                <p><Marked text={m.text} found={found.filter((i) => i.source_message_id === m.message_id)} shared={shared} />
                  {(m.attached || []).map((a) => <em key={a}>{a}</em>)}
                  {(m.voice || []).map((sha) => <audio key={sha} controls preload="none" aria-label="Voice note" src={voiceUrl(conv.conversation_id, sha)} />)}</p>
                <small>
                  {SENDER[m.kind] ? `${SENDER[m.kind]}, approved by ${m.approved_by}, ` : ""}{stamp(m.at)}
                  {["failed", "rejected_by_guard"].includes(m.delivery_status) && <strong className="not-sent"> ▲ Not sent: {reasonName(m.delivery_reason)}</strong>}
                </small>
              </li>
            ))}
          </ol>
        </section>
        <aside className="revealed">
          <h2>Revealed so far</h2>
          {SLOTS.map(([slot, name]) => {
            const list = [...new Map(found.filter((i) => i.slot === slot).map((i) => [valueKey(i), i])).values()];
            return (
              <div key={slot}>
                <h3>{name}</h3>
                {list.length ? list.map((i) => {
                  const others = [...(shared.get(valueKey(i))?.conversations || [])].filter((id) => id !== conv.conversation_id);
                  return (
                    <p key={i.indicator_id} className={others.length ? "is-shared" : ""}>
                      <b>{i.value}</b>
                      <span>{typeName(i.type)}{i.class === "claim" ? ", claimed" : ""}</span>
                      {others.map((id) => (conversations.some((c) => c.conversation_id === id)
                        ? <button key={id} type="button" className="link" onClick={() => open(id)}>Also given by {names.get(id)}</button>
                        : <span key={id}>Also given by {names.get(id)}, outside this view</span>))}
                    </p>
                  );
                }) : <p className="note">Not yet</p>}
              </div>
            );
          })}
        </aside>
      </div>
    </>
  );
}
