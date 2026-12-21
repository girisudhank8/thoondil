import { useEffect, useState } from "react";
import { listEngagements } from "../api/client.js";
import StatusPill from "../components/StatusPill.jsx";

// Module 4 owns this page. Today it lists engagements from the backend.
export default function Dashboard() {
  const [engagements, setEngagements] = useState([]);
  const [error, setError] = useState(null);

  useEffect(() => {
    listEngagements().then(setEngagements).catch((e) => setError(e.message));
  }, []);

  if (error) return <p>Could not load engagements: {error}</p>;
  return (
    <section>
      <h2>Engagements</h2>
      <ul>
        {engagements.map((e) => (
          <li key={e.id}>
            {e.id} · {e.case_ref} · <StatusPill state={e.state} />
          </li>
        ))}
      </ul>
    </section>
  );
}
