import { useCallback, useEffect, useRef, useState } from "react";
import { approveWarning, getWarnings } from "../api/client.js";
import { Empty } from "../components/chart-kit.jsx";
import { plural, stamp } from "../lib/derive.js";
import { drawPoster } from "../lib/poster.js";
import { save } from "../lib/save.js";

const LANGS = [["en", "English"], ["ta", "தமிழ்"]];
const TACTIC = {
  otp_request: "asks for an OTP or PIN", id_document: "asks for ID documents", remote_access: "asks for a remote-access app",
  payment_qr: "sends a payment QR code", payment_demand: "asks for money", link: "sends links",
  threat: "threatens", video_call: "asks for a video call", new_contact: "moves to another contact",
};
const keyOf = (s) => `${s.scam_type}|${s.simulated}`;
const clean = (text) => ({ title: text.title.trim(), lines: text.lines.map((l) => l.trim()).filter(Boolean) });
const asText = (text, footer) => [text.title, "", ...text.lines.map((l) => `• ${l}`), "", footer].join("\n");

function Poster({ text, lang, footer, simulated }) {
  const canvas = useRef(null);
  useEffect(() => {
    // drawn off screen first, so a slow drawing can never replace a newer one
    let current = true;
    const next = document.createElement("canvas");
    drawPoster(next, { text: clean(text), lang, footer, simulated, draft: true }).then(() => {
      if (!current || !canvas.current) return;
      Object.assign(canvas.current, { width: next.width, height: next.height });
      canvas.current.getContext("2d").drawImage(next, 0, 0);
    });
    return () => { current = false; };
  }, [text, lang, footer, simulated]);
  return <canvas ref={canvas} className="poster" role="img" aria-label={`Poster preview: ${text.title}`} />;
}

function Approved({ warning, footer }) {
  const [copied, setCopied] = useState(null);
  const download = async (lang) => {
    const canvas = document.createElement("canvas");
    await drawPoster(canvas, { text: warning[lang], lang, footer: footer[lang], simulated: warning.simulated });
    canvas.toBlob((blob) => save(blob, `warning-${warning.scam_type}-${lang}.png`));
  };
  const copy = async (lang) => {
    await navigator.clipboard.writeText(asText(warning[lang], footer[lang]));
    setCopied(lang);
  };
  return (
    <li>
      <div><b>{warning.en.title}</b><span lang="ta">{warning.ta.title}</span>
        <span className="note">Approved by {warning.approved_by} on {stamp(warning.approved_at)}{warning.simulated && ", from simulated chats"}</span></div>
      <div className="actions">{LANGS.map(([lang, name]) => (
        <span key={lang}><b lang={lang}>{name}</b>
          <button type="button" onClick={() => download(lang)} aria-label={`Download ${name} poster: ${warning.en.title}`}>Download poster</button>
          <button type="button" className="second" onClick={() => copy(lang)} aria-label={`Copy ${name} text: ${warning.en.title}`}>{copied === lang ? "Copied" : "Copy text"}</button>
        </span>))}</div>
    </li>
  );
}

export default function Warnings() {
  const [found, setFound] = useState(null);
  const [selected, setSelected] = useState(null);
  const [edits, setEdits] = useState({}); // key -> {en, ta}, kept while switching between warnings
  const [lang, setLang] = useState("en");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => getWarnings().then(setFound).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  if (!found) return <><h1>Warnings</h1>{error ? <p className="error" role="alert">{error}</p> : <Empty>Loading.</Empty>}</>;
  const { suggestions, approved, footer } = found;
  const s = suggestions.find((x) => keyOf(x) === selected) || suggestions[0];
  const texts = s && (edits[keyOf(s)] || { en: s.en, ta: s.ta });
  const edit = (change) => setEdits({ ...edits, [keyOf(s)]: { ...texts, [lang]: { ...texts[lang], ...change } } });

  const approve = async () => {
    setBusy(true);
    setError(null);
    try {
      await approveWarning({ scam_type: s.scam_type, simulated: s.simulated, tactics: s.tactics, en: clean(texts.en), ta: clean(texts.ta) });
      const { [keyOf(s)]: _, ...rest } = edits;
      setEdits(rest);
      setSelected(keyOf(s)); // the list is sorted again after an approval
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <h1>Warnings</h1>
      <p className="note">Scams seen in the chats, as warnings for the public. Nothing is published from here.</p>
      {!s ? <section className="figure"><Empty>No scam has been recognised in the chats yet.</Empty></section> : (
        <div className="warnings">
          <ul className="scam-list">
            {suggestions.map((x) => (
              <li key={keyOf(x)}><button type="button" aria-pressed={x === s} onClick={() => { setSelected(keyOf(x)); setError(null); }}>
                <b>{x.name}</b>
                <span>Seen in {plural(x.conversations, "chat")}{x.simulated && " (simulated)"}</span>
                {x.approved && !x.new_tactics.length ? <span className="done">✓ Warning approved</span>
                  : x.new_tactics.length > 0 && <span className="new">{x.approved ? "New: " : ""}{x.new_tactics.map((t) => TACTIC[t]).join(", ")}</span>}
              </button></li>
            ))}
          </ul>
          <section className="figure editor">
            <div className="langs" role="group" aria-label="Language">
              {LANGS.map(([code, name]) => <button key={code} type="button" className="second" lang={code} aria-pressed={lang === code} onClick={() => setLang(code)}>{name}</button>)}
            </div>
            <label>Title<input value={texts[lang].title} maxLength={120} lang={lang} onChange={(e) => edit({ title: e.target.value })} /></label>
            <label>Points, one on each line
              <textarea rows={12} lang={lang} value={texts[lang].lines.join("\n")} onChange={(e) => edit({ lines: e.target.value.split("\n") })} /></label>
            <p className="note">Do not hint at an open case. IDs, numbers, links and names from the chats are refused.</p>
            {error && <p className="error" role="alert">{error}</p>}
            <button type="button" disabled={busy} onClick={approve}>{busy ? "Saving…" : "Approve both languages"}</button>
          </section>
          <Poster text={texts[lang]} lang={lang} footer={footer[lang]} simulated={s.simulated} />
        </div>
      )}
      <section className="figure">
        <h2>Approved warnings</h2>
        {approved.length ? <ul className="approved">{approved.map((w) => <Approved key={w.warning_id} warning={w} footer={footer} />)}</ul>
          : <Empty>None yet. Approve a warning to download its poster.</Empty>}
      </section>
    </>
  );
}
