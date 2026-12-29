// One line-icon set for the whole app (24px grid, inherits text colour).
const PATHS: Record<string, string> = {
  "Chat": "M4 5h16v11H9l-5 4z",
  "Research": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
  "Journal": "M6 3h12v18H6zM9 8h6M9 12h6",
  "Humanizer": "M4 20l4-1L19 8l-3-3L5 16zM14 7l3 3",
  "Code Copilot": "M9 7l-5 5 5 5M15 7l5 5-5 5",
  "Search everything": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16 16l4 4",
  "Repository Analysis": "M3 6h7l2 2h9v11H3z",
  "Prompts": "M13 3L5 13h6l-1 8 9-11h-6z",
  "Automations": "M12 4a8 8 0 1 0 8 8M20 4v5h-5",
  "Notes": "M5 4h14v11l-5 5H5zM14 20v-5h5",
  "Calendar": "M4 6h16v14H4zM4 10h16M8 3v5M16 3v5",
  "Convert": "M4 8h14l-4-4M20 16H6l4 4",
  "Settings": "M4 7h10M18 7h2M4 17h4M12 17h8M16 5v4M10 15v4",
  "clip": "M8 12l6-6a3 3 0 0 1 4 4l-8 8a5 5 0 0 1-7-7l8-8",
  "mic": "M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM6 11a6 6 0 0 0 12 0M12 17v4",
  "stop": "M7 7h10v10H7z",
  "incognito": "M3 12h18M6 12l2-7h8l2 7M7 14a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM17 14a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM10 17h4",
  "plus": "M12 5v14M5 12h14",
  "move": "M3 6h7l2 2h9v11H3zM9 13h6M13 11l2 2-2 2",
  "logout": "M14 4H5v16h9M10 12h10M17 9l3 3-3 3",
};

export default function Icon({ name }: { name: string }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor"
      strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name] ?? "M12 11v2"} />
    </svg>
  );
}
