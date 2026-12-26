import { useState } from "react";
import { decideMatch } from "../api/client.js";
import { typeName } from "../lib/derive.js";
import { Empty } from "./chart-kit.jsx";

const VERDICT = { pending: "Waiting for review", approved: "Confirmed", rejected: "Rejected" };

export default function Matches({ matches, onChange, onOpen }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const decide = async (hitId, decision) => {
    setBusy(hitId);
    setError(null);
    try {
      await decideMatch(hitId, decision);
      await onChange();
    } catch (e) {
      setError(`The decision was not saved: ${e.message}`);
    } finally {
      setBusy(null);
    }
  };
  if (!matches.length) return <Empty>No matches yet. One appears when two accounts give the same identifier, or one repeats a detail we told only the other.</Empty>;
  const ordered = [...matches].sort((a, b) =>
    (b.decision === "pending") - (a.decision === "pending") || b.score - a.score);
  return (
    <>
      {error && <p className="error" role="alert">{error}</p>}
      <ul className="matches">
        {ordered.map((m) => (
          <li key={m.hit_id} className={m.decision}>
            <div>
              {m.shared.map((s) => <p key={s.value} className="match-value">{s.value} <span>{typeName(s.type)}</span></p>)}
              <p>
                <button type="button" className="link" onClick={() => onOpen(m.a.conversation_id)}>{m.a.account}</button>
                {" and "}
                <button type="button" className="link" onClick={() => onOpen(m.b.conversation_id)}>{m.b.account}</button>
              </p>
              <p className="note">{m.caveat}</p>
            </div>
            <div className="strength">
              <span>{m.strength === "exact" ? "Exact match" : "Weak similarity"}</span>
              <meter min="0" max="1" value={m.score} aria-label="Match score" />
              <span>Score {m.score.toFixed(2)}</span>
            </div>
            <div className="verdict">
              <b>{VERDICT[m.decision]}</b>
              {m.decided_by && <span>by {m.decided_by}</span>}
              <div>
                {m.decision !== "approved" && <button type="button" disabled={busy === m.hit_id} onClick={() => decide(m.hit_id, "approved")}>Confirm match</button>}
                {m.decision !== "rejected" && <button type="button" className="second" disabled={busy === m.hit_id} onClick={() => decide(m.hit_id, "rejected")}>Reject match</button>}
              </div>
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
