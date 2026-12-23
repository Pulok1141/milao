import "@fontsource-variable/anek-bangla/standard.css";
import { createRoot } from "react-dom/client";
import { App } from "./App.tsx";
import { start } from "./i18n/index.ts";
import "./styles.css";

start();
createRoot(document.getElementById("root")!).render(<App />);
