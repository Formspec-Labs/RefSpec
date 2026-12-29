// Shared by the dictionary, overview and official list maps.
(() => {
  "use strict";
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");

  function reveal(element, block = "start") {
    element.scrollIntoView({ block, behavior: reduced.matches ? "instant" : "smooth" });
  }

  // Apply the final state synchronously under reduced motion. Also honor a
  // preference change during a transition, without leaving a map half moved.
  function animate(duration, update) {
    if (!duration || reduced.matches) {
      update(1);
      return;
    }
    const start = performance.now();
    let frame = requestAnimationFrame(tick);
    function tick(now) {
      const t = reduced.matches ? 1 : Math.min(1, Math.max(0, now - start) / duration);
      update(1 - (1 - t) ** 3);
      if (t < 1) frame = requestAnimationFrame(tick);
    }
    return () => cancelAnimationFrame(frame);
  }

  function move(map, target, draw, duration) {
    map.cancelMove?.();
    const from = map.view;
    map.cancelMove = animate(duration, progress => {
      map.view = {
        x: from.x + (target.x - from.x) * progress,
        y: from.y + (target.y - from.y) * progress,
        k: from.k + (target.k - from.k) * progress,
      };
      draw();
    });
  }

  function drawLabel(ctx, node, point, radius) {
    ctx.font = "12px Inter, system-ui, sans-serif";
    ctx.textBaseline = "middle";
    const x = point.x + radius + 5, width = ctx.measureText(node.label).width;
    ctx.fillStyle = "rgba(255,255,255,0.92)";
    ctx.fillRect(x - 3, point.y - 8, width + 6, 16);
    ctx.fillStyle = "#1c1917";
    ctx.fillText(node.label, x, point.y);
  }

  // Offer the same actions without requiring a precise hit on the canvas.
  // Build options only while browsing, never on a drawing or zoom frame.
  function picker(status, label, choices, open) {
    const details = document.createElement("details");
    details.className = "graph-picker";
    details.innerHTML = `<summary></summary>
      <form><select></select><button class="action" type="submit">Open</button></form>`;
    const summary = details.querySelector("summary");
    const form = details.querySelector("form");
    const select = form.querySelector("select");
    let items = [];
    select.setAttribute("aria-label", label);
    status.replaceWith(details);
    summary.append("Browse map ", status);
    details.addEventListener("toggle", () => {
      items = details.open ? choices() : [];
      select.replaceChildren(...items.map(item => new Option(item.label)));
      form.hidden = !items.length;
    });
    form.addEventListener("submit", event => {
      event.preventDefault();
      const item = items[select.selectedIndex];
      if (!item) return;
      details.open = false;
      summary.focus();
      open(item);
    });
    return details;
  }

  function plural(count, word) {
    if (count === 1) return word;
    return word === "entry" ? "entries" : `${word}s`;
  }

  // Keep muted nodes and links above 3:1 against the paper background.
  window.RefSpecGraph = { animate, move, reveal, drawLabel, picker, plural, mutedAlpha: 0.75 };
})();
