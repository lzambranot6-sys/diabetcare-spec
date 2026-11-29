# Recorridos de demostración (Playwright)

Verifican funcionalmente la app de ENSAYO (no solo que cargue): filtros,
paginación, búsquedas, emisión de receta (escribe solo en ensayo), denegación
de pacientes ajenos, informes con parámetros y descarga de PDF.

1. Arrancar la app de ensayo:
   `python scripts/iniciar_app_ensayo.py --db diabetcare_fase3_ensayo --ch-ensayo`
2. Abrir el navegador y entrar con un usuario de ensayo (administrador o médico):
   `playwright-cli open --browser=msedge http://127.0.0.1:5000/login`
3. Ejecutar el recorrido del rol con sesión iniciada:
   `playwright-cli --raw run-code --filename=scripts/recorridos_demo/flujo_admin.js`
   `playwright-cli --raw run-code --filename=scripts/recorridos_demo/flujo_medico.js`

Cada recorrido devuelve una lista [OK|FALLA, paso, detalle].
Los informes (vista + PDF de todo el catálogo) se verifican con
`scripts/verificar_informes.py`.
