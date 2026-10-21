import "./criterionPoints.css";

type SavedCriterion = { status?: string; points?: unknown };

export function criterionPointText(criterion: SavedCriterion): string {
  const status = (criterion.status || "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  const possible = criterion.points;
  const validWeight = typeof possible === "number" && Number.isFinite(possible) && possible >= 0;
  const available = `${possible} possible ${possible === 1 ? "point" : "points"}`;
  if (status === "not_applicable") return "Not applicable · excluded from score";
  if (status === "review_required") return validWeight ? `Pending review · ${available}` : "Pending review · points unavailable";
  if (!validWeight) return "Points unavailable";
  if (possible === 0) return "Not scored · 0-point criterion";
  if (!["pass", "partial", "fail"].includes(status)) return `Points pending · ${available}`;
  const earned = status === "pass" ? possible : status === "partial" ? possible / 2 : 0;
  return `${earned} / ${possible} points`;
}

export default function CriterionPoints({ criterion }: { criterion: SavedCriterion }) {
  return <span className="criterion-points" title="Point contribution from this evaluation's saved calibration weight and criterion status.">{criterionPointText(criterion)}</span>;
}
