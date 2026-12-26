import { useEffect, useState } from "react";
import { getRoles } from "../api/client.js";
import { ROLES, mainRole, platformName, plural, rolesInView } from "../lib/derive.js";
import { Empty } from "./chart-kit.jsx";

function Cell({ found, name, main }) {
  if (!found.length) return <td className="none">No sign</td>;
  const [first, ...more] = found;
  return (
    <td className={main ? "main" : ""}>
      <b>{plural(found.length, "message")}{main && ", most often"}</b>
      <q>{first.quote}</q>
      {more.length > 0 && <details><summary>{more.length} more<span className="sr-only"> for {name}</span></summary>
        <ul>{more.map((e) => <li key={e.message_id}><q>{e.quote}</q></li>)}</ul></details>}
    </td>
  );
}

function Rows({ accounts, onOpen }) {
  return accounts.map((m) => {
    const main = mainRole(m.evidence);
    return (
      <tr key={m.key}>
        <th scope="row"><button type="button" className="link" onClick={() => onOpen(m.conversations[0])}>{m.account}</button>
          <small>{platformName(m.platform)}</small></th>
        {ROLES.map(([role, name]) => <Cell key={role} name={name} found={m.evidence[role]} main={main === role} />)}
      </tr>
    );
  });
}

const Head = () => <thead><tr><th scope="col">Account</th>{ROLES.map(([role, name]) => <th key={role} scope="col">{name}</th>)}</tr></thead>;

/** Which accounts seem to recruit, collect money or threaten. ``data`` is filtered, and changes when a match is decided. */
export default function Roles({ data, onOpen }) {
  const [gangs, setGangs] = useState(null);
  const [error, setError] = useState(null);
  // asked again only when there is something new, not on every refresh of the page
  const version = `${data.messages.length}|${data.matches.map((m) => m.hit_id + m.decision).join()}`;
  useEffect(() => { getRoles().then((g) => { setGangs(g); setError(null); }).catch((e) => setError(e.message)); }, [version]);
  if (error) return <p className="error" role="alert">Could not load the roles: {error}</p>;
  if (!gangs) return <Empty>Loading.</Empty>;
  const shown = rolesInView(gangs, data);
  const groups = shown.filter((g) => g.accounts.length + g.outside > 1);
  const single = shown.filter((g) => g.accounts.length + g.outside === 1).flatMap((g) => g.accounts);
  if (!shown.length) return <Empty>No accounts in this view.</Empty>;
  return (
    <div className="roles">
      {groups.map((g) => (
        <section key={g.accounts[0].key}>
          <h3>{g.accounts.length + g.outside} accounts that may work together{g.outside > 0 && ` (${g.outside} outside this view)`}</h3>
          <p className="note">{[...new Set(g.links.map((l) => l.why))].join(". ")}</p>
          <div className="scroll"><table><Head /><tbody><Rows accounts={g.accounts} onOpen={onOpen} /></tbody></table></div>
        </section>
      ))}
      {single.length > 0 && (
        <section>
          <h3>{groups.length ? "Not linked to another account" : "No linked accounts yet"}</h3>
          <div className="scroll"><table><Head /><tbody><Rows accounts={single} onOpen={onOpen} /></tbody></table></div>
        </section>
      )}
    </div>
  );
}
