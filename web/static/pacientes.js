/* Formulario de pacientes: rango de edad automático y alta de valores sin
   salir del formulario. El servidor vuelve a validar todo. */
(function () {
  var datos = document.getElementById('rangos-edad');
  var RANGOS = datos ? JSON.parse(datos.textContent) : [];   // [id, descripción, mín, máx]
  RANGOS.sort(function (a, b) { return a[2] - b[2]; });

  // Misma regla que el ETL: el primer rango cuyo máximo sea >= edad (17,5 → 18–35).
  function rangoPara(edad) {
    for (var i = 0; i < RANGOS.length; i++) if (edad <= RANGOS[i][3]) return RANGOS[i];
    return RANGOS[RANGOS.length - 1];
  }

  // Texto de la regla real (con decimales): «más de 17 y hasta 35 años».
  function limites(r) {
    var i = RANGOS.indexOf(r), fmt = function (n) { return String(n).replace('.', ','); };
    if (i === 0) return 'hasta ' + fmt(r[3]) + ' años';
    if (i === RANGOS.length - 1) return 'más de ' + fmt(RANGOS[i - 1][3]) + ' años';
    return 'más de ' + fmt(RANGOS[i - 1][3]) + ' y hasta ' + fmt(r[3]) + ' años';
  }

  function actualizarRango(input) {
    var destino = document.getElementById(input.getAttribute('data-rango-destino'));
    var txt = document.getElementById(input.getAttribute('data-rango-destino') + '-txt');
    var bruto = String(input.value).trim();
    if (bruto !== '' && !/^[0-9]{1,3}$/.test(bruto)) {
      if (destino) destino.value = '';
      if (txt) txt.textContent = 'Usa años enteros, sin decimales';
      input.setCustomValidity('La edad debe ser un número entero de años.');
      return;
    }
    input.setCustomValidity('');
    var v = parseFloat(bruto);
    if (!RANGOS.length || isNaN(v) || v < 0 || v > 130) {
      if (destino) destino.value = '';
      if (txt) txt.textContent = input.value === '' ? (input.dataset.conserva === '1' ? 'Sin cambios (se conserva la edad registrada)' : 'Se calcula al escribir la edad') : 'Edad no válida';
      return;
    }
    var r = rangoPara(v);
    if (destino) destino.value = r[0];
    if (txt) txt.textContent = r[1] + ' · ' + limites(r);
  }

  document.addEventListener('input', function (e) {
    if (e.target.hasAttribute && e.target.hasAttribute('data-rango-destino')) actualizarRango(e.target);
    if (e.target.id === 'p-anio') {
      var lista = Array.prototype.map.call(document.querySelectorAll('#anios-existentes option'), function (o) { return o.value; });
      var nota = document.getElementById('p-anio-nota');
      if (nota) nota.textContent = (!e.target.value || lista.indexOf(e.target.value) !== -1)
        ? 'Escribe el año. Si aún no está en la lista de años, se agregará al guardar.'
        : 'El año ' + e.target.value + ' aún no está en la lista: se agregará al guardar.';
    }
  });
  document.querySelectorAll('[data-rango-destino]').forEach(actualizarRango);

  // ── Agregar raza / ubicación sin perder lo escrito ──
  var modal = document.getElementById('modal-agregar-dim');
  if (!modal) return;
  var form = document.getElementById('form-agregar-dim');
  var input = document.getElementById('dim-valor');
  var error = form.querySelector('.form-error');
  var CONFIG = {
    raza: { titulo: 'Agregar origen étnico', etiqueta: 'Nuevo origen étnico', select: 'p-raza',
            ayuda: 'Escríbelo como debe guardarse en los datos. Si ya existe (aunque cambien mayúsculas o tildes), se usará el existente.' },
    ubicacion: { titulo: 'Agregar ubicación', etiqueta: 'Nueva ubicación', select: 'p-ubic',
                 ayuda: 'Nombre del lugar, p. ej. «Guayas». Si ya existe, se usará el existente.' }
  };
  var actual = null, origen = null;

  function cerrar() { modal.classList.remove('active'); if (origen) origen.focus(); }

  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-agregar-dim]');
    if (b) {
      actual = b.getAttribute('data-agregar-dim'); origen = b;
      var c = CONFIG[actual];
      document.getElementById('t-agregar-dim').textContent = c.titulo;
      document.getElementById('dim-etiqueta').textContent = c.etiqueta;
      document.getElementById('dim-ayuda').textContent = c.ayuda;
      input.value = ''; error.hidden = true;
      modal.classList.add('active');
      setTimeout(function () { input.focus(); }, 50);
    }
    if (e.target.closest('[data-cerrar-dim]')) cerrar();
  });
  modal.addEventListener('keydown', function (e) { if (e.key === 'Escape') cerrar(); });

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var valor = input.value.trim();
    if (valor.length < 2) { error.textContent = 'Escribe al menos 2 caracteres.'; error.hidden = false; input.focus(); return; }
    var boton = form.querySelector('[type=submit]');
    boton.disabled = true;
    var meta = document.querySelector('meta[name="csrf-token"]');
    function enviar(token) {
      return fetch('/dimensiones/' + actual + '/crear', {
        method: 'POST', credentials: 'same-origin', redirect: 'manual',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json',
                   'X-Requested-With': 'fetch', 'X-CSRFToken': token },
        body: JSON.stringify({ valor: valor })
      }).then(leer);
    }
    // Nunca se acepta una página HTML como respuesta: se explica qué pasó.
    function leer(r) {
      if (r.type === 'opaqueredirect' || r.redirected) {
        return { ok: false, codigo: 'sesion', mensaje: 'Tu sesión ya no es válida.' };
      }
      var tipo = r.headers.get('Content-Type') || '';
      if (tipo.indexOf('application/json') === -1) {
        return { ok: false, codigo: 'servidor', mensaje: 'El servidor respondió de forma inesperada (' + r.status + '). Tu formulario no se perdió.' };
      }
      return r.json();
    }
    enviar(meta ? meta.content : '').then(function (res) {
      if (!res.ok && res.codigo === 'csrf') {
        // Token caducado (p. ej. se volvió a iniciar sesión): se pide uno nuevo y se reintenta una vez.
        return fetch('/cuenta/token-csrf', { credentials: 'same-origin', redirect: 'manual',
                                            headers: { 'Accept': 'application/json', 'X-Requested-With': 'fetch' } })
          .then(leer).then(function (t) {
            if (!t.ok) return t;
            if (meta) meta.content = t.csrf;
            return enviar(t.csrf);
          });
      }
      return res;
    }).then(function (res) {
      boton.disabled = false;
      if (!res.ok) {
        error.replaceChildren(document.createTextNode(res.mensaje + ' '));
        if (res.codigo === 'sesion') {
          var a = document.createElement('a');
          a.href = '/login'; a.target = '_blank'; a.rel = 'noopener';
          a.textContent = 'Iniciar sesión en otra pestaña';
          error.append(a, document.createTextNode(' y después pulsa de nuevo «Agregar y seleccionar». Lo que escribiste sigue aquí.'));
        }
        error.hidden = false; input.focus(); return;
      }
      var sel = document.getElementById(CONFIG[actual].select);
      var opt = sel.querySelector('option[value="' + res.id + '"]');
      if (!opt) {
        opt = document.createElement('option');
        opt.value = res.id; opt.textContent = res.etiqueta; opt.title = 'Valor guardado: ' + res.valor;
        sel.appendChild(opt);
      }
      sel.value = String(res.id);
      sel.dispatchEvent(new Event('change', { bubbles: true }));
      var aviso = document.createElement('small');
      aviso.className = 'texto-suave aviso-dim'; aviso.setAttribute('role', 'status'); aviso.textContent = res.mensaje;
      var previo = sel.parentNode.parentNode.querySelector('.aviso-dim'); if (previo) previo.remove();
      sel.parentNode.parentNode.appendChild(aviso);
      modal.classList.remove('active');
      sel.focus();
    }).catch(function () {
      boton.disabled = false;
      error.textContent = 'No se pudo conectar. Tu formulario sigue intacto; inténtalo de nuevo.'; error.hidden = false;
    });
  });
})();
