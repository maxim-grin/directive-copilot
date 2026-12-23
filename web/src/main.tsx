import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import App from "./App";
import "./styles.css";
import { AuthProvider } from "./auth";
import { AskProvider } from "./AskState";

const container = document.getElementById("root");
if (!container) throw new Error("index.html has no #root element");

createRoot(container).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <AskProvider>
          <App />
        </AskProvider>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
);
