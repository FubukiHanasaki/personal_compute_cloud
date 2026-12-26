// Author: FubukiHanasaki
import { Icon } from "./Icons";
import { useState } from "react";
const names = {
  primary: "主色",
  surface: "底色",
  accent: "强调色",
  soft: "柔和色",
  warm: "暖色",
  background: "背景",
  text: "文字基色",
};
const defaults = getComputedStyle(document.documentElement);
const colors = Object.fromEntries(
  Object.entries(names).map(([key, label]) => [
    key,
    [label, defaults.getPropertyValue(`--theme-${key}`).trim()],
  ]),
);
function read(): Record<string, string> {
  try {
    const value = JSON.parse(localStorage.getItem("pcc-theme") || "{}");
    return Object.fromEntries(
      Object.entries(value).filter(
        ([key, value]) =>
          Object.hasOwn(colors, key) &&
          typeof value === "string" &&
          /^#[0-9a-f]{6}$/i.test(value),
      ),
    ) as Record<string, string>;
  } catch {
    return {};
  }
}
export function applyTheme(values = read()) {
  const primary = values.primary || colors.primary[1];
  const channels = [1, 3, 5]
    .map((i) => parseInt(primary.slice(i, i + 2), 16) / 255)
    .map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  const light =
    channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722 > 0.179;
  document.documentElement.style.setProperty(
    "--on-primary",
    light ? "black" : "white",
  );
  document.documentElement.style.setProperty(
    "--link",
    light
      ? "color-mix(in srgb,var(--primary),black 50%)"
      : "color-mix(in srgb,var(--primary),black 15%)",
  );

  for (const key of Object.keys(colors)) {
    if (values[key])
      document.documentElement.style.setProperty(`--theme-${key}`, values[key]);
    else document.documentElement.style.removeProperty(`--theme-${key}`);
  }
}
applyTheme();
export function ThemePicker() {
  const [values, setValues] = useState(read);
  const update = (next: Record<string, string>) => {
    setValues(next);
    applyTheme(next);
    try {
      localStorage.setItem("pcc-theme", JSON.stringify(next));
    } catch {
      /* Private browser storage may be unavailable. */
    }
  };
  return (
    <details className="theme-picker">
      <summary>
        <Icon name="color-palette" />
        主题
      </summary>
      <div className="theme-popover">
        {Object.entries(colors).map(([key, [name, fallback]]) => (
          <label key={key}>
            {name}
            <input
              type="color"
              value={values[key] || fallback}
              onChange={(e) => update({ ...values, [key]: e.target.value })}
            />
          </label>
        ))}
        <button onClick={() => update({})}>恢复默认</button>
      </div>
    </details>
  );
}
