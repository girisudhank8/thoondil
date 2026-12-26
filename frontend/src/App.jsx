import { useCallback, useEffect, useMemo, useState } from "react";
import { getDashboard, getSession, signOut } from "./api/client.js";
import { TipProvider } from "./components/chart-kit.jsx";
import Logo from "./components/Logo.jsx";
import { applyFilters, platformName } from "./lib/derive.js";
import Conversations from "./pages/Conversations.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Evidence from "./pages/Evidence.jsx";
import Identifiers from "./pages/Identifiers.jsx";
import Links from "./pages/Links.jsx";
import SignIn from "./pages/SignIn.jsx";
import Training from "./pages/Training.jsx";
import Warnings from "./pages/Warnings.jsx";

const PAGES = { Overview: Dashboard, Links, Conversations, Identifiers, Evidence, Warnings, Training };
const UNFILTERED = new Set(["Warnings", "Training"]); // not about the filtered chats
const pageFromHash = () => {
  const name = window.location.hash.slice(1);
  return name in PAGES ? name : "Overview";
};
const unique = (list) => [...new Set(list)].sort();

export default function App() {
  const [officer, setOfficer] = useState(undefined); // undefined: not known yet, null: signed out
  useEffect(() => { getSession().then((s) => setOfficer(s.officer_id)).catch(() => setOfficer(null)); }, []);
  const signedOut = useCallback(() => setOfficer(null), []);
  if (officer === undefined) return null;
  if (officer === null) return <SignIn onSignedIn={setOfficer} />;
  return <Workspace officer={officer} onSignedOut={signedOut} />;
}

function Workspace({ officer, onSignedOut }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [page, setPage] = useState(pageFromHash);
  const [selected, setSelected] = useState(null);
  const [filters, setFilters] = useState({ caseRef: "", platform: "", days: 0 });

  const reload = useCallback(() => getDashboard()
    .then((d) => { setData(d); setError(null); })
    .catch((e) => (e.status === 401 ? onSignedOut() : setError(e.message))), [onSignedOut]);
  useEffect(() => {
    reload();
    const timer = setInterval(reload, 5000);
    const onHash = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => { clearInterval(timer); window.removeEventListener("hashchange", onHash); };
  }, [reload]);

  const scoped = useMemo(() => data && applyFilters(data, filters), [data, filters]);
  const go = (name) => { window.location.hash = name; window.scrollTo(0, 0); };
  const open = (id) => { setSelected(id); go("Conversations"); };
  const set = (key) => (e) => setFilters({ ...filters, [key]: key === "days" ? +e.target.value : e.target.value });
  const Page = PAGES[page];

  return (
    <TipProvider>
      <header className="top">
        <p className="brand"><Logo />Thoondil</p>
        <nav aria-label="Pages">
          {Object.keys(PAGES).map((name) => (
            <a key={name} href={`#${name}`} aria-current={name === page ? "page" : undefined}>{name}</a>
          ))}
        </nav>
        <p className="who">{officer}
          <button type="button" onClick={() => signOut().then(onSignedOut).catch((e) => setError(e.message))}>Sign out</button>
        </p>
      </header>
      {data && !UNFILTERED.has(page) && (
        <div className="filters">
          <label>Case <select value={filters.caseRef} onChange={set("caseRef")}>
            <option value="">All cases</option>
            {unique(data.conversations.map((c) => c.case_ref)).map((c) => <option key={c}>{c}</option>)}
          </select></label>
          <label>Platform <select value={filters.platform} onChange={set("platform")}>
            <option value="">All platforms</option>
            {unique(data.conversations.map((c) => c.platform)).map((p) => <option key={p} value={p}>{platformName(p)}</option>)}
          </select></label>
          <label>Period <select value={filters.days} onChange={set("days")}>
            <option value={0}>All dates</option><option value={1}>Last 24 hours</option>
            <option value={3}>Last 3 days</option><option value={7}>Last 7 days</option>
          </select></label>
          {data.conversations.some((c) => c.simulated) && <p className="simulated">
            {data.conversations.every((c) => c.simulated) ? "Simulated data. No real people or accounts." : "Includes simulated chats."}</p>}
        </div>
      )}
      <main>
        {error && <p className="error" role="alert">{data ? "Live updates stopped" : "Could not load the case"}: {error}. Check that the backend is running on port 8765.</p>}
        {!data && !error && <p className="empty">Loading the case.</p>}
        {scoped && <Page data={scoped} open={open} go={go} selected={selected} officer={officer} reload={reload} />}
      </main>
    </TipProvider>
  );
}
