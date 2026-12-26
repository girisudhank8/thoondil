import { useCallback, useEffect, useState } from "react";
import { checkPack, createPack, getPacks } from "../api/client.js";
import { Empty } from "../components/chart-kit.jsx";
import { platformName, stamp } from "../lib/derive.js";

const VERDICT = {
  intact: ["good", "✓ Not changed", "This is exactly the pack that was made here."],
  changed: ["bad", "✕ Changed", "This file is not the same as the pack that was made. Do not rely on it."],
  unknown: ["warn", "? Not in our records", "The file is consistent, but this system has no record of making it."],
};
const short = (hash) => `${hash.slice(0, 12)}…`;

function save(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Checker() {
  const [result, setResult] = useState(null); // {name, busy} | {name, error} | {name, status, problems, pack}
  const [over, setOver] = useState(false);
  const check = async (file) => {
    if (!file) return;
    setResult({ name: file.name, busy: true });
    try {
      setResult({ name: file.name, ...await checkPack(file) });
    } catch (e) {
      setResult({ name: file.name, error: e.message });
    }
  };
  const verdict = result?.status && VERDICT[result.status];
  return (
    <section className="figure">
      <h2>Check a pack</h2>
      <p className="note">Shows if anything in a pack was edited, removed or added after it was made.</p>
      <label className={`drop${over ? " over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); check(e.dataTransfer.files[0]); }}>
        <input type="file" accept=".zip,application/zip"
          onChange={(e) => { check(e.target.files[0]); e.target.value = ""; }} />
        <span>Choose a ZIP file, or drop it here</span>
      </label>
      <div aria-live="polite">
        {result?.busy && <p className="note">Checking {result.name}.</p>}
        {result?.error && <p className="error">{result.name}: {result.error}</p>}
        {verdict && (
          <div className={`result ${verdict[0]}`}>
            <strong>{verdict[1]}</strong>
            <p>{result.name}. {verdict[2]}</p>
            {result.problems.length > 0 && <ul>{result.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
            <p className="note">Pack of {result.pack.account}, case {result.pack.case_ref || "not assigned"}, made by {result.pack.created_by} on {stamp(result.pack.created_at)}.</p>
          </div>
        )}
      </div>
    </section>
  );
}

export default function Evidence({ data }) {
  const { conversations, messages } = data;
  const [packs, setPacks] = useState([]);
  const [making, setMaking] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => getPacks().then(setPacks).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  const make = async (id) => {
    setMaking(id);
    setError(null);
    try {
      const { blob, name } = await createPack(id);
      save(blob, name);
      await load();
    } catch (e) {
      setError(`The pack was not made: ${e.message}`);
    } finally {
      setMaking(null);
    }
  };

  const shown = packs.filter((p) => conversations.some((c) => c.conversation_id === p.conversation_id));
  return (
    <>
      <h1>Evidence</h1>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="evidence">
        <section className="figure">
          <h2>Make a pack</h2>
          <p className="note">A ZIP with a printable report, the original records with their hashes, and the details needed for the section 63(4) certificate.</p>
          {conversations.length ? (
            <ul className="make-list">
              {conversations.map((c) => (
                <li key={c.conversation_id}>
                  <div><b>{c.account}</b>
                    <span className="note">{platformName(c.platform)}, {messages.filter((m) => m.conversation_id === c.conversation_id).length} messages</span></div>
                  <button type="button" disabled={making !== null} aria-label={`Make evidence pack for ${c.account}`}
                    onClick={() => make(c.conversation_id)}>{making === c.conversation_id ? "Making…" : "Make pack"}</button>
                </li>
              ))}
            </ul>
          ) : <Empty>No conversations match these filters.</Empty>}
        </section>
        <Checker />
      </div>
      <section className="figure">
        <h2>Packs made</h2>
        {shown.length ? (
          <div className="scroll"><table>
            <thead><tr><th>Account</th><th>Made</th><th>By</th><th>Records</th><th>ZIP hash (SHA-256)</th><th>Checks when made</th></tr></thead>
            <tbody>{shown.map((p) => (
              <tr key={p.pack_id}>
                <td>{p.account}</td><td>{stamp(p.created_at)}</td><td>{p.created_by}</td><td>{p.record_count}</td>
                <td><code title={p.zip_sha256}>{short(p.zip_sha256)}</code></td>
                <td>{p.warnings.length ? <span className="not-sent">{p.warnings.join(" ")}</span> : "No problems found"}</td>
              </tr>))}</tbody>
          </table></div>
        ) : <Empty>No packs yet.</Empty>}
      </section>
    </>
  );
}
