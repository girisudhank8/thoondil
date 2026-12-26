// Everything the charts show is counted here, from the records /api/dashboard returns.

const IST = "Asia/Kolkata";
const DAY = 86_400_000;
const dayKeyFmt = new Intl.DateTimeFormat("en-CA", { timeZone: IST });
const dayFmt = new Intl.DateTimeFormat("en-IN", { timeZone: IST, day: "numeric", month: "short" });
const stampFmt = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST, day: "numeric", month: "short", hour: "numeric", minute: "2-digit",
});

export const ms = (at) => new Date(at).getTime();
export const dayKey = (at) => dayKeyFmt.format(new Date(at));
export const dayLabel = (at) => dayFmt.format(new Date(at));
export const stamp = (at) => stampFmt.format(new Date(at));

export const PLATFORMS = { telegram: "Telegram", website: "Website", simulator: "Simulator" };
export const platformName = (p) => PLATFORMS[p] || p;

export const TYPES = {
  upi_id: "UPI ID", upi_link: "UPI link", bank_account: "Bank account", ifsc: "IFSC code",
  crypto_wallet: "Crypto wallet", qr_payload: "QR code", phone: "Phone number",
  whatsapp_link: "WhatsApp link", telegram_handle: "Telegram handle", telegram_link: "Telegram link",
  email: "Email", url: "Website", domain: "Domain", person_name: "Name", company: "Company",
  agency: "Agency", officer_id: "Officer named", claimed_location: "Location",
  marked_detail: "Detail we invented",
};
export const typeName = (t) => TYPES[t] || t;

export const SLOTS = [
  ["payment_identifier", "Payment details"], ["alternate_contact", "Other contact"],
  ["platform_or_website", "Website or app"], ["operator_names", "Names and company"],
  ["claimed_location", "Location"],
];
// A shared name or city is common; a shared payment ID, contact or website is a lead.
const LINKING_SLOTS = new Set(["payment_identifier", "alternate_contact", "platform_or_website"]);

export const STOP_REASONS = {
  captcha: "CAPTCHA", login_required: "login page", payment_step: "payment step",
  off_scope: "address outside the approved site",
};
export const reasonName = (r) => STOP_REASONS[r] || (r || "unknown reason").replaceAll("_", " ");

/** A message in one line, with what it carried besides text. */
export function said({ text, attached = [] }) {
  if (!attached.length) return text;
  return text.trim() ? `${text} (${attached.join(", ")})` : attached.join(", ");
}

export const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export const valueKey = (i) => `${i.type}|${i.value_norm}`;

export function applyFilters(data, { caseRef, platform, days }) {
  const conversations = data.conversations.filter((c) =>
    (!caseRef || c.case_ref === caseRef) && (!platform || c.platform === platform));
  const ids = new Set(conversations.map((c) => c.conversation_id));
  const since = days ? ms(data.generated_at) - days * DAY : -Infinity;
  const inScope = (x) => ids.has(x.conversation_id) && ms(x.at) >= since;
  const indicators = data.indicators.filter(inScope);
  const seen = new Set(indicators.map(valueKey));
  return {
    ...data,
    conversations,
    names: new Map(data.conversations.map((c) => [c.conversation_id, c.account])),
    // judged on every record, so a filter cannot hide a link to an account outside it
    shared: new Map([...sharedValues(data.indicators, data.matches)].filter(([key]) => seen.has(key))),
    messages: data.messages.filter(inScope),
    indicators,
    drafts: data.drafts.filter(inScope),
    matches: data.matches.filter((m) => ids.has(m.a.conversation_id) || ids.has(m.b.conversation_id)),
  };
}

/** Distinct values: key -> {type, value, slot, conversations, indicators, firstAt}. */
export function distinctValues(indicators) {
  const out = new Map();
  for (const i of indicators) {
    const key = valueKey(i);
    if (!out.has(key)) {
      out.set(key, { key, type: i.type, value: i.value, slot: i.slot, conversations: new Set(), indicators: [], firstAt: i.at });
    }
    const v = out.get(key);
    v.conversations.add(i.conversation_id);
    v.indicators.push(i);
    if (ms(i.at) < ms(v.firstAt)) v.firstAt = i.at;
  }
  return out;
}

export function sharedValues(indicators, matches) {
  const verdicts = new Map();
  for (const m of matches) {
    for (const s of m.shared) {
      const key = `${s.type}|${s.value}`;
      verdicts.set(key, [...(verdicts.get(key) || []), m.decision]);
    }
  }
  return new Map([...distinctValues(indicators)].filter(([key, v]) =>
    v.conversations.size > 1 && LINKING_SLOTS.has(v.slot) && !key.startsWith("qr_payload|") // the payment ID inside it counts
    && !(verdicts.get(key) || ["none"]).every((d) => d === "rejected")));
}

/** One entry per Indian calendar day from the first record to the last, quiet days included. */
export function byDay(records) {
  if (!records.length) return [];
  const groups = Map.groupBy(records, (r) => dayKey(r.at));
  const keys = [...groups.keys()].sort();
  const out = [];
  for (let t = Date.parse(keys[0]); t <= Date.parse(keys.at(-1)); t += DAY) {
    const key = new Date(t).toISOString().slice(0, 10);
    out.push({ key, label: dayLabel(`${key}T06:00:00Z`), items: groups.get(key) || [] });
  }
  return out;
}

export function replyTimes(messages) {
  const out = [];
  for (const [conversation_id, list] of Map.groupBy(messages, (m) => m.conversation_id)) {
    list.forEach((m, i) => {
      const prev = list[i - 1];
      if (prev && m.kind === "suspect" && prev.kind !== "suspect") {
        out.push({ conversation_id, at: m.at, minutes: (ms(m.at) - ms(prev.at)) / 60_000 });
      }
    });
  }
  return out;
}

export function median(values) {
  if (!values.length) return null;
  const s = [...values].sort((a, b) => a - b);
  const mid = s.length >> 1;
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
}

export function duration(minutes) {
  if (minutes < 60) return `${Math.max(1, Math.round(minutes))} min`;
  if (minutes < 1440) return `${+(minutes / 60).toFixed(1)} h`;
  return `${+(minutes / 1440).toFixed(1)} days`;
}

/** Time scale that keeps order but evens out gaps (10 to 30 minutes each), so messages
 *  seconds apart don't overlap and chats days apart stay on one screen. */
export function compressedScale(times, from, to) {
  const ts = [...new Set(times.map(ms))].sort((a, b) => a - b);
  const at = new Map();
  let total = 0;
  ts.forEach((t, i) => {
    if (i) total += Math.min(Math.max(t - ts[i - 1], 10 * 60_000), 30 * 60_000);
    at.set(t, total);
  });
  return (time) => from + (total ? at.get(ms(time)) / total : 0.5) * (to - from);
}

export const ROLES = [["recruits", "Recruits"], ["collects", "Collects money"], ["threatens", "Threatens"]];

/** The role an account shows most often, or null when none stands out. */
export function mainRole(evidence) {
  const [first, second] = ROLES.map(([role]) => role).sort((a, b) => evidence[b].length - evidence[a].length);
  return evidence[first].length > evidence[second].length ? first : null;
}

/** The groups from /api/dashboard/roles, cut down to the chats and messages the filters show. */
export function rolesInView(gangs, data) {
  const chats = new Set(data.conversations.map((c) => c.conversation_id));
  const messages = new Set(data.messages.map((m) => m.message_id));
  return gangs.flatMap((gang) => {
    const accounts = gang.accounts.filter((m) => m.conversations.some((id) => chats.has(id))).map((m) => ({
      ...m, evidence: Object.fromEntries(ROLES.map(([role]) => [role, m.evidence[role].filter((e) => messages.has(e.message_id))])),
    }));
    return accounts.length ? [{ ...gang, accounts, outside: gang.accounts.length - accounts.length }] : [];
  });
}
