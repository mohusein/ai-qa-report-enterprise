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
export default function TopFilters({ filters, setFilters, options, inline = false }: { inline?: boolean; filters: Filters; setFilters: (f: Filters) => void; options: FilterOptions }) {
  const set = (key: keyof Filters, value: string) => setFilters({ ...filters, [key]: value });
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
    {inline && <header className="evaluation-filter-heading"><div><h3>Filter calls</h3><p>Each selection applies immediately. Filters stay with you across pages.</p></div><button type="button" disabled={!active.length} onClick={() => setFilters(emptyFilters)}>Reset all filters</button></header>}
    <div className="filter-grid">
      {selects.map(([key, label, values]) => <label key={key}><span>{label}</span><select value={filters[key]} onChange={(e) => set(key, e.target.value)}><option value="all">All</option>{([...new Set([...values, ...(filters[key] !== "all" ? [filters[key]] : [])])]).map((value) => <option key={value} value={value}>{pretty(value)}</option>)}</select></label>)}
      <label className="filter-search"><span>Lead ID / phone</span><DebouncedSearch value={filters.q} placeholder="Search records" onChange={value => set("q", value)} /></label>
      <label><span>Date from</span><input type="date" value={inline && filters.date_from === emptyFilters.date_from ? "" : filters.date_from} onChange={(e) => set("date_from", e.target.value || emptyFilters.date_from)} /></label>
      <label><span>Date to</span><input type="date" value={inline && filters.date_to === emptyFilters.date_to ? "" : filters.date_to} onChange={(e) => set("date_to", e.target.value || emptyFilters.date_to)} /></label>
    </div>
    <div className="applied-filters"><b>Applied Filters</b>{active.length ? active.map(([key, value]) => <button key={key} onClick={() => set(key, emptyFilters[key])} aria-label={`Remove ${selects.find(([field]) => field === key)?.[1] || (key === "q" ? "Lead ID / phone" : key === "date_from" ? "Date from" : "Date to")} filter`}>{inline && `${selects.find(([field]) => field === key)?.[1] || (key === "q" ? "Search" : key === "date_from" ? "From" : "To")}: `}{pretty(value)} <span aria-hidden="true">×</span></button>) : <span>No filters applied</span>} {active.length > 1 && <button className="clear-filters" onClick={() => setFilters(emptyFilters)}>Clear all</button>}</div>
  </section>;
}
