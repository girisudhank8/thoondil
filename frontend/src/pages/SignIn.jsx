import { useEffect, useState } from "react";
import { getMeta, signIn } from "../api/client.js";
import Logo from "../components/Logo.jsx";

export default function SignIn({ onSignedIn }) {
  const [officer, setOfficer] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [demo, setDemo] = useState(false);
  useEffect(() => { getMeta().then((m) => setDemo(m.mode === "demo")).catch(() => {}); }, []);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onSignedIn((await signIn(officer.trim(), code)).officer_id);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  return (
    <main className="signin">
      <div className="signin-mark"><Logo /></div>
      <div className="signin-side">
        <h1>Thoondil <span lang="ta">தூண்டில்</span></h1>
        <p>Scam chats, the payment IDs and phone numbers in them, and the accounts they connect.</p>
        <form onSubmit={submit}>
          <label>Officer ID
            <input value={officer} onChange={(e) => setOfficer(e.target.value)} required maxLength={64} autoComplete="username" autoFocus />
          </label>
          <label>Access code
            <input type="password" value={code} onChange={(e) => setCode(e.target.value)} required autoComplete="current-password" />
          </label>
          {error && <p className="error" role="alert">Not signed in: {error}.</p>}
          <button type="submit" disabled={busy || !officer.trim()}>Sign in</button>
          {demo && <p className="note">This is the demo with simulated data. Use any officer ID and the code <b>thoondil-demo</b>.</p>}
        </form>
      </div>
    </main>
  );
}
