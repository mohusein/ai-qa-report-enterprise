import type { ComponentProps } from "react";
import EvaluationBrowser from "./EvaluationBrowser";
import "./reportsWorkspace.css";

type Props = ComponentProps<typeof EvaluationBrowser>;
export default function ReportsWorkspace(props: Props) {
  const ready = props.state === "ready";
  const statuses = props.items.map(call => call.final_result || call.overall_status || "PROCESSING");
  const counts = [
    ["Evaluations loaded", props.items.length],
    ["Pass", statuses.filter(status => status === "PASS").length],
    ["Fail", statuses.filter(status => status === "FAIL").length],
    ["Review required", statuses.filter(status => status === "REVIEW_REQUIRED").length],
  ] as const;
  const other = statuses.filter(status => !["PASS", "FAIL", "REVIEW_REQUIRED"].includes(status)).length;
  return <div className="reports-workspace">
    <section className="reports-summary" aria-labelledby="reports-summary-title" aria-busy={props.state === "loading"}>
      <header><div><span className="reports-kicker">SAVED EVALUATIONS</span><h3 id="reports-summary-title">Report snapshot</h3></div><span className="reports-scope">Loaded results only</span></header>
      <p>Counts summarize the loaded evaluations, not the entire database. {ready && props.items.length >= 100 ? "The first 100 matches are shown; narrow your filters for a more specific report." : "Your shared call filters determine which evaluations appear."}</p>
      <dl>{counts.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{ready ? value.toLocaleString() : "Unavailable"}</dd></div>)}</dl>
      <p className="reports-summary-note">{ready ? `${other.toLocaleString()} loaded evaluations have another status, including non-gradable or processing.` : "Counts will appear after results load successfully."} Open an evaluation to inspect its saved grade and evidence.</p>
    </section>
    <EvaluationBrowser {...props} />
  </div>;
}
