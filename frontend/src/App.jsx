import { useState } from "react";
import Conversations from "./pages/Conversations.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import SuspectDetail from "./pages/SuspectDetail.jsx";

const PAGES = {
  Dashboard,
  Conversations,
  "Suspect detail": SuspectDetail,
};

export default function App() {
  const [page, setPage] = useState("Dashboard");
  const Page = PAGES[page];
  return (
    <div style={{ fontFamily: "system-ui, sans-serif", padding: "1rem 1.5rem" }}>
      <header style={{ display: "flex", gap: "1rem", alignItems: "baseline" }}>
        <h1 style={{ fontSize: "1.2rem" }}>Thoondil · Dashboard</h1>
        {Object.keys(PAGES).map((name) => (
          <button key={name} type="button" onClick={() => setPage(name)} disabled={name === page}>
            {name}
          </button>
        ))}
      </header>
      <Page />
    </div>
  );
}
