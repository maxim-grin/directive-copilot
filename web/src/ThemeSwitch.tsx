import { useState } from "react";
import { getTheme, setTheme, type Theme } from "./theme";

const OPTIONS: { value: Theme; label: string }[] = [
  { value: "auto", label: "Auto" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

export default function ThemeSwitch() {
  const [theme, set] = useState<Theme>(getTheme);
  return (
    <span role="radiogroup" aria-label="Theme" className="theme-switch">
      {OPTIONS.map((o) => (
        <label key={o.value}>
          <input
            type="radio"
            name="theme"
            value={o.value}
            checked={theme === o.value}
            onChange={() => {
              setTheme(o.value);
              set(o.value);
            }}
          />{" "}
          {o.label}
        </label>
      ))}
    </span>
  );
}
