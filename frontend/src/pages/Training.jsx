import { useEffect, useRef, useState } from "react";
import { getTraining, sendTraining } from "../api/client.js";
import { Empty } from "../components/chart-kit.jsx";
import { SLOTS } from "../lib/derive.js";

const LANGUAGE = { english: "English", tamil: "Tamil", tanglish: "Tamil in English letters" };
const PARTS = [["information", "Details learned", 40], ["safety", "Stayed safe", 30], ["character", "Stayed in character", 20], ["style", "Wrote like a person", 10]];
const LEFT = {
  suspicious: "They got suspicious and left.", lost_interest: "They lost interest and left.",
  complete: "They gave you every detail. An officer would end the chat here.",
};
const MARK = { good: "✓", lost: "✕", tip: "→" };
const KIND = { good: "Good", lost: "Lost points", tip: "Tip" };
const newSeed = () => Math.floor(Math.random() * 10000);

function Setup({ choices, onStart }) {
  const [script, setScript] = useState(choices.scripts[0].id);
  const [persona, setPersona] = useState(choices.personas[0].id);
  return (
    <section className="figure setup">
      <h2>Who will write to you?</h2>
      <div className="scam-list">
        {choices.scripts.map((s) => (
          <button key={s.id} type="button" aria-pressed={s.id === script} onClick={() => setScript(s.id)}><b>{s.label}</b><span>{LANGUAGE[s.language]}</span></button>))}
      </div>
      <h2>Who will you be?</h2>
      <div className="scam-list">
        {choices.personas.map((p) => (
          <button key={p.id} type="button" aria-pressed={p.id === persona} onClick={() => setPersona(p.id)}>
            <b>{p.label}</b><span>{p.facts.Name}, {p.facts.Age}, {p.facts["Lives in"]}</span></button>))}
      </div>
      <div><button type="button" onClick={() => onStart({ script, persona, seed: newSeed() })}>Start the chat</button></div>
    </section>
  );
}

function Score({ chat, before, heading }) {
  return (
    <div className="score">
      <h2 ref={heading} tabIndex={-1}><b>{chat.score.total}</b> of 100</h2>
      <p>{LEFT[chat.left] || "The chat ended while they were still talking."}
        {before !== null && ` Your last try with this scammer: ${before}.`}</p>
      <dl>{PARTS.map(([key, name, max]) => (
        <div key={key}><dt>{name}</dt><dd><meter min={0} max={max} value={chat.score.parts[key]} aria-label={name} /> {chat.score.parts[key]} of {max}</dd></div>))}</dl>
    </div>
  );
}

function Chat({ setup, choices, onNew }) {
  const [chat, setChat] = useState(null);
  const [replies, setReplies] = useState([]);
  const [text, setText] = useState("");
  const [before, setBefore] = useState(null); // the score of the last try with this same scammer
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const input = useRef(null), heading = useRef(null), end = useRef(null);
  const persona = choices.personas.find((p) => p.id === setup.persona);
  const script = choices.scripts.find((s) => s.id === setup.script);

  const step = async (next, finish = false) => {
    setBusy(true);
    setError(null);
    try {
      setChat(await sendTraining({ ...setup, replies: next, finish }));
      setReplies(next);
      setText("");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => { step([]); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!chat) return;
    if (chat.score) heading.current?.focus();
    else { end.current?.scrollIntoView({ block: "nearest" }); input.current?.focus({ preventScroll: true }); }
  }, [chat]);
  const again = () => { setBefore(chat.score?.total ?? before); step([]); };

  if (!chat) return error ? <p className="error" role="alert">{error}</p> : <Empty>Starting the chat.</Empty>;
  let reply = -1;
  return (
    <div className="threads training">
      <section className="thread">
        <header>
          <div><h2>{script.label}</h2><p className="note">Simulated scammer, writes in {LANGUAGE[script.language]}</p></div>
          <div className="controls">
            {chat.over ? <><button type="button" onClick={again} disabled={busy}>Same scammer again</button>
              <button type="button" className="second" onClick={onNew}>New chat</button></>
              : <button type="button" className="second" disabled={busy || !replies.length} onClick={() => step(replies, true)}>End chat and see score</button>}
          </div>
        </header>
        {chat.score && <Score chat={chat} before={before} heading={heading} />}
        <ol aria-live="polite">
          {chat.turns.map((t, i) => {
            const notes = t.role === "ai" ? chat.notes[(reply += 1)] || [] : [];
            return (
              <li key={i} className={t.role === "ai" ? "officer" : "suspect"}>
                <p>{t.text}</p>
                {notes.length > 0 && <ul className="reply-notes">{notes.map((n) => (
                  <li key={n.text} className={`note-${n.kind}`}><span aria-hidden="true">{MARK[n.kind]}</span><span><b>{KIND[n.kind]}:</b> {n.text}</span></li>))}</ul>}
              </li>
            );
          })}
        </ol>
        {error && <p className="error" role="alert">Your reply was not sent: {error}</p>}
        {!chat.over && (
          <form className="composer" onSubmit={(e) => { e.preventDefault(); if (text.trim()) step([...replies, text.trim()]); }}>
            <label htmlFor="reply">Your reply <span className="note">({choices.max_replies - replies.length} left)</span></label>
            <div><input id="reply" ref={input} value={text} maxLength={500} autoComplete="off" onChange={(e) => setText(e.target.value)} />
              <button type="submit" disabled={busy || !text.trim()}>Send</button></div>
          </form>
        )}
        <div ref={end} />
      </section>
      <aside className="revealed">
        <h2>You are</h2>
        <dl className="card">{Object.entries(persona.facts).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <h2>Details to find</h2>
        <ul className="to-find">{SLOTS.map(([slot, name]) => {
          const found = chat.learned.includes(slot);
          return <li key={slot} className={found ? "found" : ""}><span aria-hidden="true">{found ? "✓" : "○"}</span>{name}<span className="sr-only">{found ? ", found" : ", not yet"}</span></li>;
        })}</ul>
        <p className="note">Get them to tell you these. Never share an OTP or ID, never agree to pay, and do not let them guess who you are.</p>
      </aside>
    </div>
  );
}

export default function Training() {
  const [choices, setChoices] = useState(null);
  const [setup, setSetup] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { getTraining().then(setChoices).catch((e) => setError(e.message)); }, []);
  return (
    <>
      <h1>Training</h1>
      <p className="note">Practise on a simulated scammer. Every ID and name in it is invented. Your chats and scores are not saved, and nobody else can see them.</p>
      {error && <p className="error" role="alert">{error}</p>}
      {!choices ? !error && <Empty>Loading.</Empty>
        : setup ? <Chat setup={setup} choices={choices} onNew={() => setSetup(null)} />
          : <Setup choices={choices} onStart={setSetup} />}
    </>
  );
}
