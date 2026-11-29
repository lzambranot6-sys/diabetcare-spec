(function () {
  var KEY = "dc-theme";

  function current() {
    var t = document.documentElement.getAttribute("data-theme");
    return t === "light" ? "light" : "dark";
  }

  function apply(theme) {
    var next = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try {
      localStorage.setItem(KEY, next);
    } catch (e) {}
    document.querySelectorAll("[data-theme-label]").forEach(function (el) {
      el.textContent = next === "light" ? "Oscuro" : "Claro";
    });
  }

  function boot() {
    var saved = null;
    try {
      saved = localStorage.getItem(KEY);
    } catch (e) {}
    apply(saved === "dark" ? "dark" : "light");
  }

  window.toggleDiabetCareTheme = function () {
    apply(current() === "light" ? "dark" : "light");
    try {
      window.dispatchEvent(new CustomEvent("dc-theme-change", { detail: { theme: current() } }));
    } catch (e) {}
  };

  /** Colores de Chart.js según el tema activo */
  window.dcChartTheme = function () {
    var s = getComputedStyle(document.documentElement);
    var pick = function (name, fallback) {
      var v = (s.getPropertyValue(name) || "").trim();
      return v || fallback;
    };
    var isLight = current() === "light";
    return {
      label: pick("--chart-label", isLight ? "#334155" : "#e2e8f0"),
      muted: pick("--color-text-muted", isLight ? "#64748b" : "#94a3b8"),
      grid: pick("--chart-grid", isLight ? "#e2e8f0" : "#334155"),
      primary: pick("--color-primary", isLight ? "#059669" : "#10b981"),
      primaryDim: isLight ? "rgba(5, 150, 105, 0.55)" : "rgba(16, 185, 129, 0.5)",
      series2: pick("--chart-series-2", isLight ? "rgba(100, 116, 139, 0.55)" : "rgba(148, 163, 184, 0.7)"),
      series3: pick("--chart-series-3", isLight ? "rgba(148, 163, 184, 0.5)" : "rgba(100, 116, 139, 0.65)"),
      series4: pick("--chart-series-4", isLight ? "rgba(203, 213, 225, 0.85)" : "rgba(71, 85, 105, 0.6)"),
      doughnutBorder: isLight ? "#ffffff" : "#1e293b",
      surface: pick("--color-surface", isLight ? "#fff" : "#1e293b"),
    };
  };

  boot();
})();
