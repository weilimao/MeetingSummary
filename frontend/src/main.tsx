import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles/tokens.css";
import "./styles/global.css";
import "./styles/panels.css";
import "./styles/settings.css";
import "./styles/quickAnswer.css";
import "./styles/quickAnswerFloating.css";
import "./styles/markdown.css";
import "./styles/about.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
