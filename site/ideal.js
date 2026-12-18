// Ideal lap and target maths for the dashboard. Pure functions, no DOM, so they can be tested with node.
(function (root) {
  const SECTORS = 3;
  const TOLERANCE_MS = 150; // sector times must add up to the lap time, else they are not trusted

  /** The three sector times of a lap, or null if the lap does not have usable ones. */
  function usableSectors(lap) {
    const s = lap && lap.sector_times_ms;
    if (!Array.isArray(s) || s.length !== SECTORS) return null;
    if (!s.every((v) => Number.isFinite(v) && v > 0)) return null;
    const sum = s.reduce((a, b) => a + b, 0);
    return Math.abs(sum - lap.lap_time_ms) <= TOLERANCE_MS ? s : null;
  }

  /**
   * The best time of each sector over all laps with usable sectors, and what that adds up to.
   * `bestLap` is the fastest of those laps; `lost` is what its sectors give away against the best ones.
   */
  function computeIdeal(laps) {
    const usable = laps.map((lap) => ({ lap, sectors: usableSectors(lap) })).filter((x) => x.sectors);
    if (!usable.length) return null;
    const best = [], from = [];
    for (let i = 0; i < SECTORS; i++) {
      const pick = usable.reduce((a, b) => (b.sectors[i] < a.sectors[i] ? b : a));
      best.push(pick.sectors[i]);
      from.push(pick.lap);
    }
    const fastest = usable.reduce((a, b) => (b.lap.lap_time_ms < a.lap.lap_time_ms ? b : a));
    const total = best.reduce((a, b) => a + b, 0);
    return {
      count: usable.length,
      best, from, total,
      bestLap: fastest.lap,
      inBestLap: fastest.sectors,
      lost: fastest.sectors.map((v, i) => v - best[i]),
      gainOverBestLap: fastest.lap.lap_time_ms - total,
    };
  }

  /** "1:50.250", "1:50", "1:50,25" -> milliseconds; anything else -> null. */
  function parseTime(text) {
    const m = /^\s*(\d{1,2}):([0-5]?\d)(?:[.,](\d{1,3}))?\s*$/.exec(String(text));
    if (!m) return null;
    const ms = Number((m[3] || "0").padEnd(3, "0"));
    const total = (Number(m[1]) * 60 + Number(m[2])) * 1000 + ms;
    return total > 0 ? total : null;
  }

  /** Sector targets for a lap target: the target is shared out in the proportions of the best sectors. */
  function splitTarget(targetMs, bestSectors) {
    const sum = bestSectors.reduce((a, b) => a + b, 0);
    const parts = bestSectors.map((v) => Math.round((targetMs * v) / sum));
    parts[parts.length - 1] = targetMs - parts.slice(0, -1).reduce((a, b) => a + b, 0);
    return parts;
  }

  const api = { usableSectors, computeIdeal, parseTime, splitTarget, TOLERANCE_MS };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Ideal = api;
})(typeof window !== "undefined" ? window : globalThis);
