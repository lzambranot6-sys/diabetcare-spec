"""Ejecuta pytest, guarda resultados y genera el Word GA-16."""

from __future__ import annotations
if __package__ in (None, ""):  # ejecución directa (python docs/generadores/run_plan_pruebas.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS_JSON = ROOT / "plan_pruebas_resultados.json"


def prepare_env() -> None:
    print("Preparando PostgreSQL (migraciones)...")
    subprocess.run([sys.executable, str(ROOT / "prepare_test_env.py")], cwd=ROOT, check=False)


def run_pytest() -> dict:
    junit = ROOT / "plan_pruebas_junit.xml"
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "tests/",
        "-q",
        "--tb=no",
        "-ra",
        f"--junitxml={junit}",
    ]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    stdout = proc.stdout + proc.stderr

    tests = {}
    passed = failed = skipped = 0
    if junit.is_file():
        import xml.etree.ElementTree as ET

        root = ET.parse(junit).getroot()
        for suite in root.findall(".//testsuite"):
            passed += int(suite.get("tests", 0)) - int(suite.get("failures", 0)) - int(suite.get("errors", 0)) - int(suite.get("skipped", 0))
            failed += int(suite.get("failures", 0)) + int(suite.get("errors", 0))
            skipped += int(suite.get("skipped", 0))
        for case in root.iter("testcase"):
            name = case.get("name", "")
            if case.find("failure") is not None or case.find("error") is not None:
                tests[name] = "FALLÓ"
            elif case.find("skipped") is not None:
                tests[name] = "Omitido"
            else:
                tests[name] = "OK"

    return {
        "summary": {
            "fecha": datetime.now().isoformat(timespec="seconds"),
            "exit_code": proc.returncode,
            "total": passed + failed + skipped,
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "raw_tail": stdout[-3000:],
        },
        "tests": tests,
    }


def main():
    prepare_env()
    print("Ejecutando pytest...")
    results = run_pytest()
    RESULTS_JSON.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Resultados: {RESULTS_JSON}")

    from generate_ga16_plan_pruebas import build_document

    path = build_document(results)
    print(f"Documento: {path}")
    print(results["summary"])
    return results["summary"]["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
