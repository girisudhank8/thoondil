import { useEffect, useState } from "react";
import { getTranscript, listConversations } from "../api/client.js";

// Read-only view. Approving drafts stays in the Module 2 officer console
// (served by the backend at http://127.0.0.1:8765).
export default function Conversations() {
  const [conversations, setConversations] = useState([]);
  const [selected, setSelected] = useState(null);
  const [transcript, setTranscript] = useState([]);

  useEffect(() => {
    listConversations().then(setConversations).catch(() => setConversations([]));
  }, []);

  useEffect(() => {
    if (selected) getTranscript(selected).then(setTranscript).catch(() => setTranscript([]));
  }, [selected]);

  return (
    <section style={{ display: "flex", gap: "2rem" }}>
      <ul>
        {conversations.map((c) => (
          <li key={c.conversation_id}>
            <button type="button" onClick={() => setSelected(c.conversation_id)}>
              {c.conversation_id}
            </button>
          </li>
        ))}
      </ul>
      <ol>
        {transcript.map((item) => (
          <li key={item.message_id}>
            <strong>{item.kind}</strong>: {item.text}
          </li>
        ))}
      </ol>
    </section>
  );
}
