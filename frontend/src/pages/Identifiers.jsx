import { useState } from "react";
import { Empty } from "../components/chart-kit.jsx";
import { distinctValues, stamp, typeName } from "../lib/derive.js";

const CLASS = { observed: "Seen in text", claim: "Suspect's claim", inference: "Worked out" };

export default function Identifiers({ data, open }) {
  const [query, setQuery] = useState("");
  const [type, setType] = useState("");
  const { shared, names: nameOf } = data;
  const values = [...distinctValues(data.indicators).values()];
  const types = [...Map.groupBy(values, (v) => v.type)].sort((a, b) => b[1].length - a[1].length);
  const rows = values
    .filter((v) => (!type || v.type === type) && `${v.value} ${typeName(v.type)}`.toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a, b) => shared.has(b.key) - shared.has(a.key) || b.conversations.size - a.conversations.size || b.indicators.length - a.indicators.length);
  return (
    <>
      <h1>Identifiers</h1>
      <section className="figure">
        <label className="search">Find an identifier <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} /></label>
        <label className="search">Type <select value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All types ({values.length})</option>
          {types.map(([t, list]) => <option key={t} value={t}>{typeName(t)} ({list.length})</option>)}
        </select></label>
        {!rows.length ? <Empty>No identifier matches.</Empty> : (
          <div className="scroll full">
            <table>
              <thead><tr>{["Identifier", "Type", "Basis", "Accounts", "Times given", "First seen"].map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
              <tbody>
                {rows.map((v) => (
                  <tr key={v.key} className={shared.has(v.key) ? "is-shared" : ""}>
                    <td><b>{v.value}</b></td><td>{typeName(v.type)}</td><td>{CLASS[v.indicators[0].class]}</td>
                    <td>{[...v.conversations].map((id) => <button key={id} type="button" className="link" onClick={() => open(id)}>{nameOf.get(id)}</button>)}</td>
                    <td>{v.indicators.length}</td><td>{stamp(v.firstAt)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
