import { BrowserRouter } from "react-router-dom";
import { ErrorBoundary } from "./ErrorBoundary";
import { AppRoutes } from "./routes";
import { ColorModeProvider } from "./theme";

export function App() {
  return (
    <ErrorBoundary>
      <ColorModeProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </ColorModeProvider>
    </ErrorBoundary>
  );
}
