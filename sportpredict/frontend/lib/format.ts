/** "12 Nov 20:45" in the viewer's timezone, or "" for a missing date. */
export function formatKickoff(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return (
    d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }) +
    " " +
    d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })
  );
}

export function formatOdds(value: number | null | undefined): string {
  return value ? value.toFixed(2) : "—";
}
