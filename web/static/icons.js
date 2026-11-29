/** Inicializa iconos Lucide (outline) en toda la app. */
(function () {
  function init() {
    if (typeof lucide !== "undefined" && lucide.createIcons) {
      lucide.createIcons();
    }
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
  window.addEventListener("dc-theme-change", init);
  window.dcInitIcons = init;
})();
