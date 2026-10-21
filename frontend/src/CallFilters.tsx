import { useEffect, useState } from "react";
import DebouncedSearch from "./DebouncedSearch";
import type { FilterOptions } from "./types";
import "./callFilters.css";

export type Filters = {
  dialer: string;
  campaign: string;
  client: string;
  team: string;
  agent: string;
  result: string;
  raw_disposition: string;
  canonical_disposition: string;
  disposition_resolution_status: string;
  date_from: string;
  date_to: string;
  q: string;
};

// only print the valid dialers
const VALID_DIALERS = [
  "vicidial_blue",
] as const;
export const DIALER_LABELS: Record<string, string> = {
  vicidial_blue: "Blue Vici (Debt)",
};

export const emptyFilters: Filters = {
  dialer: "all",
  campaign: "all",
  client: "all",
  team: "all",
  agent: "all",
  result: "all",
  raw_disposition: "all",
  canonical_disposition: "all",
  disposition_resolution_status: "all",
  date_from: "1969-01-01",
  date_to: "2100-01-01",
  q: "",
};
// The approved active UI currently supports Blue only. Apply this at request
// boundaries so "all" never includes retired sources; historical records stay stored.
export function normalizeQaFilters(filters: Filters): Filters {
  if (filters.dialer === "all" || VALID_DIALERS.some(value => value === filters.dialer)) return filters;
  return { ...filters, dialer: "all" };
}
export function activeQaFilters(filters: Filters): Filters {
  return { ...filters, dialer: VALID_DIALERS[0] };
}
export function initialFilters(now = new Date()): Filters {
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  return { ...emptyFilters, date_from: today, date_to: today };
}
export function validateDateRange(from: string, to: string): string {
  for (const value of [from, to].filter(Boolean)) {
    const date = new Date(`${value}T00:00:00Z`);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== value) return "Enter a valid calendar date.";
    if (value < emptyFilters.date_from || value > emptyFilters.date_to) return `Dates must be between ${emptyFilters.date_from} and ${emptyFilters.date_to}.`;
  }
  if (from && to && from > to) return "Date from must be on or before Date to.";
  return "";
}
export function ReviewQueueShortcut({ filters, setFilters }: { filters: Filters; setFilters: (filters: Filters) => void }) {
  const active = filters.result === "REVIEW_REQUIRED";
  return <div className="evaluation-review-shortcut">
    <button type="button" aria-pressed={active} onClick={() => setFilters({ ...filters, result: active ? "all" : "REVIEW_REQUIRED" })}>Needs human review</button>
    <p>{active ? "Showing review-required calls matching your filters. Select again to show all grades." : "Find calls needing a person’s judgment, then open an evaluation to inspect evidence and record a manual decision."}</p>
  </div>;
}
export default function TopFilters({ filters: providedFilters, setFilters, options, inline = false }: { inline?: boolean; filters: Filters; setFilters: (f: Filters) => void; options: FilterOptions }) {
  const filters = normalizeQaFilters(providedFilters);
  useEffect(() => {
    const normalized = normalizeQaFilters(providedFilters);
    if (normalized !== providedFilters) setFilters(normalized);
  }, [providedFilters, setFilters]);
  const initialDates = () => ({ date_from: filters.date_from === emptyFilters.date_from ? "" : filters.date_from, date_to: filters.date_to === emptyFilters.date_to ? "" : filters.date_to });
  const [dates, setDates] = useState(initialDates());
  const [dateError, setDateError] = useState("");
  const [badDates, setBadDates] = useState({ date_from: false, date_to: false });
  useEffect(() => { setDates(initialDates()); setDateError(""); setBadDates({ date_from: false, date_to: false }); }, [filters.date_from, filters.date_to]);
  const dateHintId = inline ? "evaluation-date-hint" : "dashboard-date-hint";
  const dateErrorId = inline ? "evaluation-date-error" : "dashboard-date-error";
  function setDate(key: "date_from" | "date_to", value: string, badInput = false) {
    const next = { ...dates, [key]: value };
    const nextBad = { ...badDates, [key]: badInput };
    const error = Object.values(nextBad).some(Boolean) ? "Enter a valid calendar date." : validateDateRange(next.date_from, next.date_to);
    setDates(next); setDateError(error); setBadDates(nextBad);
    if (!error) setFilters({ ...filters, date_from: next.date_from || emptyFilters.date_from, date_to: next.date_to || emptyFilters.date_to });
  }
  function reset() { setDates({ date_from: "", date_to: "" }); setDateError(""); setBadDates({ date_from: false, date_to: false }); setFilters(emptyFilters); }
  const set = (key: keyof Filters, value: string) => {
    if (key === "date_from" || key === "date_to") { const next = { date_from: filters.date_from, date_to: filters.date_to, [key]: value }; setDates({ date_from: next.date_from === emptyFilters.date_from ? "" : next.date_from, date_to: next.date_to === emptyFilters.date_to ? "" : next.date_to }); setDateError(""); setBadDates({ date_from: false, date_to: false }); }
    setFilters(normalizeQaFilters({ ...filters, [key]: value }));
  };
  const selects: Array<[keyof Filters, string, string[]]> = [
    ["dialer", "Dialer", [...VALID_DIALERS]], ["campaign", "Campaign", options.campaigns.filter(value => value.replaceAll("_", " ").trim().replace(/\s+/g, " ").toLowerCase() !== "16600 va")],
    ["agent", "Agent", options.agents], ["team", "Team", options.teams],
    ["result", "Grade / Status", options.results], ["client", "Client", options.clients],
    ["raw_disposition", "Raw disposition", options.raw_dispositions],
    ["canonical_disposition", "Canonical disposition", options.canonical_dispositions],
    ["disposition_resolution_status", "Disposition resolution", options.disposition_resolution_statuses],
  ];
  const active = Object.entries(filters).filter(([key, value]) => value !== emptyFilters[key as keyof Filters]) as Array<[keyof Filters, string]>;
  const pretty = (value: string) => DIALER_LABELS[value] || value.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return <section className={`filter-panel ${inline ? "evaluation-filters" : ""}`} aria-label={inline ? "Call evaluation filters" : "Dashboard filters"}>
    {inline && <header className="evaluation-filter-heading"><div><h3>Filter calls</h3><p>Each selection applies immediately. Filters stay with you across pages.</p></div><button type="button" disabled={!active.length && !dateError} onClick={reset}>Reset all filters</button></header>}
    <p className="supported-dialer-note">Active QA views use Blue Vici (Debt). Retired dialer records remain stored.</p>
    <div className="filter-grid">
      {selects.map(([key, label, values]) => <label key={key}><span>{label}</span><select value={filters[key]} onChange={(e) => set(key, e.target.value)}><option value="all">{key === "dialer" ? "All supported dialers" : "All"}</option>{([...new Set([...values, ...(filters[key] !== "all" ? [filters[key]] : [])])]).map((value) => <option key={value} value={value}>{pretty(value)}</option>)}</select></label>)}
      <label className="filter-search"><span>Lead ID / phone</span><DebouncedSearch label="Lead ID / phone" value={filters.q} placeholder="Search records" onChange={value => set("q", value)} /></label>
      <label><span>Date from</span><input type="date" min={emptyFilters.date_from} max={emptyFilters.date_to} value={dates.date_from} aria-invalid={!!dateError} aria-describedby={`${dateHintId}${dateError ? ` ${dateErrorId}` : ""}`} onChange={e => setDate("date_from", e.target.value, e.target.validity?.badInput)} /></label>
      <label><span>Date to</span><input type="date" min={emptyFilters.date_from} max={emptyFilters.date_to} value={dates.date_to} aria-invalid={!!dateError} aria-describedby={`${dateHintId}${dateError ? ` ${dateErrorId}` : ""}`} onChange={e => setDate("date_to", e.target.value, e.target.validity?.badInput)} /></label>
    </div>
    <p className="date-filter-hint" id={dateHintId}>Date range: {emptyFilters.date_from} to {emptyFilters.date_to}. Blank dates have no additional limit.</p>
    {dateError && <p className="date-filter-error" id={dateErrorId} role="alert">{dateError} Results still use the last valid date range. Correct the dates or <button type="button" onClick={() => { setDates(initialDates()); setDateError(""); setBadDates({ date_from: false, date_to: false }); }}>discard date edits</button>.</p>}
    <div className="applied-filters"><b>Applied Filters</b>{active.length ? active.map(([key, value]) => <button key={key} onClick={() => set(key, emptyFilters[key])} aria-label={`Remove ${selects.find(([field]) => field === key)?.[1] || (key === "q" ? "Lead ID / phone" : key === "date_from" ? "Date from" : "Date to")} filter`}>{inline && `${selects.find(([field]) => field === key)?.[1] || (key === "q" ? "Search" : key === "date_from" ? "From" : "To")}: `}{pretty(value)} <span aria-hidden="true">×</span></button>) : <span>No filters applied</span>} {active.length > 1 && <button className="clear-filters" onClick={reset}>Clear all</button>}</div>
  </section>;
}
