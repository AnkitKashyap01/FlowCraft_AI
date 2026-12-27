import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

const icons = {
  flow: "M5 7h5m4 0h5M7 7v10h12M3 4h4v6H3zM10 4h4v6h-4zM19 4h3v6h-3zM19 14h3v6h-3z",
  grid: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
  clock: "M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
  key: "M14 15a5 5 0 1 1 4 2H9l-3 3H3v-3l5-5",
  check: "m5 12 4 4L19 6",
  layers: "m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5m-18 4 9 5 9-5",
  settings: "M4 7h16M4 17h16M8 4v6m8 4v6",
  plus: "M12 5v14M5 12h14",
  arrow: "m10 5-7 7 7 7m-7-7h18",
  chevron: "m9 6 6 6-6 6",
  search: "M16 16l4 4m-2-9a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z",
  panel: "M3 5h18v14H3zM9 5v14",
  play: "m8 5 12 7-12 7V5Z",
  bolt: "m13 2-8 12h7l-1 8 8-12h-7l1-8Z",
  spark: "M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5L12 3Z",
  close: "m6 6 12 12M18 6 6 18",
  dots: "M5 12h.01M12 12h.01M19 12h.01",
  sun: "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19m0-14-1.5 1.5m-11 11L5 19m11-7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  logout: "M12 4H4v16h8m3-12 4 4-4 4m-7-4h11",
  code: "m8 6-6 6 6 6m8-12 6 6-6 6M14 4l-4 16",
  help: "M9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2m0 3h.01m9-5a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
} as const;

export type IconName = keyof typeof icons;

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth={name === "dots" ? 3 : 1.65} strokeLinecap="round" strokeLinejoin="round">
    <path d={icons[name]} />
  </svg>;
}

export type Theme = "system" | "light" | "dark";

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => {
    const value = localStorage.getItem("flowcraft.theme");
    return value === "light" || value === "dark" ? value : "system";
  });
  useEffect(() => {
    const system = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => {
      document.documentElement.dataset.theme = theme === "system" ? (system.matches ? "dark" : "light") : theme;
    };
    apply();
    localStorage.setItem("flowcraft.theme", theme);
    system.addEventListener("change", apply);
    return () => system.removeEventListener("change", apply);
  }, [theme]);
  return { theme, setTheme };
}

export function Dialog({ title, children, onClose, className = "" }: {
  title: string; children: ReactNode; onClose: () => void; className?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const previous = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus();
    };
  }, []);
  return <dialog ref={ref} aria-label={title} className={`dialog ${className}`} onCancel={(event) => {
    event.preventDefault();
    onClose();
  }}>
    <header className="dialog-head"><h2>{title}</h2>
      <button type="button" className="icon-button text-button" aria-label="Close dialog" onClick={onClose}>
        <Icon name="close" />
      </button>
    </header>
    {children}
  </dialog>;
}
