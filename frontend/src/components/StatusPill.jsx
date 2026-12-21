// Engagement state badge, shared across pages.
const COLOURS = {
  active: "#15803d",
  paused: "#b45309",
  taken_over: "#3730a3",
  completed: "#b91c1c",
  terminated: "#b91c1c",
};

export default function StatusPill({ state }) {
  return (
    <span style={{ color: COLOURS[state] || "#64707d", fontWeight: 600 }}>
      {state.replace("_", " ")}
    </span>
  );
}
