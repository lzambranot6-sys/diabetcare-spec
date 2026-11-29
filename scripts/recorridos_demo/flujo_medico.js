async page => {
  const B = 'http://127.0.0.1:5000';
  const R = [];
  const ok = (paso, cond, det) => R.push([cond ? 'OK' : 'FALLA', paso, det || '']);
  const filas = async () => page.$$eval('table tbody tr', t => t.map(r => r.innerText.replace(/\s+/g, ' ').trim()));
  const flash = async () => page.$$eval('.flash', f => f.map(x => x.textContent.trim()).join(' / '));

  await page.goto(B + '/');
  const c = await page.content();
  ok('Dashboard médico: vista de su clínica', c.includes('Vista de tu clínica') && !c.includes('no están disponibles'));
  const total = await page.$eval('.metric-value', e => e.textContent.trim()).catch(() => '');
  ok('Dashboard médico: total acotado (≠ 3.000.009)', total && total !== '3.000.009', total);

  await page.goto(B + '/pacientes');
  const tp = (await page.content()).match(/Total: ([\d.,]+) pacientes/);
  ok('Pacientes del médico acotados a su clínica', tp && tp[1] !== '3,000,009' && tp[1] !== '3.000.009', tp ? tp[1] : '');

  await page.goto(B + '/citas');
  ok('Citas del médico cargan', (await page.title()).length > 0 && !(await page.content()).includes('Internal Server Error'), `${(await filas()).length} filas`);

  // Recetas: buscar paciente de su clínica, abrirlo y emitir receta
  await page.goto(B + '/recetas?q=PAC-0000');
  const enlaces = await page.$$eval('a[href*="/recetas?"][href*="id_paciente="]', a => a.map(x => x.getAttribute('href')));
  ok('Recetas: búsqueda devuelve pacientes', enlaces.length > 0, `${enlaces.length} pacientes`);
  if (enlaces.length) {
    await page.goto(B + enlaces[0]);
    const meds = await page.$$eval('select[name=id_medicamento] option', o => o.filter(x => x.value).map(x => x.value));
    ok('Recetas: catálogo de medicamentos disponible', meds.length > 0, `${meds.length} medicamentos`);
    if (meds.length) {
      const form = await page.$('form[action="/recetas/enviar"]');
      if (form) {
        await page.selectOption('form[action="/recetas/enviar"] select[name=id_medicamento]', meds[0]);
        await page.waitForTimeout(1200);
        await page.waitForLoadState('load');
        const alertas = await page.$$eval('.alerta, .alerta-danger, .alerta-warning', a => a.length).catch(() => 0);
        R.push(['INFO', 'Recetas: alertas de alergia/interacción mostradas', String(alertas)]);
        const dosis = await page.$('form[action="/recetas/enviar"] [name=dosis]');
        if (dosis) await dosis.fill('1 tableta');
        const frec = await page.$('form[action="/recetas/enviar"] [name=frecuencia]');
        if (frec) await frec.fill('cada 12 h');
        await page.click('form[action="/recetas/enviar"] button[type=submit]');
        await page.waitForLoadState('load');
        const f = await flash();
        ok('Recetas: emitir receta (ensayo)', /emitid|registrad|enviad|creada|éxito|guardad/i.test(f) && !/error|no se pudo/i.test(f), f.slice(0, 140));
      } else ok('Recetas: formulario de emisión', false, 'sin formulario /recetas/enviar');
    }
  }
  // Paciente ajeno: debe negarse
  await page.goto(B + '/recetas?id_paciente=12');
  ok('Recetas: paciente de otra clínica denegado', (await flash()).includes('No tienes acceso'));

  await page.goto(B + '/afiliaciones');
  ok('Afiliaciones (médico) carga', (await page.title()).includes('Afiliaciones'));

  await page.goto(B + '/informes/consult_cumplimiento');
  const ci = await page.content();
  ok('Informe cumplimiento con ámbito de su institución', ci.includes('Institución:') && !ci.includes('No se pudo ejecutar'));
  const [d] = await Promise.all([page.waitForEvent('download'), page.click('a:has-text("Exportar PDF")')]);
  ok('Informe: PDF descargado', /\.pdf$/.test(d.suggestedFilename()), d.suggestedFilename());
  return JSON.stringify(R);
}
