import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";

export type Theme = "light" | "dark";
const preference = "reconcile.appearance";
const system = window.matchMedia("(prefers-color-scheme: dark)");

function readPreference(): Theme | null {
  try {
    const value = localStorage.getItem(preference);
    if (value === "light" || value === "dark") return value;
  } catch {
    // Storage can be disabled in a private session.
  }
  return null;
}

export function useAppearance() {
  const [choice, setChoice] = useState(readPreference);
  const [dark, setDark] = useState(system.matches);
  const theme: Theme = choice ?? (dark ? "dark" : "light");
  useEffect(() => {
    const follow = () => setDark(system.matches);
    const sync = (event: StorageEvent) => {
      if (event.key === preference || event.key === null)
        setChoice(readPreference());
    };
    system.addEventListener("change", follow);
    window.addEventListener("storage", sync);
    return () => {
      system.removeEventListener("change", follow);
      window.removeEventListener("storage", sync);
    };
  }, []);
  function choose(next: Theme) {
    setChoice(next);
    try {
      localStorage.setItem(preference, next);
    } catch {
      // Continue with the session preference.
    }
  }
  const control = (
    <div role="group" aria-label="Appearance" className="switch">
      {(["light", "dark"] as const).map((mode) => {
        const name = mode === "light" ? "Light mode" : "Dark mode";
        return (
          <button
            key={mode}
            aria-pressed={theme === mode}
            title={name}
            aria-label={name}
            onClick={() => choose(mode)}
          >
            {mode === "light" ? <Sun /> : <Moon />}
          </button>
        );
      })}
    </div>
  );
  return { theme, control };
}
