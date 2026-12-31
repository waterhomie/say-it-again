import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "./styles/tokens.css";
import "./styles/app.css";
import "./styles/compact.css";
import "./styles/desktop.css";
import "./styles/coach.css";
import "./styles/motion.css";
import "./styles/conversation.css";
import "./styles/home.css";
import "./styles/studio.css";
import "./styles/recap.css";
import "./styles/panels.css";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
