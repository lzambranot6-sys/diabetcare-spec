"""Filtros reales de los informes (Fase 3).

Cada informe declara SOLO los filtros que cambian sus resultados según los
datos que maneja. Los valores se validan contra el ámbito del usuario: nadie
puede filtrar (ni exportar) una clínica o un médico fuera de su ámbito, y un
médico o una administración de clínica no ven el filtro de clínica porque su
ámbito ya es fijo. Los fragmentos SQL se aplican desde los mismos puntos que
aplican el ámbito (informes._filtro_clinica_pg, _filtro_citas_medico, _cf),
así tablas, indicadores, gráficos y PDF usan exactamente los mismos datos.
"""

from __future__ import annotations

from contextvars import ContextVar
from datetime import date

ACTIVOS: ContextVar[dict] = ContextVar("filtros_informe", default={})

# informe → filtros que admite
POR_INFORME = {
    "consult_agenda": ["medico", "clinica", "estado_cita"],
    "consult_estados_cita": ["desde", "hasta", "medico", "clinica"],
    "consult_cumplimiento": ["desde", "hasta", "medico", "clinica"],
    "consult_derivaciones": ["desde", "hasta", "estado_derivacion", "clinica"],
    "dir_desempeno_clinicas": ["desde", "hasta", "anio", "clinica"],
    "dir_panel_ejecutivo": ["anio", "clinica", "medico"],
    "consult_perfil_metabolico": ["anio", "clinica", "medico"],
    "adm_padron_analitico": ["anio", "clinica", "genero", "diabetes"],
    "gest_filtros_cruzados": ["anio", "clinica"],
    "gest_graficas_distribucion": ["anio", "clinica", "genero", "diabetes"],
    "epi_distribucion": ["anio", "clinica", "genero", "diabetes"],
    "epi_riesgo_metabolico": ["anio", "clinica"],
    "epi_cohortes_riesgo": ["anio", "clinica"],
    "admin_carga_pacientes": ["anio", "clinica"],
    "report_totales_filtrados": ["anio", "clinica"],
    "seg_login_sesiones": ["desde", "hasta"],
    "tech_trazabilidad": ["desde", "hasta"],
    "adm_buscar_paciente": ["clinica"],
    "adm_padron_operativo": ["clinica"],
}

# Informes sin filtro de período y por qué (se explica en pantalla).
INSTANTANEA = {
    "dir_estado_operativo": "Instantánea actual: cuenta clínicas, médicos, pacientes y usuarios activos hoy; no tiene fecha que filtrar.",
    "adm_buscar_paciente": "Lista actual de expedientes; el registro de pacientes no guarda una fecha de alta utilizable para filtrar.",
    "adm_padron_operativo": "Instantánea actual del padrón operativo.",
    "adm_cruce_identidad": "Consulta un paciente concreto: no admite período.",
    "report_paciente_cohorte": "Compara un paciente concreto con su grupo: no admite período.",
    "infra_inventario": "Inventario actual de infraestructura: no tiene fecha.",
    "infra_ocupacion": "Ocupación actual de camas: no hay historial de ocupación que filtrar.",
    "seg_matriz_acceso": "Configuración actual de permisos: no tiene fecha.",
    "epi_catalogos": "Recuento actual de catálogos y dimensiones.",
    "admin_sync_nombres": "Estado actual de la sincronización de nombres.",
    "tech_extract_dims": "Estado actual de las dimensiones.",
}

NOTA_ANIO = ("Año del registro analítico (columna «year» de cada fila). En los datos de ensayo, "
             "unos 2,55 millones de filas tienen un identificador de año que no coincide con su año: "
             "el filtro usa el año guardado en la fila, y las cifras por año no están verificadas.")

ETIQUETAS = {
    "desde": "Desde", "hasta": "Hasta", "anio": "Año del registro", "clinica": "Institución",
    "medico": "Médico", "estado_cita": "Estado de la cita", "estado_derivacion": "Estado de la derivación",
    "genero": "Sexo", "diabetes": "Diabetes",
}
ESTADOS_CITA = [("PROG", "Programada"), ("CONF", "Confirmada"), ("ATEN", "Atendida"),
                ("NOAS", "No asistió"), ("CANC", "Cancelada")]
# Valores del CHECK de derivaciones.estado (no existe «cancelada»).
ESTADOS_DERIVACION = [("PENDIENTE", "Pendiente"), ("ACEPTADA", "Aceptada"), ("ATENDIDA", "Atendida"),
                      ("RECHAZADA", "Rechazada")]
GENEROS = [("1", "Hombre (Male)"), ("2", "Mujer (Female)")]
DIABETES = [("1", "Con diabetes"), ("0", "Sin diabetes")]


# ───────────────────────────────────────────────────────── ámbito
def _global(user) -> bool:
    import ambitos

    return bool(getattr(user, "is_admin", False) or ambitos.es_global(user))


def opciones_ambito(user, cur) -> dict:
    """Clínicas y médicos que el usuario puede usar como filtro."""
    out = {"clinicas": [], "medicos": []}
    if _global(user):
        cur.execute("SELECT id_clinica, nombre FROM clinicas WHERE activa ORDER BY nombre")
        out["clinicas"] = [(str(r[0]), r[1]) for r in cur.fetchall()]
        cur.execute("SELECT id_medico, nombre FROM medicos WHERE activo ORDER BY nombre")
        out["medicos"] = [(str(r[0]), r[1]) for r in cur.fetchall()]
    elif getattr(user, "is_admin_clinica", False) and getattr(user, "id_clinica", None):
        cur.execute(
            """SELECT m.id_medico, m.nombre FROM medicos m WHERE m.activo AND (m.id_clinica = %(c)s
                 OR EXISTS (SELECT 1 FROM clinica_medico cm WHERE cm.id_medico = m.id_medico
                            AND cm.id_clinica = %(c)s AND cm.estado = 'aprobada'))
               ORDER BY m.nombre""", {"c": int(user.id_clinica)})
        out["medicos"] = [(str(r[0]), r[1]) for r in cur.fetchall()]
    return out


def campos(informe_id: str, user, cur, args) -> list[dict]:
    """Campos de filtro visibles (solo los que el usuario puede usar)."""
    claves = POR_INFORME.get(informe_id, [])
    if not claves:
        return []
    amb = opciones_ambito(user, cur)
    out = []
    for k in claves:
        c = {"name": k, "label": ETIQUETAS[k], "value": (args.get(k) or "").strip()}
        if k in ("desde", "hasta"):
            c["tipo"] = "date"
        elif k == "anio":
            c["tipo"] = "number"
        elif k == "clinica":
            if not amb["clinicas"]:
                continue  # ámbito fijo: el filtro no cambiaría nada
            c.update(tipo="select", opciones=amb["clinicas"])
        elif k == "medico":
            if not amb["medicos"]:
                continue
            c.update(tipo="select", opciones=amb["medicos"])
        else:
            c.update(tipo="select", opciones={"estado_cita": ESTADOS_CITA, "estado_derivacion": ESTADOS_DERIVACION,
                                              "genero": GENEROS, "diabetes": DIABETES}[k])
        out.append(c)
    return out


class FiltroInvalido(ValueError):
    pass


def leer(informe_id: str, user, cur, args) -> dict:
    """Valores validados. Un valor fuera del ámbito se rechaza (no se ignora)."""
    permitidos = {c["name"]: c for c in campos(informe_id, user, cur, args)}
    f: dict = {}
    for nombre, c in permitidos.items():
        v = c["value"]
        if not v:
            continue
        if c["tipo"] == "date":
            try:
                f[nombre] = date.fromisoformat(v)
            except ValueError:
                raise FiltroInvalido(f"«{c['label']}» no es una fecha válida.")
        elif c["tipo"] == "number":
            if not v.isdigit() or not 1900 <= int(v) <= date.today().year + 1:
                raise FiltroInvalido("El año debe tener cuatro cifras.")
            f[nombre] = int(v)
        else:
            if v not in {o[0] for o in c["opciones"]}:
                raise FiltroInvalido(f"«{c['label']}»: valor fuera de tu ámbito o no válido.")
            f[nombre] = v
    # Un filtro de clínica o médico que el usuario NO puede ver también se rechaza
    # (p. ej. un médico que añade ?clinica=2 a mano).
    for oculto in ("clinica", "medico"):
        if (args.get(oculto) or "").strip() and oculto in POR_INFORME.get(informe_id, []) and oculto not in permitidos:
            raise FiltroInvalido("Ese filtro no está disponible para tu ámbito.")
    if f.get("desde") and f.get("hasta") and f["desde"] > f["hasta"]:
        raise FiltroInvalido("«Desde» no puede ser posterior a «Hasta».")
    return f


def descripcion(f: dict, campos_ui: list[dict]) -> dict:
    """{etiqueta: valor legible} para la pantalla y el PDF."""
    nombres = {c["name"]: dict(c.get("opciones") or []) for c in campos_ui}
    out = {}
    if f.get("desde") or f.get("hasta"):
        out["Período"] = (f"{f['desde'].strftime('%d/%m/%Y') if f.get('desde') else 'inicio'} – "
                          f"{f['hasta'].strftime('%d/%m/%Y') if f.get('hasta') else 'hoy'}")
    for k, v in f.items():
        if k in ("desde", "hasta"):
            continue
        out[ETIQUETAS[k]] = nombres.get(k, {}).get(str(v), str(v))
    return out


# ───────────────────────────────────────────────────────── fragmentos SQL
def pg_citas() -> tuple[str, list]:
    """Período, médico y estado sobre citas (alias ci)."""
    f, sql, args = ACTIVOS.get(), "", []
    if f.get("desde"):
        sql += " AND ci.fecha_hora::date >= %s"; args.append(f["desde"])
    if f.get("hasta"):
        sql += " AND ci.fecha_hora::date <= %s"; args.append(f["hasta"])
    if f.get("medico"):
        sql += " AND ci.id_medico = %s"; args.append(int(f["medico"]))
    if f.get("estado_cita"):
        sql += " AND ci.id_estado_cita IN (SELECT id_estado_cita FROM cat_estado_cita WHERE codigo = %s)"
        args.append(f["estado_cita"])
    return sql, args


def pg_clinica(alias: str, col: str) -> tuple[str, list]:
    f = ACTIVOS.get()
    if f.get("clinica"):
        return f" AND {alias}.{col} = %s", [int(f["clinica"])]
    return "", []


def pg_rango(columna: str) -> tuple[str, list]:
    f, sql, args = ACTIVOS.get(), "", []
    if f.get("desde"):
        sql += f" AND {columna}::date >= %s"; args.append(f["desde"])
    if f.get("hasta"):
        sql += f" AND {columna}::date <= %s"; args.append(f["hasta"])
    return sql, args


def ch(alias: str = "dc") -> str:
    """Año, clínica, médico, sexo y diabetes en ClickHouse (valores ya validados como enteros)."""
    f, a = ACTIVOS.get(), (f"{alias}." if alias else "")
    sql = ""
    if f.get("anio"):
        sql += f" AND {a}year = {int(f['anio'])}"
    if f.get("clinica"):
        sql += f" AND {a}id_clinica = {int(f['clinica'])}"
    if f.get("medico"):
        sql += f" AND {a}id_medico = {int(f['medico'])}"
    if f.get("genero"):
        sql += f" AND {a}id_genero = {int(f['genero'])}"
    if f.get("diabetes") in ("0", "1"):
        sql += f" AND {a}diabetes = {int(f['diabetes'])}"
    return sql
