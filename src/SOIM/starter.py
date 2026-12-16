"""Command-line entry point for running a single SOIM project."""

import time
from os import environ, process_cpu_count
from pathlib import Path

import humanize
import rich_click as click

from SOIM.cli import CONTEXT_SETTINGS, load_config, prepare_metakernel

# MICHELE2: lo starter usa lo stesso percorso di "soim run" (core_soim)
from SOIM.core import core_soim  # ← NUOVO


@click.command(context_settings=CONTEXT_SETTINGS)
@click.option(
    "-p", "--project", metavar="PROJ", help="Project directory.", default="my_project"
)
@click.option(
    "-n",
    "--name",
    default="my_project_results",
    show_default=True,
    help="Name of the output directory inside the project.",
)
@click.option(
    "--config",
    type=click.Path(path_type=Path),
    help="TOML configuration file. Defaults to soim.toml when present.",
)
@click.option(
    "--metakernel",
    type=click.Path(path_type=Path),
    help="Use a local SPICE metakernel and its configured kernel paths.",
)
@click.option(
    "-k",
    "--kernel",
    "kernel_folder",
    default="kernels",
    help="Kernel folder for the ESA metakernel.",
)
@click.option(
    "--dayside/--no-dayside",
    default=False,
    show_default=True,
    help="Restrict the simulation to sunlit acquisitions.",
)
@click.option(
    "-s",
    "--show-debug",
    is_flag=True,
    help="Show additional warning and debug messages.",
)
@click.option(
    "--workers",
    type=click.IntRange(min=1),
    default=max(1, (process_cpu_count() or 1) - 1),
    show_default=True,
    help="Worker processes for long timelines.",
)
def main(
    project,
    name,
    config,
    metakernel,
    kernel_folder,
    dayside,
    workers,
    show_debug=False,
):
    """Run a single project and export its CSV and footprint shapefile."""
    # MICHELE2: soim-starter e' ora "soim run" applicato a un solo progetto: chiama lo
    #   stesso core_soim (core.py), cosi' ogni correzione vale per entrambi. Prima lo
    #   starter rifaceva a mano lettura dei file e simulazione (percorso diverso da run).
    #   Restano uguali: cartella dei risultati <progetto>/<name> (logs e results),
    #   opzioni, metakernel da --metakernel / soim.toml. Cambia il nome del log
    #   (<name>_output.log come in run) e un errore ora termina con codice 1 e il
    #   messaggio "Project <name> failed". --dayside non e' usato (come prima):
    #   decide DayMode in scenario_Dic.yml
    started = time.perf_counter()                                                # ← NUOVO
    config_file, settings = load_config(config)                                  # ← NUOVO
    metakernel, kernel_folder = prepare_metakernel(                              # ← NUOVO
        config_file, settings, metakernel, kernel_folder                         # ← NUOVO
    )                                                                            # ← NUOVO
    previous_debug = environ.get("SOIM_DEBUG")
    environ["SOIM_DEBUG"] = "1" if show_debug else "0"
    try:
        failed = core_soim(
            {name: project},
            metakernel,
            kernel_folder,
            Path(project),
            suppress=False,
            workers=workers,
        )
    finally:
        if previous_debug is None:
            environ.pop("SOIM_DEBUG", None)
        else:
            environ["SOIM_DEBUG"] = previous_debug
    terminal_log = Path(project) / name / "logs" / "terminal-log.log"            # ← NUOVO
    elapsed = humanize.precisedelta(time.perf_counter() - started)
    click.echo(f"Terminal log saved in: {terminal_log}")                # ← NUOVO
    click.echo(f"Total elapsed time: {elapsed}")
    if failed:                                                                   # ← NUOVO
        raise SystemExit(1)                                                      # ← NUOVO


if __name__ == "__main__":
    main()


