// Engagement state badge, shared across pages. The symbol repeats what the colour says.
const STATES = {
  active: ["●", "var(--good)"], paused: ["❚❚", "var(--warn)"], taken_over: ["◆", "var(--suspect)"],
  completed: ["✓", "var(--muted)"], terminated: ["■", "var(--bad)"],
};

export default function StatusPill({ state }) {
  const [symbol, colour] = STATES[state] || ["○", "var(--muted)"];
  return (
    <span className="status"><i style={{ color: colour }} aria-hidden="true">{symbol}</i>{state[0].toUpperCase() + state.slice(1).replaceAll("_", " ")}</span>
  );
}
