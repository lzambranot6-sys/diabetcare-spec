async page => {
  const B = 'http://127.0.0.1:5000';
  const R = [];
  const ok = (paso, cond, det) => R.push([cond ? 'OK' : 'FALLA', paso, det || '']);
  const filas = async () => page.$$eval('table tbody tr', t => t.map(r => r.innerText.replace(/\s+/g, ' ').trim()));
  const flashes = async () => page.$$eval('.flash', f => f.map(x => x.textContent.trim()).join(' / '));

  // Dashboard con métricas reales
  await page.goto(B + '/');
  const dash = await page.content();
  ok('Dashboard sin aviso de analítica', !dash.includes('no están disponibles'));
  const kpi = await page.$$eval('.metric-value, .kpi-value, .stat-value', e => e.map(x => x.textContent.trim()).slice(0, 4));
  ok('Dashboard muestra KPIs', kpi.length > 0 && kpi.some(v => v !== '0' && v !== '0%'), kpi.join(' · '));

  // Pacientes: paginación
  await page.goto(B + '/pacientes');
  const p1 = (await filas())[0] || '';
  const total = (await page.content()).match(/Total: ([\d.,]+) pacientes/);
  await page.goto(B + '/pacientes?page=2');
  const p2 = (await filas())[0] || '';
  ok('Pacientes: total visible', !!total, total ? total[1] : '');
  ok('Pacientes: página 2 distinta de la 1', p1 && p2 && p1 !== p2);

  // Citas: filtro por estado
  await page.goto(B + '/citas');
  const todas = (await filas()).length;
  const estados = await page.$$eval('select[name=estado] option', o => o.filter(x => x.value).map(x => [x.value, x.textContent.trim()]));
  for (const [v, nombre] of estados.slice(0, 3)) {
    await page.goto(B + '/citas?estado=' + v);
    const f = await filas();
    const vacias = f.length === 1 && /no hay|sin citas/i.test(f[0]);
    const coinciden = vacias || f.every(t => t.toLowerCase().includes(nombre.toLowerCase().split(' ')[0]));
    ok(`Citas: filtro estado=${nombre}`, coinciden, `${vacias ? 0 : f.length} filas (sin filtro ${todas})`);
  }

  // Historias: filtro clínica y búsqueda por código
  await page.goto(B + '/historias?id_clinica=2');
  const nombreCli = await page.$eval('select[name=id_clinica] option[value="2"]', o => o.textContent.trim());
  const fh = await filas();
  ok('Historias: filtro clínica', fh.length > 0 && fh.every(t => t.includes(nombreCli)), `${fh.length} filas de ${nombreCli}`);
  await page.goto(B + '/historias?q=PAC-000002');
  const fq = await filas();
  ok('Historias: búsqueda por código', fq.length >= 1 && fq.every(t => t.includes('PAC-000002')), `${fq.length} filas`);
  await page.click('table tbody tr a');
  ok('Historias: abre la historia', /Historia PAC-000002/.test(await page.title()), await page.title());

  // Análisis: filtros combinados
  await page.goto(B + '/analisis');
  const ja = await page.evaluate(async () => (await fetch('/analisis/buscar?gender=Female&diabetes=1')).json());
  const ra = ja.records || [];
  ok('Análisis: filtro género+diabetes (modal de búsqueda)', ra.length > 0 && ra.every(x => x.gender === 'Female' && String(x.diabetes) === '1'),
     `${ja.pagination ? ja.pagination.total_records : 0} coincidencias`);
  await page.goto(B + '/analisis?paciente=1');
  ok('Análisis: ficha de paciente por ID', (await page.content()).includes('1'), await page.title());

  // Informes: búsqueda, tipo, parámetros y PDF
  await page.goto(B + '/informes?q=citas');
  const tit = await page.$$eval('.informe-card h3, .informe-grid a, .informe-titulo', e => e.map(x => x.textContent.trim()));
  ok('Informes: búsqueda "citas"', tit.length > 0, `${tit.length} coincidencias`);
  await page.goto(B + '/informes?tipo=simple');
  const tipos = await page.$$eval('.badge-tipo-simple, .badge-tipo-compuesto, .badge-tipo-ambos', e => e.map(x => x.className));
  ok('Informes: filtro tipo=simple', tipos.length > 0 && tipos.every(c => c.includes('simple')), `${tipos.length} tarjetas`);
  await page.goto(B + '/informes/consult_agenda?dias=30');
  ok('Informe con parámetro (agenda 30 días)', (await page.content()).includes('30') && !(await page.content()).includes('No se pudo ejecutar'));
  const [descarga] = await Promise.all([page.waitForEvent('download'), page.click('a:has-text("Exportar PDF")')]);
  ok('Informes: botón Exportar PDF descarga', /\.pdf$/.test(descarga.suggestedFilename()), descarga.suggestedFilename());
  return JSON.stringify(R);
}
