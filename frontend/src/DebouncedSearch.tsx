import { useEffect, useRef, useState } from "react";
import "./debouncedSearch.css";

export default function DebouncedSearch({ value, onChange, placeholder, label }: {
  value: string; onChange: (value: string) => void; placeholder: string; label?: string;
}) {
  const [draft, setDraft] = useState(value);
  const input = useRef<HTMLInputElement>(null);
  const pending = useRef<ReturnType<typeof window.setTimeout> | undefined>(undefined);
  useEffect(() => setDraft(value), [value]);
  useEffect(() => {
    if (draft === value) return;
    const timer = window.setTimeout(() => onChange(draft), 300);
    pending.current = timer;
    return () => window.clearTimeout(timer);
  }, [draft, value, onChange]);
  function clear() {
    window.clearTimeout(pending.current);
    setDraft("");
    onChange("");
    input.current?.focus();
  }
  return <span className="debounced-search"><input ref={input} aria-label={label || placeholder} type="search" value={draft} placeholder={placeholder}
    onChange={event => setDraft(event.target.value)}
    onKeyDown={event => { if (event.key === "Enter") onChange(draft); }} />
    {draft && <button className="search-clear" type="button" aria-label="Clear search" onClick={clear}><span aria-hidden="true">×</span></button>}
  </span>;
}
