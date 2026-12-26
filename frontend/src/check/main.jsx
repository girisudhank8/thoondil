import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/anek-tamil/standard.css";
import "./check.css";
import Check from "./Check.jsx";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <Check />
  </StrictMode>,
);
