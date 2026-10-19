import { useEffect, useState } from "react";

export default function DebouncedSearch({ value, onChange, placeholder }: {
  value: string; onChange: (value: string) => void; placeholder: string;
}) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  useEffect(() => {
    if (draft === value) return;
    const timer = window.setTimeout(() => onChange(draft), 300);
    return () => window.clearTimeout(timer);
  }, [draft, value, onChange]);
  return <input type="search" value={draft} placeholder={placeholder}
    onChange={event => setDraft(event.target.value)}
    onKeyDown={event => { if (event.key === "Enter") onChange(draft); }} />;
}
