// Display clean-up for telemetry series. Pure functions, no DOM, so they can be tested with node.
(function (root) {
  const MAX_GLITCH_MS = 250; // a "neutral" shorter than this between two gears is the shift, not a neutral

  /**
   * AC reports neutral for a sample or two while a gear is changing (mostly downshifts). Those points
   * are left out so the line holds the old gear until the new one arrives. A real neutral (a stop,
   * the pits, the grid) is much longer and is kept. Points are {t: elapsed ms, y: gear}; gear 0 is neutral.
   */
  function dropShiftNeutrals(points) {
    const out = [];
    let i = 0;
    while (i < points.length) {
      if (points[i].y !== 0 || out.length === 0 || out[out.length - 1].y === 0) { out.push(points[i]); i++; continue; }
      let j = i;
      while (j < points.length && points[j].y === 0) j++;
      const before = out[out.length - 1], after = points[j];
      const glitch = after !== undefined && after.y !== 0 && after.t - before.t <= MAX_GLITCH_MS;
      if (!glitch) out.push(...points.slice(i, j));
      i = j;
    }
    return out;
  }

  const api = { dropShiftNeutrals, MAX_GLITCH_MS };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Clean = api;
})(typeof window !== "undefined" ? window : globalThis);
