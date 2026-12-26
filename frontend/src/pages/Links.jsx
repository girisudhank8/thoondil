import { Figure } from "../components/chart-kit.jsx";
import Matches from "../components/Matches.jsx";
import Network from "../components/Network.jsx";
import Roles from "../components/Roles.jsx";
import { distinctValues, typeName } from "../lib/derive.js";

export default function Links({ data, open, reload }) {
  const { conversations, indicators, matches } = data;
  const values = [...distinctValues(indicators).values()];
  const nameOf = new Map(conversations.map((c) => [c.conversation_id, c.account]));
  return (
    <>
      <h1>Links between accounts</h1>
      <Figure className="hero" title="Link diagram"
        note="Accounts are joined to every identifier they gave. Point at one to see only its links."
        legend={[["Suspect account", "var(--suspect)"], ["Shared identifier", "var(--shared)"], ["Given once, or a shared name", "var(--muted)", "ring"]]}
        table={{ cols: ["Identifier", "Type", "Accounts"], rows: values.map((v) => [v.value, typeName(v.type), [...v.conversations].map((id) => nameOf.get(id)).join(", ")]) }}>
        <Network data={data} onOpen={open} />
      </Figure>
      <Figure title="Who seems to do what" note="Taken from the wording of their messages, so treat it as a lead and read the chat. One person can run several accounts.">
        <Roles data={data} onOpen={open} />
      </Figure>
      <Figure title="Matches to review" note="A match is a lead. It does not prove that one person runs both accounts.">
        <Matches matches={matches} onChange={reload} onOpen={open} />
      </Figure>
    </>
  );
}
