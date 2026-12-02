"""Command-line entry point for running a single SOIM project."""

import time
from os import process_cpu_count
from pathlib import Path

import humanize
import rich_click as click

from SOIM.cli import CONTEXT_SETTINGS, load_config, prepare_metakernel
from SOIM.core import load_metakernel, timeline_worker_pool
from SOIM.lib.console import console
from SOIM.lib.IO_functions import (
    LoadInstrumentFile,
    LoadProductsFile,
    LoadScenarioFile,
    LoadTimingFile,
    VelidateProducts,
    checkPrjFolder,
    checkPrjTxtItem,
)
from SOIM.lib.utility import MSG
from SOIM.lib.Verify_DarkSide import Verify_DarkSide
from SOIM.lib.classes import has_print_mode_bc,has_print_mode_bs
from SOIM.SOIM_simulation import SOIM_simulation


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
    "--workers",
    type=click.IntRange(min=1),
    default=max(1, (process_cpu_count() or 1) - 1),
    show_default=True,
    help="Worker processes for long timelines.",
)
def main(project, name, config, metakernel, kernel_folder, dayside, workers):
    """Run a single project and export its CSV and footprint shapefile."""
    started = time.perf_counter()
    # MICHELE: suppress=True perché la console non è ancora rediretta sul file
    log_folder = checkPrjFolder(name, project, "logs", True)            # ← NUOVO
    folder_name = Path(project).name
    # MICHELE: file di log con estensione .log invece di .txt
    log_file = log_folder / f"SOIM_log_{folder_name}{time.strftime('%Y%m%d-%H%M%S')}.log"  # ← NUOVO
    # MICHELE: secondo file di log per l'output del terminale (estensione .log invece di .txt)
    terminal_log = log_folder / "terminal-log.log"                      # ← NUOVO
    with open(terminal_log, "w", encoding="utf-8") as terminal_fh:      # ← NUOVO
        console.file = terminal_fh                                      # ← NUOVO
        try:                                                            # ← NUOVO
            console.print(f"{MSG.INFO} -{name}- Detected the folder logs")   # ← NUOVO
            results = checkPrjFolder(name, project, "results", False)
            instrument_file = checkPrjTxtItem(name, project, "instruments", "yml", False)
            timeline_file = checkPrjTxtItem(name, project, "timeline", "txt", False)
            scenario_file = checkPrjTxtItem(name, project, "scenario", "yml", False)
            product_file = checkPrjTxtItem(name, project, "products", "csv", False)

            config_file, settings = load_config(config)
            metakernel, kernel_folder = prepare_metakernel(
                config_file, settings, metakernel, kernel_folder
            )
            load_metakernel(metakernel, kernel_folder)

            scenario = LoadScenarioFile(scenario_file, log_file)
            DAYSIDE=(scenario['DayMode']=='DaySide')
            ANTI_MERIDAN=(scenario['Antimeridiam'])
            scenario["Instruments"] = LoadInstrumentFile(instrument_file, log_file)
            timelines = LoadTimingFile(timeline_file, log_file)
            products, _ = VelidateProducts(LoadProductsFile(product_file, scenario, log_file),log_file)
            # MICHELE: MODIFICATO PERCHE' LE DUE CHIAMATE SONO INVERTITE
            SAVE_CSV_FILE=has_print_mode_bc(products)                   # ← NUOVO
            SAVE_SHAPEFILE=has_print_mode_bs(products)                  # ← NUOVO
            # SAVE_SHAPEFILE=has_print_mode_bc(products)
            # SAVE_CSV_FILE=has_print_mode_bs(products)

            console.print(f"{MSG.INFO} Simulation outputs: CSV and footprint shapefile")
            # MICHELE: AGGIUNTA DI time.strftime("%Y%m%d-%H%M%S") PERCHE' SOIM_simulation lo vuole   # ← NUOVO
            with timeline_worker_pool(workers, metakernel, kernel_folder) as executor:
                SOIM_simulation(
                    timelines,
                    time.strftime("%Y%m%d-%H%M%S"),
                    scenario,
                    products,
                    results,
                    True,
                    SAVE_SHAPEFILE,
                    SAVE_CSV_FILE,
                    ANTI_MERIDAN,
                    DAYSIDE,
                    log_file,
                    executor=executor,
                    workers=workers,
                )
            # with timeline_worker_pool(workers, metakernel, kernel_folder) as executor:
            #         SOIM_simulation(
            #             timelines,
            #             time.strftime("%Y%m%d-%H%M%S"),
            #             scenario,
            #             products,
            #             results,
            #             True,
            #             SAVE_SHAPEFILE,
            #             SAVE_CSV_FILE,
            #             ANTI_MERIDAN,
            #             DAYSIDE,
            #             log_file,
            #             executor=executor,
            #             workers=workers,
            #         )
        finally:                                                        # ← NUOVO
            console.file = None  # la console torna a scrivere sul terminale  # ← NUOVO

    elapsed = humanize.precisedelta(time.perf_counter() - started)
    click.echo(f"Terminal log saved in: {terminal_log}")                # ← NUOVO
    click.echo(f"Total elapsed time: {elapsed}")


if __name__ == "__main__":
    main()


