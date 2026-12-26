/// <reference types="vite/client" />
// Author: FubukiHanasaki
import type { CSSProperties } from "react";
import sprite from "../../agent/pcc_agent/gui_assets/icons.svg?url";
const aliases: Record<string, string> = {
  home: "dashboard",
  nodes: "bare-metal-server",
  jobs: "task",
  models: "machine-learning-model",
  lock: "security",
  cpu: "chip",
  gpu: "chip",
  memory: "data--structured",
  plus: "add",
  arrow: "arrow--right",
  refresh: "renew",
  clock: "time",
  check: "checkmark",
};
export function Icon({
  name,
  size = 20,
  style,
}: {
  name: string;
  size?: number;
  style?: CSSProperties;
}) {
  return (
    <svg
      aria-hidden="true"
      className="ic"
      width={size}
      height={size}
      style={style}
      fill="currentColor"
    >
      <use href={sprite + "#" + (aliases[name] || name)} />
    </svg>
  );
}
export function Logo() {
  return (
    <div className="logo">
      <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true">
        <path fill="#78a9ff" d="m16 1 14 7-14 7L2 8Z" />
        <path fill="#4589ff" d="m2 12 14 7 14-7v5l-14 7-14-7Z" />
        <path fill="#a6c8ff" d="m2 21 14 7 14-7v4l-14 7-14-7Z" />
      </svg>
      <b>PCC</b>
      <span>Personal Compute Cloud</span>
    </div>
  );
}
