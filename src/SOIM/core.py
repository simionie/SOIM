import time
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from multiprocessing import Process, Value, get_context
from os import environ
from pathlib import Path

from rich.console import Console
from rich.panel import Panel

# from SOIM.lib.classes import Product, Timeline
# from SOIM.lib.console import console
from SOIM.lib.IO_functions import *
from SOIM.lib.utility import MSG, appendHOR, eprint, lprint, print_dic, soimExit, wprint
from SOIM.lib.Verify_DarkSide import Verify_DarkSide
from SOIM.SOIM_simulation import SOIM_simulation, SOIM_simulationFOOTPRINT, listproducts
from SOIM.lib.classes import has_print_mode_bc,has_print_mode_bs


def main(
    name: str, project: Path, output_folder: Path, suppress: bool, *, executor=None, workers=1
):
    starttime = time.time()
    project = Path(project).absolute()
    # MICHELE: senza -o i risultati vanno nella cartella del progetto (come soim-starter)
    if output_folder is None:                                                    # ← NUOVO
        output_folder = project                                                  # ← NUOVO
    # MICHELE: suppress=True perché la console non è ancora rediretta sul file
    path_log = checkPrjFolder(name, output_folder, 'logs', True)                 # ← NUOVO
    # MICHELE: secondo file di log per l'output del terminale
    terminal_log = path_log / "terminal-log.txt"                                 # ← NUOVO
    with open(terminal_log, "w", encoding="utf-8") as terminal_fh:               # ← NUOVO
        console.file = terminal_fh                                               # ← NUOVO
        try:                                                                     # ← NUOVO
            console.print(f"{MSG.INFO} -{name}- Detected the folder logs")       # ← NUOVO

            nowstr = time.strftime("%Y%m%d-%H%M%S")
            # TODO: guardare per il log
            environ[f'SOIM_LOG'] = path_log.joinpath(f"log_{nowstr}.txt").as_posix()

            PATH_RESULTS = checkPrjFolder(name, output_folder, 'results',suppress)
            # PATFILE = checkPrjTxtItem(name, project, 'paths', 'yml')
            INSFILE = checkPrjTxtItem(name, project, 'instruments', 'yml', suppress)
            TIMFILE = checkPrjTxtItem(name, project, 'timeline', 'txt', suppress)
            SCEFILE = checkPrjTxtItem(name, project, 'scenario', 'yml', suppress)
            PROFILE = checkPrjTxtItem(name, project, 'products', 'csv', suppress)
            log_file=path_log.joinpath(f"{name}_output.log")
            # SpiceReaded = checkPathFile(PATFILE)
            # if SpiceReaded:
            InstFK = LoadInstrumentFile(INSFILE,log_file)
            Scenario = LoadScenarioFile(SCEFILE, log_file)
            Scenario['Instruments'] = InstFK
            Timelines = LoadTimingFile(TIMFILE,log_file)
            Products = LoadProductsFile(PROFILE, Scenario,log_file)
            Products, InstrUsed = VelidateProducts( Products,log_file)  # controllare gerarchia
            if 'shapefile' in [x.name.lower() for x in Products]:
                FOOTPRINT = True
                Products.pop(-1)
            else:
                FOOTPRINT = False
            SAVE_SHAPEFILE=has_print_mode_bs(Products)
            SAVE_CSV_FILE=has_print_mode_bc(Products)



            SEC_OF_OVERSAMPLING = 60
            lprint("Verifing Timelines INPUT: "+str(len(Timelines)),log_file)
            lprint(f"Verifing DarkSide",log_file)
            Timelines_DaySide = Verify_DarkSide(Timelines, Scenario, Products, SEC_OF_OVERSAMPLING,log_file)
            lprint(f"Verifing Timelines OUTPUT: {len(Timelines_DaySide)}",log_file)

            if (FOOTPRINT):
                # old version to simulate only fooprints
                SOIM_simulationFOOTPRINT(
                    Timelines_DaySide, nowstr, Scenario, Products, PATH_RESULTS,log_file)  # simulazione
            else:
                # Version complete to simlate a list of timelines and save the,
                MERGE_TIMELINES = True

                SOIM_simulation(
                    Timelines_DaySide,
                    nowstr,
                    Scenario,
                    Products,
                    PATH_RESULTS,
                    MERGE_TIMELINES,
                    SAVE_SHAPEFILE, 
                    SAVE_CSV_FILE,
                    ANTI_MERIDAN=False,
                    DAYSIDE=False,
                    log_file=log_file,
                    executor=executor,
                    workers=workers,
                )

            time_end = time.time()-starttime
            wprint(':Time required '+str(time_end)+' s')
            # soimExit(error=False)
        finally:                                                                 # ← NUOVO
            console.file = None  # la console torna a scrivere sul terminale     # ← NUOVO

def results_callback(results):
    for item in results:
        console.print(f"{MSG.INFO}{item} completed.")


def worker_plan(project_count, workers):
    """Return the scheduling mode and initial worker allocation."""
    if workers < 1:
        raise ValueError("workers must be at least 1")
    if project_count < 1:
        return "empty", []
    if workers < project_count:
        return "batched", [1] * project_count
    if workers == project_count:
        return "balanced", [1] * project_count
    quotient, remainder = divmod(workers, project_count)
    if remainder == 0:
        return "balanced", [quotient] * project_count
    return "adaptive", [workers - project_count + 1, *([1] * (project_count - 1))]


def worker_count(workers):
    """Read either a fixed worker count or a shared multiprocessing value."""
    return max(1, int(workers.value if hasattr(workers, "value") else workers))


def rebalance_workers(limits, active, total_workers):
    """Give every active project one worker and the surplus to the first one."""
    active = sorted(active)
    if not active:
        return
    for index in active:
        limits[index].value = 1
    limits[active[0]].value = total_workers - len(active) + 1


def core_soim(project_list: dict, latest, kernel_folder, output_folder, suppress=False, workers=1):
    console=Console(record=True,width=80)
    console.print(tuple(project_list.values()))
    if not project_list:
        console.print(f"{MSG.WARNING} No projects to run")
        return
    if len(project_list) == 1:
        (name, project), = project_list.items()
        readSK_run((name, project, latest, kernel_folder, output_folder, suppress), workers)
        return

    projects = [
        (name, project, latest, kernel_folder, output_folder, suppress)
        for name, project in project_list.items()
    ]
    mode, allocations = worker_plan(len(projects), workers)
    if mode == "batched":
        console.print(
            f"{MSG.WARNING} {workers} workers for {len(projects)} projects: "
            f"projects will run in batches of {workers}."
        )
    elif mode == "adaptive":
        console.print(
            f"{MSG.INFO} Adaptive allocation: {allocations}; surplus workers "
            "move to the next active project when one completes."
        )
    else:
        console.print(f"{MSG.INFO} Workers per project: {allocations[0]}")

    limits = (
        [Value("i", allocation) for allocation in allocations]
        if mode == "adaptive"
        else allocations
    )
    capacities = [workers if mode == "adaptive" else value for value in allocations]
    pending = deque(range(len(projects)))
    active = {}
    max_active = workers if mode == "batched" else len(projects)

    while pending or active:
        while pending and len(active) < max_active:
            index = pending.popleft()
            process = Process(
                target=readSK_run,
                args=(projects[index], limits[index], capacities[index]),
            )
            process.start()
            active[index] = process

        completed = [index for index, process in active.items() if not process.is_alive()]
        if not completed:
            time.sleep(0.05)
            continue

        failures = []
        for index in completed:
            process = active.pop(index)
            process.join()
            if process.exitcode:
                failures.append(projects[index][0])
        if failures:
            for process in active.values():
                process.terminate()
                process.join()
            raise RuntimeError(f"SOIM project process failed: {', '.join(failures)}")
        if mode == "adaptive":
            rebalance_workers(limits, active, workers)


def load_metakernel(metakernel, kernel_folder):
    from planetary_coverage import MetaKernel
    from planetary_coverage.spice import SpicePool, kernel_parser

    if kernel_folder is not None:
        MetaKernel(metakernel, kernels=kernel_folder, load_kernels=True)
        return

    path = Path(metakernel).expanduser().absolute()
    _, data = kernel_parser(path)
    path_values = data.get("PATH_VALUES", [])
    overrides = {}
    for symbol, value in zip(data.get("PATH_SYMBOLS", []), path_values, strict=True):
        kernel_path = Path(value).expanduser()
        if not kernel_path.is_absolute():
            kernel_path = (path.parent / kernel_path).resolve()
        if str(kernel_path) != value:
            overrides[symbol] = kernel_path

    mk = MetaKernel(path, **overrides)
    if overrides and len(path_values) > 1:
        # MetaKernel's text writer only substitutes single-value PATH_VALUES.
        SpicePool.add(mk.kernels, purge=True)
    else:
        mk.load_kernels()


def timeline_worker_pool(workers, metakernel, kernel_folder, capacity=None):
    """Make each worker load the same SPICE kernels as the parent."""
    capacity = worker_count(workers) if capacity is None else capacity
    if capacity == 1:
        return nullcontext()
    return ProcessPoolExecutor(
        max_workers=capacity,
        mp_context=get_context("spawn"),
        initializer=load_metakernel,
        initargs=(metakernel, kernel_folder),
    )


def readSK_run(elem, workers=1, capacity=None):
    name, project, metakernel, kernel_folder, output_folder, suppress = elem
    console.print(name)
    load_metakernel(metakernel, kernel_folder)
    pool = (
        timeline_worker_pool(workers, metakernel, kernel_folder)
        if capacity is None
        else timeline_worker_pool(workers, metakernel, kernel_folder, capacity)
    )
    with pool as executor:
        main(name, project, output_folder, suppress, executor=executor, workers=workers)
    console.print(f"{MSG.INFO} Task {name} ended")
