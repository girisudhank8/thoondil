import assert from "node:assert/strict";
import { test } from "node:test";
import { applyFilters, byDay, compressedScale, replyTimes, said, sharedValues, mainRole, rolesInView } from "./derive.js";
import { wrap } from "./poster.js";

const msg = (conversation_id, kind, at) => ({ conversation_id, kind, at });
const ind = (conversation_id, type, value_norm, slot) => ({ conversation_id, type, value_norm, slot, at: "2026-12-20T10:00:00Z" });

test("a value counts as shared only across different accounts, and never for names", () => {
  const shared = sharedValues([
    ind("a", "upi_id", "x@y", "payment_identifier"), ind("b", "upi_id", "x@y", "payment_identifier"),
    ind("a", "phone", "98", "alternate_contact"), ind("a", "phone", "98", "alternate_contact"),
    ind("a", "person_name", "suresh", "operator_names"), ind("b", "person_name", "suresh", "operator_names"),
  ], []);
  assert.deepEqual([...shared.keys()], ["upi_id|x@y"]);
});

test("a value whose matches were all rejected is no longer shared", () => {
  const inds = [ind("a", "upi_id", "x@y", "payment_identifier"), ind("b", "upi_id", "x@y", "payment_identifier")];
  const hit = (decision) => ({ decision, shared: [{ type: "upi_id", value: "x@y" }] });
  assert.equal(sharedValues(inds, [hit("rejected")]).size, 0);
  assert.equal(sharedValues(inds, [hit("rejected"), hit("pending")]).size, 1);
});

test("days follow Indian time and quiet days are kept as zero", () => {
  const days = byDay([{ at: "2026-12-20T20:00:00Z" }, { at: "2026-12-23T05:00:00Z" }]);
  assert.deepEqual(days.map((d) => [d.key, d.items.length]),
    [["2026-12-21", 1], ["2026-12-22", 0], ["2026-12-23", 1]]);
});

test("reply time runs from our last message to the suspect's next one", () => {
  const times = replyTimes([
    msg("a", "suspect", "2026-12-20T10:00:00Z"), msg("a", "ai", "2026-12-20T10:05:00Z"),
    msg("a", "suspect", "2026-12-20T10:08:00Z"), msg("a", "suspect", "2026-12-20T10:20:00Z"),
  ]);
  assert.deepEqual(times.map((t) => t.minutes), [3]);
});

test("the compressed scale keeps order and shortens quiet gaps", () => {
  const scale = compressedScale(["2026-12-20T10:00:00Z", "2026-12-20T10:10:00Z", "2026-12-22T10:10:00Z"], 0, 100);
  const [a, b, c] = ["2026-12-20T10:00:00Z", "2026-12-20T10:10:00Z", "2026-12-22T10:10:00Z"].map(scale);
  assert.equal(a, 0); assert.equal(c, 100);
  assert.ok(b > 10 && b < 50);
});

test("filters scope conversations, messages and matches together", () => {
  const data = {
    generated_at: "2026-12-25T10:00:00Z", engagements: [],
    conversations: [
      { conversation_id: "a", case_ref: "1", platform: "telegram" },
      { conversation_id: "b", case_ref: "2", platform: "website" }],
    messages: [msg("a", "suspect", "2026-12-25T09:00:00Z"), msg("a", "ai", "2026-12-01T09:00:00Z"), msg("b", "ai", "2026-12-25T09:00:00Z")],
    indicators: [], drafts: [],
    matches: [{ a: { conversation_id: "a" }, b: { conversation_id: "b" }, decision: "pending", shared: [] }],
  };
  const out = applyFilters(data, { caseRef: "1", platform: "", days: 7 });
  assert.deepEqual(out.conversations.map((c) => c.conversation_id), ["a"]);
  assert.equal(out.messages.length, 1);
  assert.equal(out.matches.length, 1, "a match touching the case stays visible");
});

test("a filter never hides that an identifier is shared with an account outside it", () => {
  const conversations = [{ conversation_id: "a", account: "A", platform: "telegram" }, { conversation_id: "b", account: "B", platform: "website" }];
  const data = {
    generated_at: "2026-12-25T10:00:00Z", conversations, messages: [], drafts: [], matches: [],
    indicators: [ind("a", "upi_id", "x@y", "payment_identifier"), ind("b", "upi_id", "x@y", "payment_identifier"),
      ind("a", "phone", "98", "alternate_contact")],
  };
  const out = applyFilters(data, { caseRef: "", platform: "website", days: 0 });
  assert.deepEqual([...out.shared.get("upi_id|x@y").conversations], ["a", "b"]);
  assert.equal(out.names.get("a"), "A");
});

test("a QR code is not counted next to the payment ID inside it", () => {
  const code = "upi://pay?pa=x@y";
  const shared = sharedValues(["a", "b"].flatMap((c) => [
    ind(c, "qr_payload", code, "payment_identifier"), ind(c, "upi_id", "x@y", "payment_identifier")]), []);
  assert.deepEqual([...shared.keys()], ["upi_id|x@y"]);
});

test("a message without text says what was sent", () => {
  assert.equal(said({ text: "", attached: ["Photo"] }), "Photo");
  assert.equal(said({ text: "Scan this", attached: ["Photo"] }), "Scan this (Photo)");
  assert.equal(said({ text: "Hello" }), "Hello");
});

test("poster text wraps at words, and a word wider than the poster keeps its own row", () => {
  const fits = (s) => s.length <= 10;
  assert.deepEqual(wrap("Never pay to  get a job", fits), ["Never pay", "to get a", "job"]);
  assert.deepEqual(wrap("a verylongwordindeed b", fits), ["a", "verylongwordindeed", "b"]);
  assert.deepEqual(wrap("", fits), []);
});

const said1 = (conversation_id, at = "2026-12-25T10:00:00Z") => ({ message_id: at + conversation_id, conversation_id, at, quote: "q" });
const member = (key, conversations, evidence) => ({ key, account: key, platform: "telegram", conversations,
  evidence: { recruits: [], collects: [], threatens: [], ...evidence } });

test("the main role is the one with the most messages, and a tie has none", () => {
  assert.equal(mainRole({ recruits: [1, 2], collects: [1], threatens: [] }), "recruits");
  assert.equal(mainRole({ recruits: [1], collects: [1], threatens: [] }), null);
  assert.equal(mainRole({ recruits: [], collects: [], threatens: [] }), null);
});

test("roles follow the filters, and say how many accounts are outside them", () => {
  const gangs = [{ simulated: true, links: [{ a: "A", b: "B", why: "w" }], accounts: [
    member("A", ["a"], { recruits: [said1("a"), said1("a", "2026-12-01T10:00:00Z")] }), member("B", ["b"], { collects: [said1("b")] })] },
  { simulated: true, links: [], accounts: [member("C", ["c"], {})] }];
  const data = { conversations: [{ conversation_id: "a" }], messages: [{ message_id: "2026-12-25T10:00:00Za" }] };
  const [gang, ...rest] = rolesInView(gangs, data);
  assert.deepEqual(rest, []);
  assert.deepEqual([gang.accounts.length, gang.outside, gang.links.length], [1, 1, 1]);
  assert.equal(gang.accounts[0].evidence.recruits.length, 1);
});
