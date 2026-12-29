import { useEffect, useState } from "react";

const MIN = 200, MAX = 520, KEY = "eshu-sidebar-width";
const clamp = (x: number) => Math.round(Math.max(MIN, Math.min(x, MAX, window.innerWidth / 2)));

/** Drag handle on the sidebar's edge. Sets --side on the app grid; desktop only (see styles.css). */
export default function Resizer() {
  const [width, setWidth] = useState<number | null>(() => {
    try { return Number(localStorage.getItem(KEY)) || null; } catch { return null; }
  });
  const [el, setEl] = useState<HTMLDivElement | null>(null);
  useEffect(() => {
    const app = el?.parentElement;
    if (width) app?.style.setProperty("--side", `${width}px`);
    else app?.style.removeProperty("--side");
    try {
      if (width) localStorage.setItem(KEY, String(width));
      else localStorage.removeItem(KEY);
    } catch { /* storage is off */ }
  }, [width, el]);

  const current = () => el?.parentElement?.querySelector("nav")?.getBoundingClientRect().width ?? 270;

  return (
    <div ref={setEl} className="resizer" role="separator" aria-orientation="vertical" aria-label="Sidebar width" tabIndex={0}
      aria-valuemin={MIN} aria-valuemax={MAX} aria-valuenow={width ?? 270} title="Drag to resize. Double-click to reset."
      onPointerDown={(e) => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); }}
      onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) setWidth(clamp(e.clientX)); }}
      onDoubleClick={() => setWidth(null)}
      onKeyDown={(e) => {
        const step = e.key === "ArrowLeft" ? -20 : e.key === "ArrowRight" ? 20 : 0;
        if (step) { e.preventDefault(); setWidth(clamp(current() + step)); }
      }} />
  );
}
