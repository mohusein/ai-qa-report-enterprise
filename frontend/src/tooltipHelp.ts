// Shared help uses control labels, never entered values or call/transcript text.
const help: Record<string, string> = {
  overview: "See call quality, recent evaluation volume, and processing activity for the selected filters.",
  "call evaluations": "Find evaluated calls and open their saved grades, recordings, and transcript evidence.",
  "failed calls": "Inspect processing failures and retry eligible calls. A QA FAIL is a separate outcome.",
  "performance & insights": "Compare call quality, agents, teams, campaigns, and calibration results using the selected filters.",
  reports: "Inspect saved evaluation results and open the evidence supporting each call.",
  "transfer qa": "Review transfer outcomes, supporting recordings, and evidence needed for unresolved decisions.",
  "dialer intake": "Check recording discovery, connector health, and synchronization status.",
  settings: "Open operational controls and timestamp evidence regrading. Permissions still apply to each action.",
  "timestamp regrading": "Open timestamp evidence regrading to review job progress and control eligible regrade work.",
  "collapse sidebar": "Hide the expanded navigation labels to give the workspace more room.",
  "expand sidebar": "Show navigation labels and the available workspace pages.",
  "sign in": "Sign in using your existing QA account. This does not start processing calls.",
  username: "Enter your existing QA account username.",
  password: "Enter your QA account password. Your password is not included in tooltip help.",
  dialer: "Limit results to a supported dialer. Historical records from retired dialers remain stored.",
  campaign: "Narrow results to the selected campaign. Combine this with other filters to refine the results.",
  client: "Limit results to calls associated with the selected client.",
  team: "Limit results to calls associated with the selected agent team.",
  agent: "Limit results to the selected agent. Other active filters still apply.",
  "grade / status": "Filter saved call outcomes. REVIEW REQUIRED means evidence or routing still needs review.",
  "raw disposition": "Filter by the original disposition reported by the dialer.",
  "canonical disposition": "Filter by the application's normalized disposition.",
  "disposition resolution": "Filter by how the original disposition was resolved or left unresolved.",
  "date from": "Include calls on or after this date. The start date must not be later than the end date.",
  "date to": "Include calls on or before this date. The end date must not be earlier than the start date.",
  "lead id / phone": "Search records by lead ID or phone number. Combine the search with the other filters.",
  "search records by lead id or phone": "Search by lead ID or phone number, then open Call evaluations to inspect matching records.",
  "lead id": "Enter the lead ID to find its associated call records.",
  "call id, agent, or error": "Search only the failed calls loaded on this page. Use pagination to inspect other calls.",
  "reported problem": "Filter the loaded failed calls by the type of error reported. The technical details retain the original error.",
  "last regrade": "Filter the loaded calls by the status of their most recent regrade attempt.",
  "reset all filters": "Clear the shared call filters and restore their defaults.",
  "clear filters": "Clear this view's search and filter selections.",
  "show all calls on this page": "Remove page filters to show every call currently loaded; this does not change the queue.",
  "view all": "Open Call evaluations with the current search and filters.",
  "human review": "Show calls needing human review while preserving the other selected filters.",
  "needs human review": "Narrow Call evaluations to calls awaiting review while retaining the other active filters.",
  "review required": "Show calls awaiting a human decision or further evidence.",
  "regrade call": "Queue another grading attempt for this call. Processing uses the configured provider and may consume API credits.",
  "stop regrade": "Stop the selected job and cancel queued work. A call already processing may finish; saved grades are retained.",
  "mark ringing only": "Use only after listening and confirming there is no conversation. Record a non-gradable outcome with no score.",
  "sync now": "Request recording synchronization from the configured dialer. Check the resulting status before retrying.",
  "refresh status": "Read current processing and connection status without starting a new job.",
  "find eligible call": "Find a development call matching the selected length category and review its cost before approval.",
  "call category": "Choose the call-length category used to find a development candidate.",
  "approve and process": "Approve the selected development call and its displayed estimated transcription and grading cost.",
  "yes — pull and queue": "Approve this recording and the displayed cost, download it, and queue transcription and grading.",
  "no — skip this call": "Skip this candidate without downloading or grading it, then look for another eligible call.",
  "account balance · usd": "Enter a balance in US dollars to estimate processing capacity. This calculator does not charge or fund an account.",
  "find evaluation id": "Enter a saved evaluation ID to open its call evidence.",
  search: "Find records matching the fields in this search form. Populated fields narrow the results together.",
  "view criterion results": "Move to this evaluation's criterion results, points, explanations, and call recording.",
  "open saved evaluation / review": "Open the stored evaluation to inspect evidence or make an authorized review decision.",
  "revised overall score (%)": "Enter the revised overall score from 0 to 100 and supply a reason before saving.",
  "discard date edits": "Discard invalid or unfinished date edits and return to the last applied date range.",
  "view all dates": "Remove the current date restriction while retaining other selected filters.",
  "retry insights": "Reload dashboard insights for the selected filters; no grading job is started.",
  stop: "Stop taking new work for this job. A call already processing may finish.",
  "available to regrade": "The current count of calls eligible for a new regrade job; the server rechecks it when a job starts.",
  "how many to regrade": "Choose the entire eligible pool or enter a specific number of calls.",
  "number to regrade": "Use a whole number between one and the currently available eligible-call count.",
  "mark as pass": "Save a manual PASS decision with your review reason. The automated result remains in audit history.",
  "mark as fail": "Save a manual FAIL decision with your review reason. The automated result remains in audit history.",
  "save revised score": "Save the revised overall score and required explanation while preserving score change history.",
  "overall score": "Enter a revised overall score from 0 to 100. A manual score change does not repair failed AI processing.",
  "reason for score change": "Explain why the overall score should change. The explanation is retained with the score history.",
  "reviewer name or initials": "Identify who is making this review decision. Entered names are not independently verified.",
  "review reason": "Explain the evidence supporting your manual decision before saving it.",
  "reload current score": "Load the latest saved score and history before making another revision.",
  "go to score evaluation": "Move to the overall-score editor for this evaluation.",
  "open qa assistant": "Open the QA assistant with the current page and filters as context. Submitted questions may use API credits.",
  "close qa assistant": "Close the assistant panel and return to the workspace.",
  "close evaluation": "Close the evaluation drawer and return to the current results.",
  "minimize assistant": "Hide the assistant panel while keeping the conversation available to reopen.",
  "clear conversation": "Clear the current assistant conversation from this workspace. Saved call evaluations are unchanged.",
  "send message": "Send your question using the current page context. This may consume provider API credits.",
  "ask qa assistant": "Enter a question about the current evaluation or filtered QA results. Nothing is sent until you submit it.",
  "ask a question": "Ask about the current QA context. Responses may use provider API credits.",
  "quality & outcomes": "Review QA score trends, pass and review rates, disposition outcomes, and question-level scorecard results for the selected dates and filters.",
  people: "Compare evaluated-call volume by agent and team for the selected dates and filters. Counts show call volume, not an agent quality ranking.",
  "campaigns & clients": "Compare call volume across campaigns, clients, and dialers for the selected dates and filters.",
  "people & campaigns": "Compare evaluated-call volume by agent, team, campaign, client, and dialer for the selected filters. Expand a ranking to see every result.",
  calibrations: "Review evaluated-call counts and pass, partial, fail, and review-required results for each dialer and calibration program. The selected dates and filters apply.",
  activity: "See how evaluated-call volume changes over the selected dates.",
  "all dates": "Remove the date restriction while keeping the other active filters.",
  "evaluated calls": "Calls with saved evaluations matching the active filters. This is separate from recordings awaiting processing.",
  "pass rate": "The share of eligible evaluated results recorded as PASS for the active filters.",
  "review rate": "The share of evaluated calls that still require human review for the active filters.",
  "recordings found": "Recordings discovered by intake; discovery alone does not mean transcription or grading is complete.",
  "average audio duration": "Average measured recording length for calls in the selected results.",
  "ai token costs": "Recorded provider requests and token costs across the system, independent of the current call filters. Unknown costs are not zero.",
  "worker performance": "Reported transcription and grading activity from workers. These figures are independent of the current call filters.",
  "processing": "Queue records currently being processed across the system. This count is independent of dashboard call filters.",
  "downloaded": "Queue records marked downloaded, completed, or graded. A downloaded recording may still be waiting for transcription or grading.",
  "needs retry": "Queue records whose processing failed. This is a pipeline failure count, not the number of calls with a QA FAIL grade.",
  "stale": "Queue records reported as stale by the service. Inspect processing status before deciding whether recovery or a retry is needed.",
  daily: "Group the quality trend by calendar day for the selected dates.",
  weekly: "Group the quality trend by week for the selected dates.",
  monthly: "Group the quality trend by month for the selected dates.",
};

export function helpForLabel(label: string, kind = "button"): string {
  const key = label.replace(/[↻↗→←✦◉⌂✓ϟ]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
  if (help[key]) return help[key];
  if (/^open (evaluation|call|recording|record)|^review evaluation/.test(key)) return "Open this call's saved evaluation, recording, and transcript evidence for inspection.";
  if (/^refresh|^reload|^try again|^retry loading|^retry opening|^retry token/.test(key)) return "Reload the latest information for this view. This does not start a new grading job.";
  if (/^previous|previous page$/.test(key)) return "Show the previous page of results while preserving your filters.";
  if (/^next|next page$/.test(key)) return "Show the next page of results while preserving your filters.";
  if (/^first|first page$/.test(key)) return "Return to the first page of the current results.";
  if (/^last|last page$/.test(key)) return "Show the final page of the current results.";
  if (/^\d+ days$/.test(key)) return "Limit the date range to this recent period while keeping your other filters.";
  if (/^download|^export/.test(key)) return "Download the saved information in the indicated format for review outside this page.";
  if (/^close|^dismiss/.test(key) || key === "×") return "Close this panel without changing the saved evaluation.";
  if (/^clear|^remove/.test(key)) return "Remove this selection while preserving the other filters.";
  if (/^generate.*summary|^summari/.test(key)) return "Generate a new summary from the available call evidence. This may consume provider API credits.";
  if (/^identify.*speaker|^identify.*voice/.test(key)) return "Analyze voices in the recording to prepare speaker evidence for review.";
  if (/^show all|^expand/.test(key)) return "Expand this section to see the remaining results.";
  if (/^show less|^show top|^show first|^collapse/.test(key)) return "Collapse the expanded section to show a shorter view.";
  if (/^play|^listen|^\d+:\d+/.test(key)) return "Play the recording at the selected timestamp to inspect the quoted evidence.";
  if (kind === "summary") return "Expand or collapse the supporting details without changing saved data.";
  if (kind === "tab") return "Switch the information displayed in this panel while keeping the current filters.";
  if (kind === "date") return "Choose a calendar date within the valid range shown by this field.";
  if (kind === "search") return "Search the results using this field. Other active filters still apply.";
  if (kind === "select") return "Choose an option for this field. Any other selected filters still apply.";
  if (kind === "checkbox") return "Toggle this option; the label describes what will be included.";
  return "";
}

export function controlLabel(element: HTMLElement): string {
  const explicit = element.getAttribute("aria-label") || element.getAttribute("data-help-label");
  if (explicit) return explicit;
  const labelled = (element.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean)
    .map(id => element.ownerDocument.getElementById(id)?.textContent || "").join(" ").trim();
  if (labelled) return labelled;
  const field = element as HTMLInputElement;
  const label = field.labels?.[0] || element.closest("label");
  if (label) return Array.from(label.childNodes).filter(node => node.nodeType === 3 || (node instanceof HTMLElement && ["SPAN", "B", "STRONG"].includes(node.tagName)))
    .map(node => node.textContent || "").join(" ").trim();
  return element.textContent?.trim() || "";
}

export function tooltipText(element: HTMLElement): string {
  if (element.closest(".regrade-hint, [data-help='off']")) return "";
  const explicit = element.getAttribute("data-help");
  if (explicit) return explicit;
  const kind = element.getAttribute("role") === "tab" ? "tab" : element.tagName === "INPUT" ? (element as HTMLInputElement).type : element.tagName.toLowerCase();
  const label = controlLabel(element);
  const title = element.getAttribute("title");
  const text = title && title.trim() !== label.trim() ? (helpForLabel(title, "") || title) : helpForLabel(label, kind);
  return text && element.matches(":disabled") ? `${text} This control is currently unavailable; check the page status or required fields.` : text;
}
