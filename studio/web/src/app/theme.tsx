import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { BaseStyles, ThemeProvider } from "@primer/react";

export type ColorMode = "light" | "dark";

const STORAGE_KEY = "oqa-studio-color-mode";

const ColorModeContext = createContext<{
  mode: ColorMode;
  toggle: () => void;
  setMode: (mode: ColorMode) => void;
}>({
  mode: "light",
  toggle: () => {},
  setMode: () => {},
});

function readInitialMode(): ColorMode {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved === "dark" || saved === "light") return saved;
  } catch {
    // Ignore storage access errors in restricted environments.
  }
  return "light";
}

export function ColorModeProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<ColorMode>(readInitialMode);

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.colorMode = mode;
    root.dataset.lightTheme = "light";
    root.dataset.darkTheme = "dark";
    try {
      window.localStorage.setItem(STORAGE_KEY, mode);
    } catch {
      // Ignore storage access errors.
    }
  }, [mode]);

  const toggle = () => setMode((m) => (m === "light" ? "dark" : "light"));

  return (
    <ColorModeContext.Provider value={{ mode, toggle, setMode }}>
      <ThemeProvider
        colorMode={mode === "dark" ? "night" : "day"}
        dayScheme="light"
        nightScheme="dark"
      >
        <BaseStyles>{children}</BaseStyles>
      </ThemeProvider>
    </ColorModeContext.Provider>
  );
}

export function useColorMode() {
  return useContext(ColorModeContext);
}
