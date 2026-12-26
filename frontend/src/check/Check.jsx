import { useEffect, useRef, useState } from "react";

// The public page. It is built on its own: nothing from the investigator dashboard is imported here.
const MAX = 3000;
const T = {
  en: {
    title: "Is this a scam?", intro: "Paste a message you received. You will see its warning signs and what to do.",
    label: "The message", placeholder: "Paste the message here", check: "Check the message", checking: "Checking…",
    privacy: "The message is not saved. Leave out your own passwords and codes.", examples: "Or try an example:",
    danger: "This looks like a scam", careful: "Be careful", unsure: "We can't tell",
    dangerText: "Do not reply, pay or click.", carefulText: "It has warning signs. Check with the real company or person first.",
    unsureText: "We did not find enough known signs, but it can still be a scam. Ask yourself:",
    questions: ["Does it ask for money, a code or your details?", "Does it ask you to install or open something?", "Is it someone you have never met, or a new number?"],
    questionsEnd: "If any answer is yes, treat it as a scam.",
    like: "Remember:", signs: "Warning signs", said: "in the message:", todo: "What to do", call: "Call 1930", site: "Report online",
    again: "Check another message", limit: "This check uses simple rules and can be wrong.",
    failed: "The check is not working right now. If you lost money, call 1930.",
  },
  ta: {
    title: "இது மோசடியா?", intro: "உங்களுக்கு வந்த மெசேஜை இங்கே ஒட்டுங்கள். அதில் உள்ள எச்சரிக்கை அறிகுறிகளையும், என்ன செய்ய வேண்டும் என்பதையும் காட்டுவோம்.",
    label: "மெசேஜ்", placeholder: "மெசேஜை இங்கே ஒட்டுங்கள்", check: "மெசேஜைச் சரிபார்", checking: "பார்க்கிறோம்…",
    privacy: "மெசேஜ் சேமிக்கப்படாது. உங்கள் பாஸ்வேர்டு, குறியீடுகளை இங்கே எழுதாதீர்கள்.", examples: "அல்லது ஒரு உதாரணம்:",
    danger: "இது மோசடி போல் தெரிகிறது", careful: "கவனமாக இருங்கள்", unsure: "உறுதியாகச் சொல்ல முடியவில்லை",
    dangerText: "பதில் அனுப்பாதீர்கள், பணம் கொடுக்காதீர்கள், எதையும் திறக்காதீர்கள்.", carefulText: "எச்சரிக்கை அறிகுறிகள் உள்ளன. உண்மையான நிறுவனத்திடமோ நபரிடமோ முதலில் கேளுங்கள்.",
    unsureText: "தெரிந்த அறிகுறிகள் போதுமான அளவு இல்லை. ஆனாலும் இது மோசடியாக இருக்கலாம். யோசித்துப் பாருங்கள்:",
    questions: ["பணம், குறியீடு அல்லது உங்கள் விவரங்களைக் கேட்கிறார்களா?", "எதையாவது நிறுவவோ திறக்கவோ சொல்கிறார்களா?", "நீங்கள் சந்திக்காதவரா, அல்லது புதிய எண்ணா?"],
    questionsEnd: "ஒன்றுக்காவது ஆம் என்றால், மோசடி என்றே நினைத்துக்கொள்ளுங்கள்.",
    like: "நினைவில் கொள்ளுங்கள்:", signs: "எச்சரிக்கை அறிகுறிகள்", said: "மெசேஜில்:", todo: "என்ன செய்ய வேண்டும்", call: "1930 அழைக்க", site: "புகார் அளிக்க",
    again: "வேறு மெசேஜைப் பார்க்க", limit: "இது எளிய விதிகளால் செய்யும் சோதனை. தவறாகவும் இருக்கலாம்.",
    failed: "சோதனை இப்போது வேலை செய்யவில்லை. பணத்தை இழந்திருந்தால் 1930-ஐ அழையுங்கள்.",
  },
};
const EXAMPLES = [
  ["Job", "வேலை", "Part time job from home. Daily 3000 earn pannalam. Registration fee 500, pay to newjobs@okbank"],
  ["Digital arrest", "டிஜிட்டல் கைது", "This is CBI. A warrant is issued in your name for money laundering. Stay on this video call or you will be arrested today."],
  ["Bank code", "வங்கிக் குறியீடு", "482913 is your OTP for login. Valid for 10 minutes. Do not share it with anyone."],
];

async function checkMessage(text) {
  const resp = await fetch("/api/check", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return resp.json();
}

function Result({ result, lang, t }) {
  const heading = useRef(null);
  useEffect(() => {
    heading.current.focus({ preventScroll: true }); // so a screen reader reads it out
    heading.current.closest("section").scrollIntoView({ block: "start" });
  }, [result]);
  return (
    <section className={`verdict ${result.verdict}`}>
      <div className="banner">
        <h2 ref={heading} tabIndex={-1}>{t[result.verdict]}</h2>
        <p>{t[`${result.verdict}Text`]}</p>
        {result.verdict === "unsure" && <><ul>{t.questions.map((q) => <li key={q}>{q}</li>)}</ul><p><b>{t.questionsEnd}</b></p></>}
        {result.title && <p className="like">{t.like} <b>{result.title[lang]}</b></p>}
      </div>
      {result.signs.length > 0 && (
        <div className="block"><h3>{t.signs}</h3>
          <ul className="signs">{result.signs.map((s) => <li key={s.kind}><b>{s[lang]}</b><q>{s.quote}</q></li>)}</ul></div>
      )}
      <div className="block"><h3>{t.todo}</h3>
        <ol>{result.advice[lang].map((a) => <li key={a}>{a}</li>)}</ol></div>
    </section>
  );
}

export default function Check() {
  const [lang, setLang] = useState(() => (navigator.language?.startsWith("ta") ? "ta" : "en"));
  const [text, setText] = useState("");
  const [result, setResult] = useState(null);
  const [state, setState] = useState("ready"); // ready | checking | failed
  const input = useRef(null);
  const t = T[lang];
  useEffect(() => { document.documentElement.lang = lang; document.title = t.title; }, [lang, t]);

  const run = async (message) => {
    if (!message.trim()) { input.current.focus(); return; }
    setState("checking");
    setResult(null);
    try {
      setResult(await checkMessage(message));
      setState("ready");
    } catch {
      setState("failed");
    }
  };
  const example = (message) => { setText(message); run(message); };
  const again = () => { setText(""); setResult(null); input.current.focus(); };

  return (
    <>
      <main>
        <div className="langs" role="group" aria-label="Language / மொழி">
          <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")}>English</button>
          <button type="button" lang="ta" aria-pressed={lang === "ta"} onClick={() => setLang("ta")}>தமிழ்</button>
        </div>
        <h1>{t.title}</h1>
        <p className="intro">{t.intro}</p>
        <form onSubmit={(e) => { e.preventDefault(); run(text); }}>
          <label htmlFor="message">{t.label}</label>
          <textarea id="message" ref={input} rows={6} maxLength={MAX} value={text} placeholder={t.placeholder}
            aria-describedby="privacy" onChange={(e) => { setText(e.target.value); setResult(null); }} />
          <p id="privacy">{t.privacy}</p>
          <button type="submit" className="go" disabled={state === "checking"}>{state === "checking" ? t.checking : t.check}</button>
        </form>
        {!result && (
          <p className="examples">{t.examples} {EXAMPLES.map(([en, ta, message]) => (
            <button key={en} type="button" onClick={() => example(message)}>{lang === "ta" ? ta : en}</button>))}</p>
        )}
        {state === "failed" && <p className="failed" role="alert">{t.failed}</p>}
        {result && <><Result result={result} lang={lang} t={t} />
          <button type="button" className="again" onClick={again}>{t.again}</button></>}
        <p className="limit">{t.limit}</p>
      </main>
      <footer>
        <a className="call" href="tel:1930">{t.call}</a>
        <a href="https://cybercrime.gov.in" rel="noreferrer">{t.site}</a>
      </footer>
    </>
  );
}
