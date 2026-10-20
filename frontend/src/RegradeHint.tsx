import { useId, useState, type ReactNode } from "react";
import "./RegradeHint.css";

export default function RegradeHint({ label, text, children, metric = false, end = false, marker = true }: {
  label: string; text: string; children: ReactNode; metric?: boolean; end?: boolean; marker?: boolean;
}) {
  const id = useId();
  const [dismissed, setDismissed] = useState(false);
  return <div className={`regrade-hint${metric ? " regrade-hint--metric" : ""}${end ? " regrade-hint--end" : ""}`}
    role="group" tabIndex={0} aria-label={`${label} help`} aria-describedby={id}
    data-dismissed={dismissed} onMouseEnter={() => setDismissed(false)}
    onClickCapture={() => setDismissed(true)}
    onFocus={() => setDismissed(false)} onKeyDown={(event) => {
      if (event.key === "Escape") { setDismissed(true); event.stopPropagation(); }
    }}>
    {children}
    {marker && <span className="regrade-hint-marker" aria-hidden="true">?</span>}
    <span className="regrade-hint-popup" role="tooltip" id={id}>{text}</span>
  </div>;
}
