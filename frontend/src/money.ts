/** Compact USD display; full-precision costs remain on the server. */
export function dollars(value: string | number | null | undefined, divisor = 1): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "Unavailable";
  const amount = Number(value) / divisor;
  if (amount > 0 && amount < 0.000000001) return "<$0.000000001";
  return `$${amount.toLocaleString("en-US", amount > 0 && amount < 1
    ? { maximumSignificantDigits: 3 }
    : { maximumFractionDigits: 2 })}`;
}
