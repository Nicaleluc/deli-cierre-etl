"""Azure Functions para deli-cierre-etl.

Timers (horarios en UTC):

- cierre_diario : 09:00 (06:00 ART); análisis de tickets resueltos.

El timer ejecuta el mismo CLI que se usa a mano, como subproceso, y toma un
lock de SQL Server: si la corrida anterior sigue viva, la nueva se omite.

No desplegar junto con otra Function App que ya corra este CLI: el lock tiene
otro nombre y las cargas se duplicarían.
"""

import logging
import os
import subprocess
import sys
from pathlib import Path

import azure.functions as func

from lock import with_lock

app = func.FunctionApp()
BASE = Path(__file__).parent


def _run(modulo: str, *args: str, ok_codes: tuple[int, ...] = (0,)) -> None:
    env = os.environ.copy()
    lib = BASE / ".python_packages" / "lib" / "site-packages"
    if lib.exists():
        env["PYTHONPATH"] = str(lib) + os.pathsep + env.get("PYTHONPATH", "")

    p = subprocess.run(
        [sys.executable, "-B", "-m", modulo, *args],
        cwd=BASE,
        capture_output=True,
        text=True,
        env=env,
    )
    if p.returncode not in ok_codes:
        detalle = (
            f"rc={p.returncode}\n"
            f"STDOUT:\n{(p.stdout or '')[-2000:]}\n"
            f"STDERR:\n{(p.stderr or '')[-2000:]}"
        )
        logging.error("Subproceso %s fallo: %s", modulo, detalle)
        raise RuntimeError(detalle)


@app.timer_trigger(
    schedule="0 0 9 * * *",
    arg_name="timer",
    run_on_startup=False,
    use_monitor=True,
)
def cierre_diario(timer: func.TimerRequest) -> None:
    """Analiza y carga los tickets resueltos sin análisis (06:00 ART)."""
    with_lock(
        "cierre.diario",
        lambda: _run("cli.analizar_diario", "--aplicar"),
    )
