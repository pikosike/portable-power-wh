// 価格推移グラフのホバー表示（十字線＋ツールチップ）。キーボードの左右キーでも動かせる。
(() => {
  "use strict";
  const fmt = new Intl.NumberFormat("ja-JP");
  const WD = "日月火水木金土";

  const label = (iso) => {
    const [y, m, d] = iso.split("-").map(Number);
    const wd = WD[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
    return `${y}年${m}月${d}日（${wd}）`;
  };

  for (const fig of document.querySelectorAll("figure.chart")) {
    const tip = fig.querySelector(".chart-tip");
    const unit = fig.dataset.unit ?? "円";
    const charts = [...fig.querySelectorAll("svg[data-points]")].map((svg) => ({
      svg,
      pts: JSON.parse(svg.dataset.points || "[]"),
      vb: svg.viewBox.baseVal,
      xh: svg.querySelector(".xhair"),
      dot: svg.querySelector(".hover-dot"),
    }));
    let idx = -1;

    const visible = () => charts.find((c) => c.svg.getBoundingClientRect().width > 0 && c.pts.length);

    const hide = () => {
      idx = -1;
      tip.hidden = true;
      for (const c of charts) {
        c.xh.style.visibility = "hidden";
        c.dot.style.visibility = "hidden";
      }
    };

    const show = (c, i) => {
      idx = Math.max(0, Math.min(c.pts.length - 1, i));
      const [x, y, iso, v] = c.pts[idx];
      c.xh.setAttribute("x1", x);
      c.xh.setAttribute("x2", x);
      c.xh.style.visibility = "visible";
      c.dot.setAttribute("cx", x);
      c.dot.setAttribute("cy", y);
      c.dot.style.visibility = "visible";

      const value = document.createElement("strong");
      value.textContent = `${fmt.format(v)}${unit}`;
      const day = document.createElement("span");
      day.textContent = label(iso);
      tip.replaceChildren(value, day);
      tip.hidden = false;

      const box = c.svg.getBoundingClientRect();
      const figBox = fig.getBoundingClientRect();
      const scale = box.width / c.vb.width;
      const px = box.left - figBox.left + x * scale;
      const py = box.top - figBox.top + y * scale;
      const w = tip.offsetWidth;
      let left = px + 12;
      if (left + w > figBox.width) left = px - w - 12;
      tip.style.left = `${Math.max(0, left)}px`;
      tip.style.top = `${Math.max(0, py - tip.offsetHeight - 10)}px`;
    };

    const nearest = (c, clientX) => {
      const box = c.svg.getBoundingClientRect();
      const x = ((clientX - box.left) / box.width) * c.vb.width;
      let best = 0;
      for (let i = 1; i < c.pts.length; i++) {
        if (Math.abs(c.pts[i][0] - x) < Math.abs(c.pts[best][0] - x)) best = i;
      }
      return best;
    };

    for (const c of charts) {
      if (!c.pts.length) continue;
      c.svg.addEventListener("pointermove", (e) => show(c, nearest(c, e.clientX)));
      c.svg.addEventListener("pointerleave", hide);
    }

    fig.addEventListener("focus", () => {
      const c = visible();
      if (c) show(c, c.pts.length - 1);
    });
    fig.addEventListener("blur", hide);
    fig.addEventListener("keydown", (e) => {
      const c = visible();
      if (!c) return;
      const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (step) {
        e.preventDefault();
        show(c, (idx < 0 ? c.pts.length - 1 : idx) + step);
      } else if (e.key === "Home" || e.key === "End") {
        e.preventDefault();
        show(c, e.key === "Home" ? 0 : c.pts.length - 1);
      } else if (e.key === "Escape") {
        hide();
      }
    });
  }
})();
