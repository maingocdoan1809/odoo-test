import { createRoot } from "react-dom/client";
import "@primer/primitives/dist/css/primitives.css";
import "@primer/primitives/dist/css/functional/themes/light.css";
import "@primer/primitives/dist/css/functional/themes/dark.css";
import { App } from "./app/App";
import "./styles/base.css";
import "./styles/mobile.css";

createRoot(document.getElementById("root")!).render(<App />);
