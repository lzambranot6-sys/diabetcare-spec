/* DiabetCare · comportamiento común de la interfaz (Fase 3).
   Sin dependencias. Todo es mejora progresiva: sin JS la app sigue funcionando. */
(function () {
  "use strict";

  function abrirMenu(abrir) {
    var body = document.body;
    var boton = document.querySelector("[data-abrir-menu]");
    body.classList.toggle("menu-abierto", abrir);
    if (boton) boton.setAttribute("aria-expanded", abrir ? "true" : "false");
    if (abrir) {
      var primero = document.querySelector("#menu-lateral .nav-item");
      if (primero) primero.focus();
    } else if (boton && document.activeElement && document.activeElement.closest("#menu-lateral")) {
      boton.focus();
    }
  }

  function etiquetaTema() {
    var claro = document.documentElement.getAttribute("data-theme") !== "dark";
    document.querySelectorAll("[data-theme-label]").forEach(function (el) {
      el.textContent = claro ? "Oscuro" : "Claro";
    });
  }

  var NUMERO = /^[\s$€]*[-+−]?\d[\d.,\s]*(%|\s?mg\/dL|\s?kg\/m²)?\s*$/;

  function alinearNumeros(tabla) {
    var filas = tabla.tBodies.length ? tabla.tBodies[0].rows : [];
    if (!filas.length) return;
    var ncols = filas[0].cells.length;
    for (var c = 0; c < ncols; c++) {
      var numericas = 0, total = 0;
      for (var f = 0; f < Math.min(filas.length, 20); f++) {
        var celda = filas[f].cells[c];
        if (!celda) continue;
        var t = celda.textContent.trim();
        if (!t || t === "—" || t === "-") continue;
        total++;
        if (NUMERO.test(t) && !/^\d{4}-\d{2}/.test(t)) numericas++;
      }
      if (total && numericas / total >= 0.8) {
        for (var g = 0; g < filas.length; g++) {
          if (filas[g].cells[c]) filas[g].cells[c].classList.add("num");
        }
        var cab = tabla.tHead && tabla.tHead.rows[0] && tabla.tHead.rows[0].cells[c];
        if (cab) cab.classList.add("num");
      }
    }
  }

  var MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
  var MARCA_TIEMPO = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:[+-]\d{2}:?\d{2}|Z)?)?$/;

  // Solo presentación: "2026-05-25 05:27:59.875212" -> "25 may 2026, 05:27".
  function fechasLegibles(tabla) {
    tabla.querySelectorAll("td").forEach(function (td) {
      if (td.children.length) return;
      var t = td.textContent.trim();
      var m = MARCA_TIEMPO.exec(t);
      if (!m) return;
      var txt = parseInt(m[3], 10) + " " + MESES[parseInt(m[2], 10) - 1] + " " + m[1];
      if (m[4] && !(m[4] === "00" && m[5] === "00")) txt += ", " + m[4] + ":" + m[5];
      td.textContent = txt;
      td.title = t;
      td.classList.add("nowrap");
    });
  }

  function prepararTablas() {
    document.querySelectorAll("main table").forEach(function (tabla) {
      if (tabla.closest(".no-auto")) return;
      fechasLegibles(tabla);
      alinearNumeros(tabla);
      var padre = tabla.parentElement;
      var conScroll = padre && (padre.classList.contains("table-wrapper") ||
        padre.classList.contains("tabla-scroll") || getComputedStyle(padre).overflowX === "auto");
      if (!conScroll) {
        var envoltura = document.createElement("div");
        envoltura.className = "tabla-scroll";
        padre.insertBefore(envoltura, tabla);
        envoltura.appendChild(tabla);
      }
    });
  }

  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-abrir-menu]")) { abrirMenu(true); return; }
    if (e.target.closest("[data-cerrar-menu]")) { abrirMenu(false); return; }
    var cerrar = e.target.closest("[data-cerrar-aviso]");
    if (cerrar) {
      var aviso = cerrar.closest(".flash");
      if (aviso) aviso.remove();
    }
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && document.body.classList.contains("menu-abierto")) abrirMenu(false);
  });

  window.addEventListener("dc-theme-change", etiquetaTema);

  function iniciar() {
    etiquetaTema();
    prepararTablas();
    // Los formularios que envían una acción muestran el botón como "en curso"
    // y evitan el doble envío accidental.
    document.querySelectorAll("form").forEach(function (form) {
      form.addEventListener("submit", function (ev) {
        var b = ev.submitter || form.querySelector("button[type=submit], input[type=submit]");
        if (!b || b.hasAttribute("data-sin-bloqueo")) return;
        setTimeout(function () {
          if (ev.defaultPrevented) return; // confirmación cancelada o validación propia
          b.setAttribute("aria-busy", "true");
          b.disabled = true;
          // Descargas o respuestas que no cambian de página: se reactiva solo.
          setTimeout(function () { b.disabled = false; b.removeAttribute("aria-busy"); }, 4000);
        }, 0);
      });
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar);
  else iniciar();
})();
