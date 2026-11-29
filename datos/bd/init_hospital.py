"""
init_hospital.py — Expande PostgreSQL hacia sistema hospitalario DiabetCare.

Oleada 1 (usable):
  - Catálogos/maestros
  - Núcleo paciente-clínico
  - Semilla de pacientes desde dataset/diabetes.parquet (tamizaje)

Oleadas siguientes (esqueleto con tablas reales, listas para llenar):
  - Laboratorio, farmacia/tratamiento, geografía, seguros, auditoría,
    personal ampliado, analítica bridge

NO toca: usuarios, rol, usuario_rol, clinicas, medicos (capa operativa actual).

Uso:
  python init_hospital.py
"""

from __future__ import annotations
if __package__ in (None, ""):  # ejecución directa (python datos/bd/init_hospital.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import sys
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_batch

from config import DB_CONFIG

ROOT = Path(__file__).resolve().parents[2]
PARQUET = ROOT / "dataset" / "diabetes.parquet"

# Tablas placeholder viejas (solo PK) que se recrean con esquema real
LEGACY_STUBS = [
    "alertas",
    "consultas",
    "empleados",
    "equipos_medicos",
    "medicamentos",
    "pacientes_registrados",
    "recetas",
    "seguimientos",
]


def connect():
    return psycopg2.connect(**DB_CONFIG)


def run(cur, sql: str):
    cur.execute(sql)


def crear_catalogos(cur):
    print("Creando catalogos...")
    stmts = [
        """
        CREATE TABLE IF NOT EXISTS cat_genero (
            id_genero SERIAL PRIMARY KEY,
            codigo VARCHAR(20) NOT NULL UNIQUE,
            nombre VARCHAR(50) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_raza (
            id_raza SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(80) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_ubicacion (
            id_ubicacion SERIAL PRIMARY KEY,
            codigo VARCHAR(80) NOT NULL UNIQUE,
            nombre VARCHAR(120) NOT NULL,
            pais VARCHAR(80) DEFAULT 'USA'
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_tabaquismo (
            id_tabaquismo SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(80) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_rango_edad (
            id_rango_edad SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(80) NOT NULL,
            edad_min INT NOT NULL,
            edad_max INT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_nivel_glucosa (
            id_nivel_glucosa SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(80) NOT NULL,
            valor_min INT NOT NULL,
            valor_max INT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_nivel_bmi (
            id_nivel_bmi SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(80) NOT NULL,
            valor_min NUMERIC(6,2) NOT NULL,
            valor_max NUMERIC(6,2) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_nivel_hba1c (
            id_nivel_hba1c SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(80) NOT NULL,
            valor_min NUMERIC(5,2) NOT NULL,
            valor_max NUMERIC(5,2) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_tipo_diabetes (
            id_tipo_diabetes SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(80) NOT NULL,
            descripcion TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_tipo_diagnostico (
            id_tipo_diagnostico SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(100) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_codigo_cie10 (
            id_cie10 SERIAL PRIMARY KEY,
            codigo VARCHAR(20) NOT NULL UNIQUE,
            descripcion VARCHAR(255) NOT NULL,
            categoria VARCHAR(80)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_categoria_riesgo (
            id_categoria_riesgo SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(80) NOT NULL,
            color_hex VARCHAR(7)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_especialidad (
            id_especialidad SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(100) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_tipo_sangre (
            id_tipo_sangre SERIAL PRIMARY KEY,
            codigo VARCHAR(10) NOT NULL UNIQUE,
            nombre VARCHAR(30) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_estado_civil (
            id_estado_civil SERIAL PRIMARY KEY,
            codigo VARCHAR(30) NOT NULL UNIQUE,
            nombre VARCHAR(50) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_via_administracion (
            id_via SERIAL PRIMARY KEY,
            codigo VARCHAR(30) NOT NULL UNIQUE,
            nombre VARCHAR(60) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_unidad_medida (
            id_unidad SERIAL PRIMARY KEY,
            codigo VARCHAR(20) NOT NULL UNIQUE,
            nombre VARCHAR(60) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_tipo_examen_lab (
            id_tipo_examen SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(120) NOT NULL,
            area VARCHAR(60)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_parentesco (
            id_parentesco SERIAL PRIMARY KEY,
            codigo VARCHAR(30) NOT NULL UNIQUE,
            nombre VARCHAR(60) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cat_estado_cita (
            id_estado_cita SERIAL PRIMARY KEY,
            codigo VARCHAR(30) NOT NULL UNIQUE,
            nombre VARCHAR(60) NOT NULL
        )
        """,
    ]
    for s in stmts:
        run(cur, s)
    print(f"  OK {len(stmts)} tablas catalogo")


def crear_nucleo_paciente(cur):
    print("Creando nucleo paciente-clinico...")
    stmts = [
        """
        CREATE TABLE IF NOT EXISTS pacientes (
            id_paciente SERIAL PRIMARY KEY,
            codigo_paciente VARCHAR(30) NOT NULL UNIQUE,
            nombres VARCHAR(120) NOT NULL,
            apellidos VARCHAR(120) NOT NULL,
            fecha_nacimiento DATE,
            id_genero INT REFERENCES cat_genero(id_genero),
            id_raza INT REFERENCES cat_raza(id_raza),
            id_ubicacion INT REFERENCES cat_ubicacion(id_ubicacion),
            id_tipo_sangre INT REFERENCES cat_tipo_sangre(id_tipo_sangre),
            id_estado_civil INT REFERENCES cat_estado_civil(id_estado_civil),
            documento_identidad VARCHAR(40),
            telefono VARCHAR(40),
            email VARCHAR(120),
            direccion TEXT,
            id_clinica INT REFERENCES clinicas(id_clinica),
            activo BOOLEAN NOT NULL DEFAULT TRUE,
            origen_tamizaje BOOLEAN NOT NULL DEFAULT FALSE,
            id_registro_tamizaje BIGINT,
            created_at TIMESTAMP NOT NULL DEFAULT NOW()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS contactos_emergencia (
            id_contacto SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente) ON DELETE CASCADE,
            nombre VARCHAR(150) NOT NULL,
            id_parentesco INT REFERENCES cat_parentesco(id_parentesco),
            telefono VARCHAR(40) NOT NULL,
            es_principal BOOLEAN NOT NULL DEFAULT FALSE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS antecedentes_familiares (
            id_antecedente SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente) ON DELETE CASCADE,
            id_parentesco INT REFERENCES cat_parentesco(id_parentesco),
            condicion VARCHAR(150) NOT NULL,
            notas TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS alergias (
            id_alergia SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente) ON DELETE CASCADE,
            sustancia VARCHAR(150) NOT NULL,
            reaccion VARCHAR(150),
            severidad VARCHAR(40),
            activa BOOLEAN NOT NULL DEFAULT TRUE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS historias_clinicas (
            id_historia SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            numero_historia VARCHAR(40) NOT NULL UNIQUE,
            id_clinica INT REFERENCES clinicas(id_clinica),
            id_medico_titular INT REFERENCES medicos(id_medico),
            fecha_apertura DATE NOT NULL DEFAULT CURRENT_DATE,
            estado VARCHAR(30) NOT NULL DEFAULT 'activa',
            resumen TEXT,
            created_at TIMESTAMP NOT NULL DEFAULT NOW()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS signos_vitales (
            id_signo SERIAL PRIMARY KEY,
            id_historia INT NOT NULL REFERENCES historias_clinicas(id_historia) ON DELETE CASCADE,
            fecha_hora TIMESTAMP NOT NULL DEFAULT NOW(),
            presion_sistolica INT,
            presion_diastolica INT,
            frecuencia_cardiaca INT,
            temperatura NUMERIC(4,1),
            peso_kg NUMERIC(6,2),
            talla_cm NUMERIC(6,2),
            saturacion_o2 INT,
            registrado_por INT REFERENCES usuarios(id_usuario)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS diagnosticos (
            id_diagnostico SERIAL PRIMARY KEY,
            id_historia INT NOT NULL REFERENCES historias_clinicas(id_historia) ON DELETE CASCADE,
            id_tipo_diagnostico INT REFERENCES cat_tipo_diagnostico(id_tipo_diagnostico),
            id_cie10 INT REFERENCES cat_codigo_cie10(id_cie10),
            id_tipo_diabetes INT REFERENCES cat_tipo_diabetes(id_tipo_diabetes),
            descripcion TEXT,
            es_principal BOOLEAN NOT NULL DEFAULT FALSE,
            fecha_diagnostico DATE NOT NULL DEFAULT CURRENT_DATE,
            id_medico INT REFERENCES medicos(id_medico)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS habitos_paciente (
            id_habito SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente) ON DELETE CASCADE,
            id_tabaquismo INT REFERENCES cat_tabaquismo(id_tabaquismo),
            consume_alcohol BOOLEAN,
            actividad_fisica VARCHAR(60),
            notas TEXT,
            fecha_registro DATE NOT NULL DEFAULT CURRENT_DATE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS tamizaje_diabetes (
            id_tamizaje SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente) ON DELETE CASCADE,
            fecha_tamizaje DATE NOT NULL DEFAULT CURRENT_DATE,
            edad NUMERIC(5,2),
            bmi NUMERIC(6,2),
            hba1c NUMERIC(5,2),
            glucosa INT,
            hypertension SMALLINT,
            heart_disease SMALLINT,
            diabetes SMALLINT,
            anio_registro INT,
            id_genero INT REFERENCES cat_genero(id_genero),
            id_raza INT REFERENCES cat_raza(id_raza),
            id_ubicacion INT REFERENCES cat_ubicacion(id_ubicacion),
            id_tabaquismo INT REFERENCES cat_tabaquismo(id_tabaquismo),
            id_nivel_glucosa INT REFERENCES cat_nivel_glucosa(id_nivel_glucosa),
            id_nivel_bmi INT REFERENCES cat_nivel_bmi(id_nivel_bmi),
            id_nivel_hba1c INT REFERENCES cat_nivel_hba1c(id_nivel_hba1c),
            id_tipo_diabetes INT REFERENCES cat_tipo_diabetes(id_tipo_diabetes),
            id_categoria_riesgo INT REFERENCES cat_categoria_riesgo(id_categoria_riesgo),
            id_clinica INT REFERENCES clinicas(id_clinica),
            id_medico INT REFERENCES medicos(id_medico),
            fuente VARCHAR(40) DEFAULT 'dataset_semilla',
            created_at TIMESTAMP NOT NULL DEFAULT NOW()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS episodios_clinicos (
            id_episodio SERIAL PRIMARY KEY,
            id_historia INT NOT NULL REFERENCES historias_clinicas(id_historia),
            tipo_episodio VARCHAR(40) NOT NULL,
            fecha_inicio TIMESTAMP NOT NULL DEFAULT NOW(),
            fecha_fin TIMESTAMP,
            motivo TEXT,
            id_medico INT REFERENCES medicos(id_medico),
            estado VARCHAR(30) DEFAULT 'abierto'
        )
        """,
    ]
    for s in stmts:
        run(cur, s)
    print(f"  OK {len(stmts)} tablas nucleo")


def crear_personal_ampliado(cur):
    print("Creando personal ampliado...")
    # Recrear empleados si era stub
    stmts = [
        """
        CREATE TABLE IF NOT EXISTS departamentos (
            id_departamento SERIAL PRIMARY KEY,
            codigo VARCHAR(30) NOT NULL UNIQUE,
            nombre VARCHAR(100) NOT NULL,
            id_clinica INT REFERENCES clinicas(id_clinica)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cargos (
            id_cargo SERIAL PRIMARY KEY,
            codigo VARCHAR(30) NOT NULL UNIQUE,
            nombre VARCHAR(100) NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS enfermeras (
            id_enfermera SERIAL PRIMARY KEY,
            nombres VARCHAR(120) NOT NULL,
            apellidos VARCHAR(120) NOT NULL,
            licencia VARCHAR(60),
            id_clinica INT REFERENCES clinicas(id_clinica),
            id_departamento INT REFERENCES departamentos(id_departamento),
            activo BOOLEAN NOT NULL DEFAULT TRUE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS turnos (
            id_turno SERIAL PRIMARY KEY,
            nombre VARCHAR(60) NOT NULL,
            hora_inicio TIME NOT NULL,
            hora_fin TIME NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS horarios_personal (
            id_horario SERIAL PRIMARY KEY,
            id_medico INT REFERENCES medicos(id_medico),
            id_enfermera INT REFERENCES enfermeras(id_enfermera),
            id_turno INT REFERENCES turnos(id_turno),
            dia_semana SMALLINT NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),
            id_clinica INT REFERENCES clinicas(id_clinica)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS permisos (
            id_permiso SERIAL PRIMARY KEY,
            codigo VARCHAR(50) NOT NULL UNIQUE,
            nombre VARCHAR(120) NOT NULL,
            modulo VARCHAR(60)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS rol_permiso (
            id_rol INT NOT NULL REFERENCES rol(id_rol) ON DELETE CASCADE,
            id_permiso INT NOT NULL REFERENCES permisos(id_permiso) ON DELETE CASCADE,
            PRIMARY KEY (id_rol, id_permiso)
        )
        """,
    ]
    # empleados: drop stub and recreate if needed
    run(cur, "DROP TABLE IF EXISTS empleados CASCADE")
    stmts.insert(
        2,
        """
        CREATE TABLE empleados (
            id_empleado SERIAL PRIMARY KEY,
            nombres VARCHAR(120) NOT NULL,
            apellidos VARCHAR(120) NOT NULL,
            id_cargo INT REFERENCES cargos(id_cargo),
            id_departamento INT REFERENCES departamentos(id_departamento),
            id_clinica INT REFERENCES clinicas(id_clinica),
            fecha_ingreso DATE,
            activo BOOLEAN NOT NULL DEFAULT TRUE
        )
        """,
    )
    for s in stmts:
        run(cur, s)
    print(f"  OK personal ampliado")


def crear_laboratorio(cur):
    print("Creando laboratorio...")
    run(cur, "DROP TABLE IF EXISTS equipos_medicos CASCADE")
    stmts = [
        """
        CREATE TABLE equipos_laboratorio (
            id_equipo SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(120) NOT NULL,
            marca VARCHAR(80),
            id_clinica INT REFERENCES clinicas(id_clinica),
            activo BOOLEAN NOT NULL DEFAULT TRUE
        )
        """,
        """
        CREATE TABLE rangos_referencia_lab (
            id_rango_ref SERIAL PRIMARY KEY,
            id_tipo_examen INT NOT NULL REFERENCES cat_tipo_examen_lab(id_tipo_examen),
            id_genero INT REFERENCES cat_genero(id_genero),
            edad_min INT,
            edad_max INT,
            valor_min NUMERIC(12,4),
            valor_max NUMERIC(12,4),
            id_unidad INT REFERENCES cat_unidad_medida(id_unidad)
        )
        """,
        """
        CREATE TABLE muestras_laboratorio (
            id_muestra SERIAL PRIMARY KEY,
            codigo_muestra VARCHAR(40) NOT NULL UNIQUE,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            tipo_muestra VARCHAR(60) NOT NULL,
            fecha_toma TIMESTAMP NOT NULL DEFAULT NOW(),
            estado VARCHAR(30) DEFAULT 'recibida'
        )
        """,
        """
        CREATE TABLE ordenes_laboratorio (
            id_orden SERIAL PRIMARY KEY,
            numero_orden VARCHAR(40) NOT NULL UNIQUE,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            id_medico INT REFERENCES medicos(id_medico),
            id_clinica INT REFERENCES clinicas(id_clinica),
            fecha_orden TIMESTAMP NOT NULL DEFAULT NOW(),
            prioridad VARCHAR(20) DEFAULT 'normal',
            estado VARCHAR(30) DEFAULT 'pendiente',
            indicaciones TEXT
        )
        """,
        """
        CREATE TABLE orden_examen_detalle (
            id_detalle SERIAL PRIMARY KEY,
            id_orden INT NOT NULL REFERENCES ordenes_laboratorio(id_orden) ON DELETE CASCADE,
            id_tipo_examen INT NOT NULL REFERENCES cat_tipo_examen_lab(id_tipo_examen),
            id_muestra INT REFERENCES muestras_laboratorio(id_muestra)
        )
        """,
        """
        CREATE TABLE resultados_laboratorio (
            id_resultado SERIAL PRIMARY KEY,
            id_detalle INT NOT NULL REFERENCES orden_examen_detalle(id_detalle),
            valor_numerico NUMERIC(12,4),
            valor_texto VARCHAR(120),
            id_unidad INT REFERENCES cat_unidad_medida(id_unidad),
            flag_anormal BOOLEAN DEFAULT FALSE,
            fecha_resultado TIMESTAMP NOT NULL DEFAULT NOW(),
            id_equipo INT REFERENCES equipos_laboratorio(id_equipo),
            validado_por INT REFERENCES usuarios(id_usuario)
        )
        """,
        """
        CREATE TABLE equipos_medicos (
            id_equipo_medico SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(120) NOT NULL,
            tipo VARCHAR(60),
            id_clinica INT REFERENCES clinicas(id_clinica),
            estado VARCHAR(30) DEFAULT 'operativo'
        )
        """,
        """
        CREATE TABLE citas (
            id_cita SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            id_medico INT REFERENCES medicos(id_medico),
            id_clinica INT REFERENCES clinicas(id_clinica),
            id_estado_cita INT REFERENCES cat_estado_cita(id_estado_cita),
            fecha_hora TIMESTAMP NOT NULL,
            motivo TEXT,
            notas TEXT,
            created_at TIMESTAMP NOT NULL DEFAULT NOW()
        )
        """,
    ]
    for s in stmts:
        run(cur, s)
    print(f"  OK {len(stmts)} tablas laboratorio/citas")


def crear_farmacia(cur):
    print("Creando farmacia/tratamiento...")
    for t in ("medicamentos", "recetas", "seguimientos", "consultas", "alertas", "pacientes_registrados"):
        run(cur, f"DROP TABLE IF EXISTS {t} CASCADE")
    stmts = [
        """
        CREATE TABLE medicamentos (
            id_medicamento SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre_generico VARCHAR(150) NOT NULL,
            nombre_comercial VARCHAR(150),
            id_via INT REFERENCES cat_via_administracion(id_via),
            id_unidad INT REFERENCES cat_unidad_medida(id_unidad),
            concentracion VARCHAR(60),
            activo BOOLEAN NOT NULL DEFAULT TRUE
        )
        """,
        """
        CREATE TABLE inventario_farmacia (
            id_inventario SERIAL PRIMARY KEY,
            id_medicamento INT NOT NULL REFERENCES medicamentos(id_medicamento),
            id_clinica INT NOT NULL REFERENCES clinicas(id_clinica),
            lote VARCHAR(60),
            fecha_vencimiento DATE,
            stock INT NOT NULL DEFAULT 0,
            stock_minimo INT NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE interacciones_medicamentosas (
            id_interaccion SERIAL PRIMARY KEY,
            id_medicamento_a INT NOT NULL REFERENCES medicamentos(id_medicamento),
            id_medicamento_b INT NOT NULL REFERENCES medicamentos(id_medicamento),
            severidad VARCHAR(30) NOT NULL,
            descripcion TEXT
        )
        """,
        """
        CREATE TABLE planes_tratamiento (
            id_plan SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            id_medico INT REFERENCES medicos(id_medico),
            id_diagnostico INT REFERENCES diagnosticos(id_diagnostico),
            fecha_inicio DATE NOT NULL DEFAULT CURRENT_DATE,
            fecha_fin DATE,
            objetivo TEXT,
            estado VARCHAR(30) DEFAULT 'activo'
        )
        """,
        """
        CREATE TABLE prescripciones (
            id_prescripcion SERIAL PRIMARY KEY,
            id_plan INT REFERENCES planes_tratamiento(id_plan),
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            id_medico INT REFERENCES medicos(id_medico),
            id_medicamento INT NOT NULL REFERENCES medicamentos(id_medicamento),
            dosis VARCHAR(60) NOT NULL,
            frecuencia VARCHAR(60) NOT NULL,
            duracion_dias INT,
            indicaciones TEXT,
            fecha_prescripcion DATE NOT NULL DEFAULT CURRENT_DATE,
            estado VARCHAR(30) DEFAULT 'activa'
        )
        """,
        """
        CREATE TABLE dosis_insulina (
            id_dosis SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            fecha_hora TIMESTAMP NOT NULL DEFAULT NOW(),
            tipo_insulina VARCHAR(60) NOT NULL,
            unidades NUMERIC(6,2) NOT NULL,
            id_via INT REFERENCES cat_via_administracion(id_via),
            glucosa_pre INT,
            notas TEXT
        )
        """,
        """
        CREATE TABLE citas_seguimiento (
            id_seguimiento SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            id_cita INT REFERENCES citas(id_cita),
            id_medico INT REFERENCES medicos(id_medico),
            fecha_programada DATE NOT NULL,
            tipo_seguimiento VARCHAR(60),
            cumplida BOOLEAN DEFAULT FALSE,
            notas TEXT
        )
        """,
        """
        CREATE TABLE recetas (
            id_receta SERIAL PRIMARY KEY,
            numero_receta VARCHAR(40) NOT NULL UNIQUE,
            id_prescripcion INT REFERENCES prescripciones(id_prescripcion),
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            fecha_emision DATE NOT NULL DEFAULT CURRENT_DATE,
            dispensada BOOLEAN DEFAULT FALSE,
            fecha_dispensacion TIMESTAMP
        )
        """,
        """
        CREATE TABLE consultas (
            id_consulta SERIAL PRIMARY KEY,
            id_episodio INT REFERENCES episodios_clinicos(id_episodio),
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            id_medico INT REFERENCES medicos(id_medico),
            id_clinica INT REFERENCES clinicas(id_clinica),
            fecha_consulta TIMESTAMP NOT NULL DEFAULT NOW(),
            motivo TEXT,
            evoluciones TEXT,
            plan TEXT
        )
        """,
        """
        CREATE TABLE alertas_clinicas (
            id_alerta SERIAL PRIMARY KEY,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            tipo_alerta VARCHAR(60) NOT NULL,
            severidad VARCHAR(30) NOT NULL,
            mensaje TEXT NOT NULL,
            fecha_alerta TIMESTAMP NOT NULL DEFAULT NOW(),
            atendida BOOLEAN DEFAULT FALSE,
            atendida_por INT REFERENCES usuarios(id_usuario)
        )
        """,
    ]
    for s in stmts:
        run(cur, s)
    print(f"  OK {len(stmts)} tablas farmacia/tratamiento")


def crear_geografia(cur):
    print("Creando geografia/infraestructura...")
    stmts = [
        """
        CREATE TABLE paises (
            id_pais SERIAL PRIMARY KEY,
            codigo_iso VARCHAR(3) NOT NULL UNIQUE,
            nombre VARCHAR(100) NOT NULL
        )
        """,
        """
        CREATE TABLE provincias_estados (
            id_provincia SERIAL PRIMARY KEY,
            id_pais INT NOT NULL REFERENCES paises(id_pais),
            codigo VARCHAR(20) NOT NULL,
            nombre VARCHAR(100) NOT NULL,
            UNIQUE (id_pais, codigo)
        )
        """,
        """
        CREATE TABLE hospitales (
            id_hospital SERIAL PRIMARY KEY,
            codigo VARCHAR(30) NOT NULL UNIQUE,
            nombre VARCHAR(150) NOT NULL,
            id_provincia INT REFERENCES provincias_estados(id_provincia),
            direccion TEXT
        )
        """,
        """
        CREATE TABLE sucursales (
            id_sucursal SERIAL PRIMARY KEY,
            id_hospital INT NOT NULL REFERENCES hospitales(id_hospital),
            id_clinica INT REFERENCES clinicas(id_clinica),
            codigo VARCHAR(30) NOT NULL UNIQUE,
            nombre VARCHAR(150) NOT NULL,
            direccion TEXT
        )
        """,
        """
        CREATE TABLE consultorios (
            id_consultorio SERIAL PRIMARY KEY,
            id_sucursal INT NOT NULL REFERENCES sucursales(id_sucursal),
            codigo VARCHAR(30) NOT NULL,
            nombre VARCHAR(80) NOT NULL,
            piso INT,
            UNIQUE (id_sucursal, codigo)
        )
        """,
        """
        CREATE TABLE camas (
            id_cama SERIAL PRIMARY KEY,
            id_sucursal INT NOT NULL REFERENCES sucursales(id_sucursal),
            codigo VARCHAR(30) NOT NULL,
            tipo VARCHAR(40),
            estado VARCHAR(30) DEFAULT 'disponible',
            UNIQUE (id_sucursal, codigo)
        )
        """,
    ]
    for s in stmts:
        run(cur, s)
    print(f"  OK {len(stmts)} tablas geografia")


def crear_seguros(cur):
    print("Creando seguros/facturacion...")
    stmts = [
        """
        CREATE TABLE aseguradoras (
            id_aseguradora SERIAL PRIMARY KEY,
            codigo VARCHAR(30) NOT NULL UNIQUE,
            nombre VARCHAR(150) NOT NULL,
            telefono VARCHAR(40),
            activa BOOLEAN DEFAULT TRUE
        )
        """,
        """
        CREATE TABLE coberturas (
            id_cobertura SERIAL PRIMARY KEY,
            id_aseguradora INT NOT NULL REFERENCES aseguradoras(id_aseguradora),
            codigo VARCHAR(30) NOT NULL,
            nombre VARCHAR(120) NOT NULL,
            porcentaje_cobertura NUMERIC(5,2) DEFAULT 0,
            UNIQUE (id_aseguradora, codigo)
        )
        """,
        """
        CREATE TABLE polizas (
            id_poliza SERIAL PRIMARY KEY,
            numero_poliza VARCHAR(60) NOT NULL UNIQUE,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            id_aseguradora INT NOT NULL REFERENCES aseguradoras(id_aseguradora),
            id_cobertura INT REFERENCES coberturas(id_cobertura),
            fecha_inicio DATE NOT NULL,
            fecha_fin DATE,
            estado VARCHAR(30) DEFAULT 'vigente'
        )
        """,
        """
        CREATE TABLE tarifas (
            id_tarifa SERIAL PRIMARY KEY,
            codigo_servicio VARCHAR(40) NOT NULL UNIQUE,
            descripcion VARCHAR(150) NOT NULL,
            precio NUMERIC(12,2) NOT NULL,
            moneda VARCHAR(3) DEFAULT 'USD'
        )
        """,
        """
        CREATE TABLE facturas (
            id_factura SERIAL PRIMARY KEY,
            numero_factura VARCHAR(40) NOT NULL UNIQUE,
            id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
            id_poliza INT REFERENCES polizas(id_poliza),
            id_clinica INT REFERENCES clinicas(id_clinica),
            fecha_emision DATE NOT NULL DEFAULT CURRENT_DATE,
            subtotal NUMERIC(12,2) NOT NULL DEFAULT 0,
            descuento NUMERIC(12,2) NOT NULL DEFAULT 0,
            total NUMERIC(12,2) NOT NULL DEFAULT 0,
            estado VARCHAR(30) DEFAULT 'pendiente'
        )
        """,
        """
        CREATE TABLE detalle_factura (
            id_detalle SERIAL PRIMARY KEY,
            id_factura INT NOT NULL REFERENCES facturas(id_factura) ON DELETE CASCADE,
            id_tarifa INT REFERENCES tarifas(id_tarifa),
            descripcion VARCHAR(150) NOT NULL,
            cantidad INT NOT NULL DEFAULT 1,
            precio_unitario NUMERIC(12,2) NOT NULL,
            total_linea NUMERIC(12,2) NOT NULL
        )
        """,
        """
        CREATE TABLE pagos (
            id_pago SERIAL PRIMARY KEY,
            id_factura INT NOT NULL REFERENCES facturas(id_factura),
            fecha_pago TIMESTAMP NOT NULL DEFAULT NOW(),
            monto NUMERIC(12,2) NOT NULL,
            metodo_pago VARCHAR(40) NOT NULL,
            referencia VARCHAR(80)
        )
        """,
        """
        CREATE TABLE autorizaciones_seguro (
            id_autorizacion SERIAL PRIMARY KEY,
            id_poliza INT NOT NULL REFERENCES polizas(id_poliza),
            numero_autorizacion VARCHAR(60) NOT NULL UNIQUE,
            fecha_solicitud DATE NOT NULL DEFAULT CURRENT_DATE,
            fecha_respuesta DATE,
            estado VARCHAR(30) DEFAULT 'pendiente',
            monto_aprobado NUMERIC(12,2)
        )
        """,
    ]
    for s in stmts:
        run(cur, s)
    print(f"  OK {len(stmts)} tablas seguros")


def crear_auditoria(cur):
    print("Creando auditoria/seguridad...")
    stmts = [
        """
        CREATE TABLE sesiones_usuario (
            id_sesion SERIAL PRIMARY KEY,
            id_usuario INT NOT NULL REFERENCES usuarios(id_usuario),
            token_hash VARCHAR(128),
            ip_address VARCHAR(45),
            user_agent TEXT,
            inicio TIMESTAMP NOT NULL DEFAULT NOW(),
            fin TIMESTAMP,
            activa BOOLEAN DEFAULT TRUE
        )
        """,
        """
        CREATE TABLE intentos_login (
            id_intento SERIAL PRIMARY KEY,
            username VARCHAR(50),
            ip_address VARCHAR(45),
            exitoso BOOLEAN NOT NULL,
            motivo VARCHAR(120),
            fecha_intento TIMESTAMP NOT NULL DEFAULT NOW()
        )
        """,
        """
        CREATE TABLE auditoria_log (
            id_audit SERIAL PRIMARY KEY,
            id_usuario INT REFERENCES usuarios(id_usuario),
            accion VARCHAR(60) NOT NULL,
            tabla_afectada VARCHAR(80),
            id_registro VARCHAR(60),
            detalle JSONB,
            ip_address VARCHAR(45),
            fecha_evento TIMESTAMP NOT NULL DEFAULT NOW()
        )
        """,
        """
        CREATE TABLE bitacora_cambios (
            id_cambio SERIAL PRIMARY KEY,
            tabla_afectada VARCHAR(80) NOT NULL,
            id_registro VARCHAR(60) NOT NULL,
            campo VARCHAR(80) NOT NULL,
            valor_anterior TEXT,
            valor_nuevo TEXT,
            id_usuario INT REFERENCES usuarios(id_usuario),
            fecha_cambio TIMESTAMP NOT NULL DEFAULT NOW()
        )
        """,
        """
        CREATE TABLE politicas_seguridad (
            id_politica SERIAL PRIMARY KEY,
            codigo VARCHAR(40) NOT NULL UNIQUE,
            nombre VARCHAR(120) NOT NULL,
            valor VARCHAR(120) NOT NULL,
            descripcion TEXT
        )
        """,
        """
        CREATE TABLE accesos_recurso (
            id_acceso SERIAL PRIMARY KEY,
            id_usuario INT NOT NULL REFERENCES usuarios(id_usuario),
            recurso VARCHAR(120) NOT NULL,
            permitido BOOLEAN NOT NULL DEFAULT TRUE,
            UNIQUE (id_usuario, recurso)
        )
        """,
    ]
    for s in stmts:
        run(cur, s)
    print(f"  OK {len(stmts)} tablas auditoria")


def crear_analitica_bridge(cur):
    print("Creando puente analitico (PG)...")
    stmts = [
        """
        CREATE TABLE dim_tiempo (
            id_tiempo SERIAL PRIMARY KEY,
            fecha DATE NOT NULL UNIQUE,
            anio INT NOT NULL,
            mes INT NOT NULL,
            dia INT NOT NULL,
            trimestre INT NOT NULL,
            nombre_mes VARCHAR(20)
        )
        """,
        """
        CREATE TABLE bridge_tamizaje_ch (
            id_bridge SERIAL PRIMARY KEY,
            id_tamizaje INT NOT NULL REFERENCES tamizaje_diabetes(id_tamizaje),
            id_paciente_ch BIGINT,
            sincronizado BOOLEAN DEFAULT FALSE,
            fecha_sync TIMESTAMP
        )
        """,
        """
        CREATE TABLE indicador_riesgo_region (
            id_indicador SERIAL PRIMARY KEY,
            id_ubicacion INT REFERENCES cat_ubicacion(id_ubicacion),
            anio INT NOT NULL,
            total_tamizados INT NOT NULL DEFAULT 0,
            total_diabetes INT NOT NULL DEFAULT 0,
            pct_diabetes NUMERIC(5,2),
            generacion TIMESTAMP NOT NULL DEFAULT NOW(),
            UNIQUE (id_ubicacion, anio)
        )
        """,
        """
        CREATE TABLE indicador_riesgo_anio (
            id_indicador SERIAL PRIMARY KEY,
            anio INT NOT NULL UNIQUE,
            total_tamizados INT NOT NULL DEFAULT 0,
            total_prediabetes INT NOT NULL DEFAULT 0,
            total_diabetes INT NOT NULL DEFAULT 0,
            glucosa_promedio NUMERIC(8,2),
            hba1c_promedio NUMERIC(5,2),
            generacion TIMESTAMP NOT NULL DEFAULT NOW()
        )
        """,
        """
        CREATE TABLE cola_etl (
            id_cola SERIAL PRIMARY KEY,
            tipo_evento VARCHAR(60) NOT NULL,
            payload JSONB,
            estado VARCHAR(30) DEFAULT 'pendiente',
            intentos INT DEFAULT 0,
            created_at TIMESTAMP NOT NULL DEFAULT NOW(),
            processed_at TIMESTAMP
        )
        """,
    ]
    for s in stmts:
        run(cur, s)
    print(f"  OK {len(stmts)} tablas analitica bridge")


def seed_catalogos(cur):
    print("Sembrando catalogos...")

    def upsert_many(table, cols, rows):
        placeholders = ",".join(["%s"] * len(cols))
        col_list = ",".join(cols)
        # simple insert ignore via ON CONFLICT on codigo when present
        if "codigo" in cols:
            sql = (
                f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) "
                f"ON CONFLICT (codigo) DO NOTHING"
            )
        else:
            sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) ON CONFLICT DO NOTHING"
        execute_batch(cur, sql, rows, page_size=200)

    upsert_many(
        "cat_genero",
        ["codigo", "nombre"],
        [("Male", "Masculino"), ("Female", "Femenino"), ("Other", "Otro")],
    )
    upsert_many(
        "cat_raza",
        ["codigo", "nombre"],
        [
            ("AfricanAmerican", "African American"),
            ("Asian", "Asian"),
            ("Caucasian", "Caucasian"),
            ("Hispanic", "Hispanic"),
            ("Other", "Other"),
        ],
    )
    upsert_many(
        "cat_tabaquismo",
        ["codigo", "nombre"],
        [
            ("No Info", "Sin información"),
            ("current", "Fumador actual"),
            ("ever", "Alguna vez"),
            ("former", "Exfumador"),
            ("never", "Nunca"),
            ("not current", "No actual"),
        ],
    )
    upsert_many(
        "cat_rango_edad",
        ["codigo", "nombre", "edad_min", "edad_max"],
        [
            ("NINO", "Niño/Adolescente", 0, 17),
            ("JOVEN", "Adulto Joven", 18, 35),
            ("ADULTO", "Adulto", 36, 59),
            ("MAYOR", "Adulto Mayor", 60, 120),
        ],
    )
    upsert_many(
        "cat_nivel_glucosa",
        ["codigo", "nombre", "valor_min", "valor_max"],
        [
            ("NORMAL", "Normal", 0, 99),
            ("PRE", "Prediabetes", 100, 125),
            ("DM", "Diabetes", 126, 199),
            ("SEVERA", "Diabetes Severa", 200, 999),
        ],
    )
    upsert_many(
        "cat_nivel_bmi",
        ["codigo", "nombre", "valor_min", "valor_max"],
        [
            ("BAJO", "Bajo Peso", 0, 18.4),
            ("NORMAL", "Normal", 18.5, 24.9),
            ("SOBRE", "Sobrepeso", 25, 29.9),
            ("OBES", "Obesidad", 30, 999),
        ],
    )
    upsert_many(
        "cat_nivel_hba1c",
        ["codigo", "nombre", "valor_min", "valor_max"],
        [
            ("NORMAL", "Normal", 0, 5.6),
            ("PRE", "Prediabetes", 5.7, 6.4),
            ("DM", "Diabetes", 6.5, 999),
        ],
    )
    upsert_many(
        "cat_tipo_diabetes",
        ["codigo", "nombre", "descripcion"],
        [
            ("NONE", "Sin Diabetes", "Sin diagnóstico"),
            ("PRE", "Prediabetes", "Glucosa elevada"),
            ("T2", "Diabetes Tipo 2", "Resistencia a insulina"),
            ("T1", "Diabetes Tipo 1", "Autoinmune"),
        ],
    )
    upsert_many(
        "cat_tipo_diagnostico",
        ["codigo", "nombre"],
        [
            ("PRI", "Principal"),
            ("SEC", "Secundario"),
            ("PRES", "Presuntivo"),
            ("CONF", "Confirmado"),
        ],
    )
    upsert_many(
        "cat_categoria_riesgo",
        ["codigo", "nombre", "color_hex"],
        [
            ("BAJO", "Riesgo bajo", "#00ff88"),
            ("MEDIO", "Riesgo medio", "#ffc800"),
            ("ALTO", "Riesgo alto", "#ff6b35"),
            ("CRITICO", "Riesgo crítico", "#ff4444"),
        ],
    )
    upsert_many(
        "cat_especialidad",
        ["codigo", "nombre"],
        [
            ("ENDO", "Endocrinología"),
            ("MI", "Medicina Interna"),
            ("MG", "Medicina General"),
            ("CARD", "Cardiología"),
            ("NUTRI", "Nutrición"),
        ],
    )
    upsert_many(
        "cat_tipo_sangre",
        ["codigo", "nombre"],
        [
            ("A+", "A positivo"),
            ("A-", "A negativo"),
            ("B+", "B positivo"),
            ("B-", "B negativo"),
            ("AB+", "AB positivo"),
            ("AB-", "AB negativo"),
            ("O+", "O positivo"),
            ("O-", "O negativo"),
        ],
    )
    upsert_many(
        "cat_estado_civil",
        ["codigo", "nombre"],
        [
            ("SOL", "Soltero/a"),
            ("CAS", "Casado/a"),
            ("DIV", "Divorciado/a"),
            ("VIU", "Viudo/a"),
            ("UNI", "Unión libre"),
        ],
    )
    upsert_many(
        "cat_via_administracion",
        ["codigo", "nombre"],
        [
            ("ORAL", "Oral"),
            ("IV", "Intravenosa"),
            ("SC", "Subcutánea"),
            ("IM", "Intramuscular"),
            ("TOP", "Tópica"),
        ],
    )
    upsert_many(
        "cat_unidad_medida",
        ["codigo", "nombre"],
        [
            ("MG", "Miligramos"),
            ("ML", "Mililitros"),
            ("UI", "Unidades internacionales"),
            ("MGDL", "mg/dL"),
            ("PCT", "%"),
            ("KGM2", "kg/m²"),
        ],
    )
    upsert_many(
        "cat_tipo_examen_lab",
        ["codigo", "nombre", "area"],
        [
            ("GLU", "Glucosa en ayunas", "Química"),
            ("HBA1C", "Hemoglobina glicosilada", "Química"),
            ("BMI", "Índice de masa corporal", "Antropometría"),
            ("LIP", "Perfil lipídico", "Química"),
            ("CREA", "Creatinina", "Química"),
        ],
    )
    upsert_many(
        "cat_parentesco",
        ["codigo", "nombre"],
        [
            ("PAD", "Padre"),
            ("MAD", "Madre"),
            ("HER", "Hermano/a"),
            ("CON", "Cónyuge"),
            ("HIJ", "Hijo/a"),
            ("OTR", "Otro"),
        ],
    )
    upsert_many(
        "cat_estado_cita",
        ["codigo", "nombre"],
        [
            ("PROG", "Programada"),
            ("CONF", "Confirmada"),
            ("ATEN", "Atendida"),
            ("CANC", "Cancelada"),
            ("NOAS", "No asistió"),
        ],
    )
    upsert_many(
        "cat_codigo_cie10",
        ["codigo", "descripcion", "categoria"],
        [
            ("E11", "Diabetes mellitus tipo 2", "Endocrino"),
            ("E10", "Diabetes mellitus tipo 1", "Endocrino"),
            ("R73.03", "Prediabetes", "Endocrino"),
            ("E66.9", "Obesidad", "Endocrino"),
            ("I10", "Hipertensión esencial", "Cardiovascular"),
            ("I25.9", "Cardiopatía isquémica", "Cardiovascular"),
        ],
    )

    # Ubicaciones desde parquet si existe
    if PARQUET.exists():
        import pandas as pd

        df = pd.read_parquet(PARQUET)
        locs = sorted(df["location"].dropna().unique().tolist())
        upsert_many(
            "cat_ubicacion",
            ["codigo", "nombre", "pais"],
            [(str(u)[:80], str(u), "USA") for u in locs],
        )
        print(f"  OK ubicaciones desde parquet: {len(locs)}")
    else:
        upsert_many(
            "cat_ubicacion",
            ["codigo", "nombre", "pais"],
            [("Unknown", "Desconocida", "USA")],
        )

    # Geografía mínima Ecuador + USA
    cur.execute(
        "INSERT INTO paises (codigo_iso, nombre) VALUES ('ECU','Ecuador'),('USA','Estados Unidos') "
        "ON CONFLICT (codigo_iso) DO NOTHING"
    )
    cur.execute("SELECT id_pais FROM paises WHERE codigo_iso='ECU'")
    id_ecu = cur.fetchone()[0]
    for cod, nom in [
        ("G", "Guayas"),
        ("P", "Pichincha"),
        ("A", "Azuay"),
        ("T", "Tungurahua"),
        ("M", "Manabí"),
    ]:
        cur.execute(
            "INSERT INTO provincias_estados (id_pais, codigo, nombre) VALUES (%s,%s,%s) "
            "ON CONFLICT (id_pais, codigo) DO NOTHING",
            (id_ecu, cod, nom),
        )

    # Especialidades / turnos / cargos seed
    for nombre, hi, hf in [
        ("Mañana", "07:00", "13:00"),
        ("Tarde", "13:00", "19:00"),
        ("Noche", "19:00", "07:00"),
    ]:
        cur.execute(
            "INSERT INTO turnos (nombre, hora_inicio, hora_fin) "
            "SELECT %s, %s::time, %s::time WHERE NOT EXISTS "
            "(SELECT 1 FROM turnos WHERE nombre=%s)",
            (nombre, hi, hf, nombre),
        )
    for cod, nom in [("ADM", "Administrativo"), ("ASI", "Asistencial"), ("TEC", "Técnico")]:
        cur.execute(
            "INSERT INTO cargos (codigo, nombre) VALUES (%s,%s) ON CONFLICT (codigo) DO NOTHING",
            (cod, nom),
        )

    # Medicamentos semilla diabetes
    cur.execute("SELECT id_via FROM cat_via_administracion WHERE codigo='ORAL'")
    via_oral = cur.fetchone()[0]
    cur.execute("SELECT id_via FROM cat_via_administracion WHERE codigo='SC'")
    via_sc = cur.fetchone()[0]
    cur.execute("SELECT id_unidad FROM cat_unidad_medida WHERE codigo='MG'")
    u_mg = cur.fetchone()[0]
    cur.execute("SELECT id_unidad FROM cat_unidad_medida WHERE codigo='UI'")
    u_ui = cur.fetchone()[0]
    meds = [
        ("MET500", "Metformina", "Glucophage", via_oral, u_mg, "500 mg"),
        ("INSGLA", "Insulina glargina", "Lantus", via_sc, u_ui, "100 UI/ml"),
        ("GLI5", "Glibenclamida", "Daonil", via_oral, u_mg, "5 mg"),
        ("SITA", "Sitagliptina", "Januvia", via_oral, u_mg, "100 mg"),
        ("EMPA", "Empagliflozina", "Jardiance", via_oral, u_mg, "10 mg"),
    ]
    for row in meds:
        cur.execute(
            "INSERT INTO medicamentos (codigo, nombre_generico, nombre_comercial, id_via, id_unidad, concentracion) "
            "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (codigo) DO NOTHING",
            row,
        )

    # Permisos básicos
    for cod, nom, mod in [
        ("PAC_VER", "Ver pacientes", "pacientes"),
        ("PAC_EDIT", "Editar pacientes", "pacientes"),
        ("LAB_ORD", "Ordenar laboratorio", "laboratorio"),
        ("RX_EMIT", "Emitir recetas", "farmacia"),
        ("FAC_VER", "Ver facturas", "facturacion"),
        ("AUD_VER", "Ver auditoría", "seguridad"),
    ]:
        cur.execute(
            "INSERT INTO permisos (codigo, nombre, modulo) VALUES (%s,%s,%s) ON CONFLICT (codigo) DO NOTHING",
            (cod, nom, mod),
        )

    print("  OK catalogos y semillas basicas")


def _map_lookup(cur, table):
    pk = {
        "cat_genero": "id_genero",
        "cat_raza": "id_raza",
        "cat_ubicacion": "id_ubicacion",
        "cat_tabaquismo": "id_tabaquismo",
        "cat_nivel_glucosa": "id_nivel_glucosa",
        "cat_nivel_bmi": "id_nivel_bmi",
        "cat_nivel_hba1c": "id_nivel_hba1c",
        "cat_tipo_diabetes": "id_tipo_diabetes",
        "cat_categoria_riesgo": "id_categoria_riesgo",
    }[table]
    cur.execute(f"SELECT codigo, {pk} FROM {table}")
    return {r[0]: r[1] for r in cur.fetchall()}


def seed_pacientes_desde_parquet(cur, limite=800):
    """Importa muestra del dataset como pacientes + tamizaje (semilla)."""
    if not PARQUET.exists():
        print("AVISO: no hay dataset/diabetes.parquet; se omite semilla de pacientes.")
        return

    import pandas as pd
    import numpy as np

    print(f"Sembrando pacientes/tamizaje desde parquet (max {limite})...")
    cur.execute("SELECT COUNT(*) FROM pacientes")
    if cur.fetchone()[0] > 0:
        print("  pacientes ya existen; no se reimporta (idempotente).")
        return

    df = pd.read_parquet(PARQUET)
    if "race_africanamerican" in df.columns:
        df = df.rename(columns={"race_africanamerican": "race_african_american"})
    df = df.head(limite).copy()

    gen = _map_lookup(cur, "cat_genero")
    raza = _map_lookup(cur, "cat_raza")
    ubi = _map_lookup(cur, "cat_ubicacion")
    tab = _map_lookup(cur, "cat_tabaquismo")
    nglu = _map_lookup(cur, "cat_nivel_glucosa")
    nbmi = _map_lookup(cur, "cat_nivel_bmi")
    nhba = _map_lookup(cur, "cat_nivel_hba1c")
    tdiab = _map_lookup(cur, "cat_tipo_diabetes")
    ries = _map_lookup(cur, "cat_categoria_riesgo")

    def nivel_glucosa(v):
        v = int(v)
        if v < 100:
            return nglu["NORMAL"]
        if v < 126:
            return nglu["PRE"]
        if v < 200:
            return nglu["DM"]
        return nglu["SEVERA"]

    def nivel_bmi(v):
        v = float(v)
        if v < 18.5:
            return nbmi["BAJO"]
        if v < 25:
            return nbmi["NORMAL"]
        if v < 30:
            return nbmi["SOBRE"]
        return nbmi["OBES"]

    def nivel_hba1c(v):
        v = float(v)
        if v < 5.7:
            return nhba["NORMAL"]
        if v < 6.5:
            return nhba["PRE"]
        return nhba["DM"]

    def tipo_diabetes(diabetes, hba, glu):
        if int(diabetes) == 0 and float(hba) < 5.7 and int(glu) < 100:
            return tdiab["NONE"]
        if int(diabetes) == 0:
            return tdiab["PRE"]
        return tdiab["T2"]

    def categoria_riesgo(diabetes, glu, hba):
        if int(glu) >= 200 or float(hba) >= 8:
            return ries["CRITICO"]
        if int(diabetes) == 1 or int(glu) >= 126 or float(hba) >= 6.5:
            return ries["ALTO"]
        if int(glu) >= 100 or float(hba) >= 5.7:
            return ries["MEDIO"]
        return ries["BAJO"]

    def raza_id(row):
        for col, code in [
            ("race_african_american", "AfricanAmerican"),
            ("race_asian", "Asian"),
            ("race_caucasian", "Caucasian"),
            ("race_hispanic", "Hispanic"),
            ("race_other", "Other"),
        ]:
            if col in row and int(row[col] or 0) == 1:
                return raza.get(code)
        return raza.get("Other")

    cur.execute("SELECT id_clinica FROM clinicas ORDER BY id_clinica")
    clinicas = [r[0] for r in cur.fetchall()] or [1]
    cur.execute("SELECT id_medico FROM medicos ORDER BY id_medico")
    medicos = [r[0] for r in cur.fetchall()] or [1]

    NOMBRES_M = [
        "Carlos", "Luis", "Jorge", "Andrés", "Diego", "Miguel", "José", "Pedro",
        "Fernando", "Ricardo", "Eduardo", "Daniel", "Sebastián", "Mateo", "Gabriel",
    ]
    NOMBRES_F = [
        "María", "Ana", "Patricia", "Laura", "Carmen", "Sofía", "Valentina", "Camila",
        "Andrea", "Elena", "Lucía", "Paula", "Gabriela", "Isabella", "Daniela",
    ]
    APELLIDOS = [
        "García", "Rodríguez", "Martínez", "López", "González", "Pérez", "Sánchez",
        "Ramírez", "Torres", "Flores", "Vargas", "Castro", "Romero", "Herrera",
        "Morales", "Ortiz", "Jiménez", "Ruiz", "Mendoza", "Navarro",
    ]

    rng = np.random.default_rng(42)
    insertados = 0

    for idx, row in df.iterrows():
        n = insertados + 1
        codigo = f"PAC-{n:06d}"
        gender = str(row.get("gender", "Male"))
        pool = NOMBRES_F if gender.lower().startswith("f") else NOMBRES_M
        nombres = pool[(n - 1) % len(pool)]
        apellidos = (
            f"{APELLIDOS[(n - 1) % len(APELLIDOS)]} "
            f"{APELLIDOS[(n * 3) % len(APELLIDOS)]}"
        )
        id_genero = gen.get(gender, gen.get("Male"))
        id_raza = raza_id(row)
        id_ubi = ubi.get(str(row.get("location")), next(iter(ubi.values())))
        id_tab = tab.get(str(row.get("smoking_history")), tab.get("No Info"))
        id_clinica = int(clinicas[n % len(clinicas)])
        id_medico = int(medicos[n % len(medicos)])
        age = float(row.get("age", 40))
        bmi = float(row.get("bmi", 25))
        # column name variants
        hba = float(row.get("hba1c_level", row.get("hbA1c_level", 5.5)))
        glu = int(row.get("blood_glucose_level", 100))
        hyp = int(row.get("hypertension", 0))
        heart = int(row.get("heart_disease", 0))
        diab = int(row.get("diabetes", 0))
        year = int(row.get("year", 2020))

        cur.execute(
            """
            INSERT INTO pacientes (
                codigo_paciente, nombres, apellidos, fecha_nacimiento,
                id_genero, id_raza, id_ubicacion, id_clinica,
                activo, origen_tamizaje, id_registro_tamizaje
            ) VALUES (
                %s,%s,%s, CURRENT_DATE - (%s || ' years')::interval,
                %s,%s,%s,%s, TRUE, TRUE, %s
            ) RETURNING id_paciente
            """,
            (
                codigo,
                nombres,
                apellidos,
                int(age),
                id_genero,
                id_raza,
                id_ubi,
                id_clinica,
                n,
            ),
        )
        id_paciente = cur.fetchone()[0]

        numero_hc = f"HC-{n:06d}"
        cur.execute(
            """
            INSERT INTO historias_clinicas (
                id_paciente, numero_historia, id_clinica, id_medico_titular, resumen
            ) VALUES (%s,%s,%s,%s,%s) RETURNING id_historia
            """,
            (
                id_paciente,
                numero_hc,
                id_clinica,
                id_medico,
                "Historia abierta desde semilla de tamizaje diabetes.",
            ),
        )
        id_historia = cur.fetchone()[0]

        cur.execute(
            """
            INSERT INTO signos_vitales (
                id_historia, peso_kg, talla_cm, frecuencia_cardiaca, temperatura
            ) VALUES (%s,%s,%s,%s,%s)
            """,
            (
                id_historia,
                round(bmi * ((1.65) ** 2), 1),  # peso estimado talla 1.65
                165.0,
                int(rng.integers(60, 100)),
                round(float(rng.uniform(36.2, 37.2)), 1),
            ),
        )

        cur.execute(
            """
            INSERT INTO habitos_paciente (id_paciente, id_tabaquismo, actividad_fisica)
            VALUES (%s,%s,%s)
            """,
            (id_paciente, id_tab, "No registrada"),
        )

        id_tipo = tipo_diabetes(diab, hba, glu)
        cur.execute(
            """
            INSERT INTO diagnosticos (
                id_historia, id_tipo_diagnostico, id_cie10, id_tipo_diabetes,
                descripcion, es_principal, id_medico
            )
            SELECT %s,
                   (SELECT id_tipo_diagnostico FROM cat_tipo_diagnostico WHERE codigo='PRI'),
                   (SELECT id_cie10 FROM cat_codigo_cie10 WHERE codigo=%s),
                   %s, %s, TRUE, %s
            """,
            (
                id_historia,
                "E11" if diab == 1 else ("R73.03" if hba >= 5.7 or glu >= 100 else "E11"),
                id_tipo,
                "Diagnóstico derivado de tamizaje semilla",
                id_medico,
            ),
        )

        cur.execute(
            """
            INSERT INTO tamizaje_diabetes (
                id_paciente, fecha_tamizaje, edad, bmi, hba1c, glucosa,
                hypertension, heart_disease, diabetes, anio_registro,
                id_genero, id_raza, id_ubicacion, id_tabaquismo,
                id_nivel_glucosa, id_nivel_bmi, id_nivel_hba1c,
                id_tipo_diabetes, id_categoria_riesgo, id_clinica, id_medico, fuente
            ) VALUES (
                %s, make_date(%s,1,1), %s,%s,%s,%s,
                %s,%s,%s,%s,
                %s,%s,%s,%s,
                %s,%s,%s,
                %s,%s,%s,%s, 'dataset_semilla'
            )
            """,
            (
                id_paciente,
                year,
                age,
                bmi,
                hba,
                glu,
                hyp,
                heart,
                diab,
                year,
                id_genero,
                id_raza,
                id_ubi,
                id_tab,
                nivel_glucosa(glu),
                nivel_bmi(bmi),
                nivel_hba1c(hba),
                id_tipo,
                categoria_riesgo(diab, glu, hba),
                id_clinica,
                id_medico,
            ),
        )

        # contacto emergencia sintético (1 de cada 5)
        if n % 5 == 0:
            cur.execute(
                """
                INSERT INTO contactos_emergencia (id_paciente, nombre, id_parentesco, telefono, es_principal)
                SELECT %s, %s,
                       (SELECT id_parentesco FROM cat_parentesco WHERE codigo='CON'),
                       %s, TRUE
                """,
                (id_paciente, f"Contacto {n}", f"09{n:08d}"[:10]),
            )

        insertados += 1

    print(f"  OK pacientes/historias/tamizajes insertados: {insertados}")


def contar_tablas(cur):
    cur.execute(
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_schema='public' AND table_type='BASE TABLE'"
    )
    return cur.fetchone()[0]


def main():
    from guardia_bd import exigir_base_desechable
    exigir_base_desechable(DB_CONFIG, "init_hospital.py (DROP TABLE ... CASCADE)")
    print("Inicializando esquema hospitalario DiabetCare (PostgreSQL)...")
    try:
        conn = connect()
    except Exception as e:
        print(f"ERROR conectando a PostgreSQL: {e}")
        sys.exit(1)

    try:
        with conn.cursor() as cur:
            # asegurar operativo existe
            cur.execute("SELECT to_regclass('public.usuarios')")
            if cur.fetchone()[0] is None:
                print("ERROR: primero ejecuta python init_operativo.py")
                sys.exit(1)

            antes = contar_tablas(cur)
            crear_catalogos(cur)
            crear_nucleo_paciente(cur)
            crear_personal_ampliado(cur)
            crear_laboratorio(cur)
            crear_farmacia(cur)
            crear_geografia(cur)
            crear_seguros(cur)
            crear_auditoria(cur)
            crear_analitica_bridge(cur)
            conn.commit()

            seed_catalogos(cur)
            conn.commit()

            seed_pacientes_desde_parquet(cur, limite=800)
            conn.commit()

            despues = contar_tablas(cur)
            cur.execute("SELECT COUNT(*) FROM pacientes")
            n_pac = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM tamizaje_diabetes")
            n_tam = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM historias_clinicas")
            n_hc = cur.fetchone()[0]

        print("\nListo.")
        print(f"  Tablas public antes: {antes}")
        print(f"  Tablas public ahora: {despues}")
        print(f"  Pacientes: {n_pac}")
        print(f"  Historias clinicas: {n_hc}")
        print(f"  Tamizajes: {n_tam}")
        print("  ClickHouse analitico sigue igual (diabetes_clinical).")
        print("  Siguiente: pantallas /historias en Flask.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
