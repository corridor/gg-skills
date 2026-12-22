import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import "@fontsource/instrument-serif/400.css";
import "@fontsource/instrument-serif/400-italic.css";
import "./styles/corridor-tokens.css";
import "./styles/paper.css";
import "./styles/app.css";
import "./styles/game.css";
import "./styles/rounds.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { startTheme } from "./theme";

// Paper (styles/paper.css), light or dark: the visitor's pick, else as their computer is set.
startTheme();

const root = document.getElementById("root");
if (!root) throw new Error("missing #root");
createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
