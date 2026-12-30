const GROUPS: [string, string[], boolean?][] = [
  ["You", ["General", "Projects", "Memory", "Notifications"]],
  ["Assistant", ["Local Models", "Text-to-Speech", "Skills"]],
  ["Data", ["Brain", "Import"]],
  ["Connections", ["Discord", "Link", "Remote Access"]],
  ["Admin", ["System Center", "Users", "Backups", "Activity Log"], true],
  ["Eshu", ["Help", "About"]],
];

export default function SettingsNav({ tab, admin, onPick }: { tab: string; admin: boolean; onPick: (t: string) => void }) {
  // Remote access changes this computer's network settings, so it is admin only.
  const groups = GROUPS.filter(([, , adminOnly]) => admin || !adminOnly)
    .map(([name, items]) => [name, items.filter((t) => admin || t !== "Remote Access")] as const);
  return (
    <div className="settings-nav">
      <select value={tab} onChange={(e) => onPick(e.target.value)} aria-label="Settings section">
        {groups.map(([name, items]) => <optgroup key={name} label={name}>
          {items.map((t) => <option key={t}>{t}</option>)}
        </optgroup>)}
      </select>
      <div role="tablist" aria-label="Settings">
        {groups.map(([name, items]) => <div className="settings-group" key={name}>
          <span>{name}</span>
          {items.map((t) => <button key={t} role="tab" aria-selected={t === tab} className={t === tab ? "on" : ""} onClick={() => onPick(t)}>{t}</button>)}
        </div>)}
      </div>
    </div>
  );
}
