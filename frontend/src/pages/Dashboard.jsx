import { LineChart } from "../components/charts.jsx";
import { Figure } from "../components/chart-kit.jsx";
import Lines from "../components/Lines.jsx";
import {
  SLOTS, byDay, distinctValues, duration, median, ms, platformName, reasonName, replyTimes, said, stamp, valueKey,
} from "../lib/derive.js";

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export default function Dashboard({ data, open, go }) {
  const { conversations, messages, indicators, drafts, matches } = data;
  const account = new Map(conversations.map((c) => [c.conversation_id, c.account]));
  const suspect = messages.filter((m) => m.kind === "suspect");
  const ours = messages.filter((m) => m.kind !== "suspect");
  const values = [...distinctValues(indicators).values()];
  const { shared } = data;
  const linked = new Set([...shared.values()].flatMap((v) => [...v.conversations]));
  const inView = conversations.filter((c) => linked.has(c.conversation_id)).length;
  const outside = linked.size - inView;
  const waiting = matches.filter((m) => m.decision === "pending");
  const stopped = ours.filter((m) => ["failed", "rejected_by_guard"].includes(m.delivery_status));
  const pendingDrafts = drafts.filter((d) => d.status === "pending");
  const takenOver = data.engagements.filter((e) => e.state === "taken_over"
    && conversations.some((c) => c.engagement_id === e.id));

  const days = byDay(messages);
  const countDay = (keep) => days.map((d) => d.items.filter(keep).length);
  const upTo = (list) => days.map((d) => list.filter((v) =>
    ms(v.firstAt) < Date.parse(`${d.key}T00:00:00+05:30`) + 86_400_000).length);
  const found = upTo(values);
  // a value becomes shared when the second account gives it
  const sharedSince = upTo([...shared.values()].map((v) => {
    const first = new Map();
    v.indicators.forEach((i) => { if (!first.has(i.conversation_id) || ms(i.at) < ms(first.get(i.conversation_id))) first.set(i.conversation_id, i.at); });
    return { firstAt: [...first.values()].sort((a, b) => ms(a) - ms(b))[1] };
  }));

  const replies = replyTimes(messages);
  const typical = median(replies.map((r) => r.minutes));

  const fromSuspect = countDay((m) => m.kind === "suspect");
  const fromUs = countDay((m) => m.kind !== "suspect");
  const average = days.length ? +(suspect.length / days.length).toFixed(1) : 0;
  const firstShared = sharedSince.findIndex((n) => n > 0);

  const revealed = (cid, slot) => [...new Map(indicators
    .filter((i) => i.conversation_id === cid && i.slot === slot).map((i) => [valueKey(i), i])).values()];
  const replyMedian = (cid) => median(replies.filter((r) => r.conversation_id === cid).map((r) => r.minutes));

  return (
    <>
      <div className="lead">
        <div>
          <h1>{outside
            ? `${plural(shared.size, "shared identifier")} ${shared.size === 1 ? "leads" : "lead"} to ${plural(outside, "account")} outside this view`
            : shared.size
            ? `${plural(shared.size, "shared identifier")} ${shared.size === 1 ? "links" : "link"} ${inView} of ${plural(conversations.length, "account")}`
            : `No links yet between ${plural(conversations.length, "account")}`}</h1>
          <dl className="counts">
            <div><dt>Messages</dt><dd>{messages.length}</dd></div>
            <div><dt>Identifiers found</dt><dd>{values.length}</dd></div>
            <div><dt>Typical suspect reply</dt><dd>{typical === null ? "–" : duration(typical)}</dd></div>
          </dl>
        </div>
        <section className="attention">
          <h2>Needs your attention</h2>
          <ul>
            {waiting.length > 0 && <li><button type="button" className="link" onClick={() => go("Links")}>{plural(waiting.length, "match", "matches")} to confirm or reject</button></li>}
            {stopped.map((m) => <li key={m.message_id}><button type="button" className="link" onClick={() => open(m.conversation_id)}>{account.get(m.conversation_id)} reply not sent: {reasonName(m.delivery_reason)}</button></li>)}
            {takenOver.map((e) => <li key={e.id}><button type="button" className="link" onClick={() => open(conversations.find((c) => c.engagement_id === e.id).conversation_id)}>{e.target || e.id} is under officer control</button></li>)}
            {pendingDrafts.length > 0 && <li>{plural(pendingDrafts.length, "draft")} waiting in the officer console</li>}
            {!waiting.length && !stopped.length && !takenOver.length && !pendingDrafts.length && <li>Nothing is waiting.</li>}
          </ul>
        </section>
      </div>

      <Figure className="hero" title="Conversation lines"
        note="Each line is one suspect account, left to right in time. Spacing shows order, not exact time. Select an account to read the chat."
        legend={[["Suspect message", "var(--suspect)"], ["Our reply", "var(--ours)"], ["Identifier", "var(--muted)", "ring"],
          ["Shared identifier", "var(--shared)"], ["Confirmed match", "var(--shared)", "line"], ["Match waiting for review", "var(--shared)", "dash"]]}
        table={{ cols: ["Time", "Account", "From", "Message"], rows: [...messages].sort((a, b) => ms(a.at) - ms(b.at)).map((m) =>
          [stamp(m.at), account.get(m.conversation_id), m.kind === "suspect" ? "Suspect" : m.kind === "ai" ? "AI" : "Officer", said(m)]) }}>
        <Lines data={data} onOpen={open} />
      </Figure>

      <div className="grid-charts">
        <Figure title="Messages per day" legend={[["Suspect", "var(--suspect)", "line"], ["Our replies", "var(--ours)", "line"], ["Suspect average", "var(--muted)", "dash"]]}
          table={{ cols: ["Day", "Suspect", "Our replies"], rows: [...days.map((d, i) => [d.label, fromSuspect[i], fromUs[i]]), ["Suspect average", average, ""]] }}>
          <LineChart labels={days.map((d) => d.label)} level={{ value: average, label: `Suspect average: ${average} a day` }} series={[
            { name: "suspect messages", color: "var(--suspect)", values: fromSuspect },
            { name: "our replies", color: "var(--ours)", values: fromUs }]} />
        </Figure>
        <Figure title="Identifiers found so far" legend={[["All identifiers", "var(--ink)", "line"], ["Shared by two or more accounts", "var(--shared)", "line"]]}
          table={{ cols: ["Day", "All", "Shared"], rows: days.map((d, i) => [d.label, found[i], sharedSince[i]]) }}>
          <LineChart labels={days.map((d) => d.label)}
            moment={firstShared >= 0 ? { index: firstShared, label: `First link found, ${days[firstShared].label}` } : null} series={[
              { name: "identifiers", color: "var(--ink)", values: found, area: true },
              { name: "shared", color: "var(--shared)", values: sharedSince }]} />
        </Figure>
      </div>

      <Figure title="What each account has revealed" note="Shared identifiers have an orange mark. A dash is something the AI should still ask for.">
        <div className="scroll">
          <table className="accounts">
            <thead><tr><th scope="col">Account</th>{SLOTS.map(([s, name]) => <th key={s} scope="col">{name}</th>)}<th scope="col">Usual reply time</th></tr></thead>
            <tbody>
              {conversations.map((c) => {
                const mid = replyMedian(c.conversation_id);
                return (
                  <tr key={c.conversation_id}>
                    <th scope="row"><button type="button" className="link" onClick={() => open(c.conversation_id)}>{c.account}</button><small>{platformName(c.platform)}</small></th>
                    {SLOTS.map(([slot]) => {
                      const list = revealed(c.conversation_id, slot);
                      return <td key={slot}>{list.length ? list.map((i) => <span key={i.indicator_id} className={shared.has(valueKey(i)) ? "value shared" : "value"}>{i.value}</span>) : "–"}</td>;
                    })}
                    <td>{mid === null ? "–" : duration(mid)}</td>
                  </tr>
                );
              })}
            </tbody>
            <tfoot><tr><th scope="row" colSpan={SLOTS.length + 1}>All accounts, for comparison</th><td>{typical === null ? "–" : duration(typical)}</td></tr></tfoot>
          </table>
        </div>
      </Figure>
    </>
  );
}
