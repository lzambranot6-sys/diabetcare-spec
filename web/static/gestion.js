/* Formularios de Personal e Infraestructura (alta y edición en el mismo modal).
   El servidor vuelve a validar todo; esto solo hace la experiencia más clara. */
(function () {
  function modal(clave) { return document.getElementById('modal-' + clave); }
  function abrir(id) { document.getElementById(id).classList.add('active'); }
  window.abrirModal = window.abrirModal || abrir;
  window.cerrarModal = window.cerrarModal || function (id) { document.getElementById(id).classList.remove('active'); };

  function filtrarDepartamentos(form) {
    var clinica = form.querySelector('[name=id_clinica]');
    var dep = form.querySelector('select[data-filtra-por-clinica]');
    if (!clinica || !dep) return;
    var id = clinica.value;
    Array.prototype.forEach.call(dep.options, function (o) {
      if (!o.value) return;
      var ok = !id || o.getAttribute('data-clinica') === id;
      o.hidden = !ok; o.disabled = !ok;
    });
    if (dep.selectedOptions[0] && dep.selectedOptions[0].disabled) dep.value = '';
  }

  function filtrarClinicasPersona(form) {
    var persona = form.querySelector('[name=persona]');
    var clinica = form.querySelector('select[name=id_clinica]');
    if (!persona || !clinica) return;
    var opt = persona.selectedOptions[0];
    var permitidas = opt && opt.getAttribute('data-clinicas') ? opt.getAttribute('data-clinicas').split(',') : null;
    Array.prototype.forEach.call(clinica.options, function (o) {
      if (!o.value) return;
      var ok = !permitidas || permitidas.indexOf(o.value) !== -1;
      o.hidden = !ok; o.disabled = !ok;
    });
    if (clinica.selectedOptions[0] && clinica.selectedOptions[0].disabled) clinica.value = '';
    if (permitidas && permitidas.length === 1 && !clinica.value) clinica.value = permitidas[0];
  }

  function rellenar(form, valores) {
    Object.keys(valores || {}).forEach(function (k) {
      var el = form.elements[k];
      if (!el || k === 'csrf_token') return;
      var v = valores[k];
      if (el.type === 'checkbox') el.checked = v === true || v === '1' || v === 'on';
      else el.value = v === null || v === undefined ? '' : v;
    });
  }

  function preparar(clave, registro, previo) {
    var m = modal(clave); if (!m) return;
    var form = m.querySelector('form');
    form.reset();
    var err = form.querySelector('.form-error'); err.hidden = true; err.textContent = '';
    var titulo = m.querySelector('h3');
    var id = registro ? registro.id : (previo ? previo.id : null);
    form.action = id ? form.getAttribute('data-accion-editar').replace('__ID__', id) : form.getAttribute('data-accion-crear');
    titulo.textContent = titulo.getAttribute(id ? 'data-titulo-editar' : 'data-titulo-crear');
    var idh = form.querySelector('[name=id_horario]'); if (idh) idh.value = id || '';
    if (registro) rellenar(form, registro);
    if (previo) rellenar(form, previo.valores);
    filtrarClinicasPersona(form);
    filtrarDepartamentos(form);
    if (registro && registro.id_departamento) form.elements.id_departamento.value = registro.id_departamento;
    if (previo && previo.valores.id_departamento) form.elements.id_departamento.value = previo.valores.id_departamento;
    abrir('modal-' + clave);
    var primero = form.querySelector('input:not([type=hidden]),select,textarea');
    if (primero) setTimeout(function () { primero.focus(); }, 50);
  }

  document.addEventListener('click', function (e) {
    var a = e.target.closest('[data-abrir]');
    if (a) { e.preventDefault(); preparar(a.getAttribute('data-abrir'), null, null); return; }
    var ed = e.target.closest('[data-editar]');
    if (ed) { preparar(ed.getAttribute('data-editar'), JSON.parse(ed.getAttribute('data-registro')), null); }
  });

  document.addEventListener('change', function (e) {
    var form = e.target.closest('form.form-gestion'); if (!form) return;
    if (e.target.name === 'persona') filtrarClinicasPersona(form);
    if (e.target.name === 'id_clinica') filtrarDepartamentos(form);
  });

  // Horarios: explicar conflictos ANTES de guardar.
  document.addEventListener('submit', function (e) {
    var form = e.target;
    if (!form.matches('form[data-verificar]') || form.dataset.verificado === '1') return;
    e.preventDefault();
    var err = form.querySelector('.form-error');
    var datos = new FormData(form);
    fetch(form.getAttribute('data-verificar'), {
      method: 'POST', body: datos, credentials: 'same-origin',
      headers: { 'X-CSRFToken': datos.get('csrf_token') || '' }
    }).then(function (r) { return r.json(); }).then(function (res) {
      if (res.ok) { form.dataset.verificado = '1'; form.submit(); return; }
      err.replaceChildren();
      var t = document.createElement('strong'); t.textContent = 'No se puede guardar todavía:'; err.append(t);
      var ul = document.createElement('ul');
      (res.problemas || []).forEach(function (p) { var li = document.createElement('li'); li.textContent = p; ul.append(li); });
      err.append(ul); err.hidden = false;
      var btn = form.querySelector('[type=submit]'); if (btn) { btn.disabled = false; btn.removeAttribute('aria-busy'); }
    }).catch(function () { form.dataset.verificado = '1'; form.submit(); });
  }, true);

  // Búsqueda local en las tablas de la página (no consulta al servidor).
  document.addEventListener('input', function (e) {
    var sel = e.target.getAttribute && e.target.getAttribute('data-filtra');
    if (!sel) return;
    var q = e.target.value.trim().toLowerCase();
    document.querySelectorAll(sel).forEach(function (tr) {
      if (tr.querySelector('.vacio')) return;
      tr.hidden = q && tr.textContent.toLowerCase().indexOf(q) === -1;
      var d = tr.closest('details');
      if (q && d && !tr.hidden) d.open = true;
    });
  });

  // Reabrir el formulario con lo escrito si el servidor lo rechazó.
  document.addEventListener('DOMContentLoaded', function () {
    var previo = document.getElementById('form-previo');
    if (previo) {
      try { var p = JSON.parse(previo.textContent); if (p && p.entidad) preparar(p.entidad, null, p); } catch (x) { /* sin datos */ }
    }
    var hash = location.hash.replace('#', '');
    var sec = hash && document.getElementById(hash);
    if (sec && sec.tagName === 'DETAILS') sec.open = true;
  });
})();
