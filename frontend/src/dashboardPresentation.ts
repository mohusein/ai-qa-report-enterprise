import type { Dashboard, FilterOptions } from "./types";

// Presentation only: never change API totals, grades, records or operational controls.
const legacyDialers = new Set([
  "vicidial_red", "vicidial_green", "red vici (va)",
  "green vici (mortgage)", "red dialer", "green dialer",
]);
const legacyPrograms = new Set(["va", "magnolia"]);
const normalize = (value: string) => value.trim().toLowerCase();
const legacyCampaign = (value: string) => /(^|[_\s-])(va|magnolia)([_\s-]|$)/i.test(value);

export function dashboardPresentation(data: Dashboard): Dashboard {
  return {
    ...data,
    calibrations: data.calibrations.filter(item => !legacyDialers.has(normalize(item.dialer)) && !legacyPrograms.has(normalize(item.program))),
    by_dialer: data.by_dialer.filter(item => !legacyDialers.has(normalize(item.label))),
    by_calibration: data.by_calibration.filter(item => !legacyPrograms.has(normalize(item.label))),
    by_campaign: data.by_campaign.filter(item => !legacyCampaign(item.label)),
  };
}

export function filterPresentation(data: FilterOptions): FilterOptions {
  return {
    ...data,
    dialers: data.dialers.filter(value => !legacyDialers.has(normalize(value))),
    campaigns: data.campaigns.filter(value => !legacyCampaign(value) && normalize(value).replace(/[_\s]+/g, " ") !== "unknown campaign"),
  };
}
