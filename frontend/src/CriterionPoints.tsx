import "./criterionPoints.css";

type SavedCriterion = { status?: string; points?: unknown; points_earned?: unknown; points_available?: unknown };

export function criterionPointText(criterion: SavedCriterion): string {
  const status = (criterion.status || "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  const possible = criterion.points ?? criterion.points_available;
  const validWeight = typeof possible === "number" && Number.isFinite(possible) && possible >= 0;
  const available = `${possible} possible ${possible === 1 ? "point" : "points"}`;
  if (status === "not_applicable") return "Not applicable · excluded from score";
  if (status === "review_required") return validWeight ? `Pending review · ${available}` : "Pending review · points unavailable";
  if (!validWeight) return "Points unavailable";
  if (possible === 0) return "Not scored · 0-point criterion";
  if (!["pass", "partial", "fail"].includes(status)) return `Points pending · ${available}`;
  const earned = criterion.points_earned ?? (status === "pass" ? possible : status === "partial" ? possible / 2 : 0);
  if (typeof earned !== "number" || !Number.isFinite(earned) || earned < 0 || earned > possible) return "Points unavailable";
  return `${earned} / ${possible} points`;
}

export function criterionStatus(criterion: SavedCriterion): string {
  const status = (criterion.status || "UNAVAILABLE").toLowerCase();
  if (!["pass", "partial", "fail"].includes(status)) return criterion.status || "UNAVAILABLE";
  const possible = criterion.points ?? criterion.points_available;
  const earned = criterion.points_earned ?? (typeof possible === "number" ? possible * (status === "pass" ? 1 : status === "partial" ? .5 : 0) : undefined);
  if (typeof earned !== "number" || !Number.isFinite(earned) || typeof possible !== "number" || earned < 0 || earned > possible) return "REVIEW_REQUIRED";
  if ((status === "fail" && earned > 0) || (status === "pass" && earned === 0 && possible > 0)) return "REVIEW_REQUIRED";
  return earned > 0 || possible === 0 && status === "pass" ? "PASS" : "FAIL";
}

export default function CriterionPoints({ criterion }: { criterion: SavedCriterion }) {
  return <span className="criterion-points" title="Point contribution from this evaluation's saved calibration weight and criterion status.">{criterionPointText(criterion)}</span>;
}
