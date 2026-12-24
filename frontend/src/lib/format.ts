/** Public frontend formatting helpers (INR-first en-IN locale). */

export function formatINR(amount: number): string {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: Number.isInteger(amount) ? 0 : 2,
  }).format(amount);
}

export type PriceStateLabel = "live" | "cached" | "community_verified" | "unavailable";

export function describePriceState(state: PriceStateLabel): string {
  switch (state) {
    case "live":
      return "Live";
    case "cached":
      return "Cached";
    case "community_verified":
      return "Community Verified";
    case "unavailable":
      return "Unavailable";
  }
}
