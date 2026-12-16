# MICHELE: sys serve a run_task per il codice di uscita
import sys                                                                       # ← NUOVO
import time
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from multiprocessing import Process, Value, get_context
from os import environ
from pathlib import Path

# MICHELE: import per riportare gli errori con il prefisso [dataTora ERROR soim]
import rich_click as click                                                       # ← NUOVO
from rich.console import Console
from rich.markup import escape                                                   # ← NUOVO
from rich.panel import Panel

# from SOIM.lib.classes import Product, Timeline
# from SOIM.lib.console import console
from SOIM.lib.IO_functions import *
# MICHELE: aggiunto stamp (prefisso data ora soim per i messaggi [INFO])
from SOIM.lib.utility import MSG, appendHOR, eprint, lprint, print_dic, soimExit, stamp, wprint  # ← NUOVO
from SOIM.lib.Verify_DarkSide import Verify_DarkSide
# MICHELE2: frame dello spacecraft scelto nello scenario (SpacecraftFrame)
from SOIM.lib.spacecraft_frame import apply_spacecraft_frame                    # ← NUOVO
from SOIM.SOIM_simulation import SOIM_simulation, SOIM_simulationFOOTPRINT, listproducts
from SOIM.lib.classes import has_print_mode_bc,has_print_mode_bs


class _ConsoleTee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for stream in self.streams:
            stream.write(text)
        return len(text)

    def flush(self):
        for stream in self.streams:
            stream.flush()

    def isatty(self):
        return any(stream.isatty() for stream in self.streams if hasattr(stream, "isatty"))


def _console_output(terminal_log):
    if environ.get("SOIM_DEBUG") == "1":
        return _ConsoleTee(terminal_log, sys.stdout)
    return terminal_log


def main(
    # MICHELE: aggiunto projects = lista dei progetti da scrivere nel log del terminale
    name: str, project: Path, output_folder: Path, suppress: bool, *, executor=None, workers=1,  # ← NUOVO
    projects=None,                                                               # ← NUOVO
):
    starttime = time.time()
    project = Path(project).absolute()
    # MICHELE: senza -o i risultati vanno nella cartella del progetto (come soim-starter)
    if output_folder is None:                                                    # ← NUOVO
        output_folder = project                                                  # ← NUOVO
    # MICHELE: suppress=True perché la console non è ancora rediretta sul file
    path_log = checkPrjFolder(name, output_folder, 'logs', True)                 # ← NUOVO
    # MICHELE: secondo file di log per l'output del terminale (estensione .log invece di .txt)
    terminal_log = path_log / "terminal-log.log"                                 # ← NUOVO
    with open(terminal_log, "w", encoding="utf-8") as terminal_fh:               # ← NUOVO
        console.file = _console_output(terminal_fh)
        try:                                                                     # ← NUOVO
            console.print(f"{MSG.INFO} -{name}- Detected the folder logs")       # ← NUOVO
            # MICHELE: lista dei progetti e cartella di output, prima stampate sul terminale
            if projects:                                                         # ← NUOVO
                console.print(f"{MSG.INFO} -{name}- Projects to be processed:")  # ← NUOVO
                for prj_name, prj_path in projects.items():                      # ← NUOVO
                    console.print(f"{MSG.INFO} -{name}-   {prj_name}: {prj_path}")  # ← NUOVO
            console.print(f"{MSG.INFO} -{name}- Output folder: {Path(output_folder) / name}")  # ← NUOVO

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
            # MICHELE2: frame dello spacecraft scelto nello scenario (tag SpacecraftFrame, es.
            #   'MPO_SPACECRAFT_PLAN'): gli strumenti vengono ricollegati a quel frame solo in
            #   memoria, i kernel non sono modificati (vedi lib/spacecraft_frame.py)
            relinked = apply_spacecraft_frame(Scenario)                          # ← NUOVO
            if relinked:                                                         # ← NUOVO
                lprint(f"SpacecraftFrame: {len(relinked)} frame variables set for "  # ← NUOVO
                       f"{Scenario['SpacecraftFrame']}", log_file)               # ← NUOVO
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



            # MICHELE2: allineato a soim-starter (starter.py): DayMode e Antimeridiam vengono dallo
            #   scenario e il lato notturno e' tolto da SOIM_simulation acquisizione per
            #   acquisizione (removeNights). Prima Verify_DarkSide veniva chiamato sempre (anche
            #   con AllSide) su una griglia a 60 s, lasciando passare acquisizioni notturne
            #   vicino al terminatore, e SOIM_simulation riceveva DAYSIDE e ANTI_MERIDAN = False
            DAYSIDE = (Scenario.get('DayMode') == 'DaySide')                     # ← NUOVO
            ANTI_MERIDAN = Scenario['Antimeridiam']                              # ← NUOVO

            if (FOOTPRINT):
                # MICHELE2: SOIM_simulationFOOTPRINT non filtra il lato notturno: qui si usa
                #   ancora Verify_DarkSide, ma solo se lo scenario chiede DaySide
                Timelines_DaySide = Timelines                                    # ← NUOVO
                if DAYSIDE:                                                      # ← NUOVO
                    SEC_OF_OVERSAMPLING = 60                                     # ← NUOVO
                    lprint("Verifing Timelines INPUT: "+str(len(Timelines)),log_file)  # ← NUOVO
                    lprint(f"Verifing DarkSide",log_file)                        # ← NUOVO
                    Timelines_DaySide = Verify_DarkSide(Timelines, Scenario, Products, SEC_OF_OVERSAMPLING,log_file)  # ← NUOVO
                    lprint(f"Verifing Timelines OUTPUT: {len(Timelines_DaySide)}",log_file)  # ← NUOVO
                # old version to simulate only fooprints
                SOIM_simulationFOOTPRINT(
                    Timelines_DaySide, nowstr, Scenario, Products, PATH_RESULTS,log_file)  # simulazione
            else:
                # Version complete to simlate a list of timelines and save the,
                MERGE_TIMELINES = True

                # MICHELE2: timeline complete; giorno/notte e antimeridiano come in soim-starter
                SOIM_simulation(
                    Timelines,                                                   # ← NUOVO
                    nowstr,
                    Scenario,
                    Products,
                    PATH_RESULTS,
                    MERGE_TIMELINES,
                    SAVE_SHAPEFILE,
                    SAVE_CSV_FILE,
                    ANTI_MERIDAN=ANTI_MERIDAN,                                   # ← NUOVO
                    DAYSIDE=DAYSIDE,                                             # ← NUOVO
                    log_file=log_file,
                    executor=executor,
                    workers=workers,
                )

            time_end = time.time()-starttime
            wprint(':Time required '+str(time_end)+' s')
            # soimExit(error=False)
        # MICHELE: l'errore (o il traceback se inatteso) viene scritto nel log del terminale
        except click.ClickException as error:                                    # ← NUOVO
            console.print(f"{MSG.ERROR} -{name}- {escape(error.format_message())}", soft_wrap=True)  # ← NUOVO
            raise                                                                # ← NUOVO
        except Exception:                                                        # ← NUOVO
            console.print_exception()                                            # ← NUOVO
            raise                                                                # ← NUOVO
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
    # MICHELE: la lista dei progetti non viene piu' stampata sul terminale: viene passata
    #   a ogni progetto e scritta nel suo log del terminale (terminal-log.log)
    projects_log = {k: str(v) for k, v in project_list.items()}                  # ← NUOVO
    if not project_list:
        # MICHELE: messaggio preceduto da "[dataToraZ WARNING soim]"; nessun progetto fallito
        console.print(f"{stamp("WARNING")} No projects to run", soft_wrap=True)  # ← NUOVO
        return []                                                                # ← NUOVO
    if len(project_list) == 1:
        (name, project), = project_list.items()
        # MICHELE: restituisce la lista dei progetti falliti (vuota se tutto e' andato bene)
        ok = readSK_run((name, project, latest, kernel_folder, output_folder, suppress, projects_log), workers)  # ← NUOVO
        return [] if ok is not False else [name]                                 # ← NUOVO

    # MICHELE: ogni processo riceve anche la lista dei progetti, per scriverla nel suo log
    projects = [
        (name, project, latest, kernel_folder, output_folder, suppress, projects_log)  # ← NUOVO
        for name, project in project_list.items()
    ]
    mode, allocations = worker_plan(len(projects), workers)
    # MICHELE: messaggi preceduti da "[dataToraZ INFO  soim]" / "[dataToraZ WARNING soim]"
    if mode == "batched":
        console.print(
            f"{stamp("WARNING")} {workers} workers for {len(projects)} projects: "  # ← NUOVO
            f"projects will run in batches of {workers}.",
            soft_wrap=True,                                                      # ← NUOVO
        )
    elif mode == "adaptive":
        console.print(
            f"{stamp()} Adaptive allocation: {allocations}; surplus workers "    # ← NUOVO
            "move to the next active project when one completes.",
            soft_wrap=True,                                                      # ← NUOVO
        )
    else:
        console.print(f"{stamp()} Workers per project: {allocations[0]}", soft_wrap=True)  # ← NUOVO

    limits = (
        [Value("i", allocation) for allocation in allocations]
        if mode == "adaptive"
        else allocations
    )
    capacities = [workers if mode == "adaptive" else value for value in allocations]
    pending = deque(range(len(projects)))
    active = {}
    max_active = workers if mode == "batched" else len(projects)
    # MICHELE: nomi dei progetti falliti
    failed = []                                                                  # ← NUOVO

    while pending or active:
        while pending and len(active) < max_active:
            index = pending.popleft()
            # MICHELE: run_task esce con codice 1 se il progetto si interrompe con errore
            process = Process(
                target=run_task,                                                 # ← NUOVO
                args=(projects[index], limits[index], capacities[index]),
            )
            process.start()
            active[index] = process

        completed = [index for index, process in active.items() if not process.is_alive()]
        if not completed:
            time.sleep(0.05)
            continue

        for index in completed:
            process = active.pop(index)
            process.join()
            if process.exitcode:
                failed.append(projects[index][0])                                # ← NUOVO
        # MICHELE: un progetto fallito non interrompe gli altri (prima: RuntimeError e
        #   terminazione di tutti); i falliti vengono elencati alla fine dal comando run
        if mode == "adaptive":
            rebalance_workers(limits, active, workers)
    # MICHELE: lista dei progetti falliti (vuota se tutto e' andato bene)
    return failed                                                                # ← NUOVO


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
    # MICHELE: il 7° elemento (opzionale) e' la lista dei progetti; il nome del progetto
    #   non viene piu' stampato sul terminale ma scritto nel log del terminale (vedi main)
    name, project, metakernel, kernel_folder, output_folder, suppress, *extra = elem  # ← NUOVO
    projects = extra[0] if extra else None                                       # ← NUOVO
    # MICHELE: se il progetto si interrompe con errore viene stampato
    #   "[dataToraZ ERROR soim] Project <nome> failed: <motivo>" e la funzione restituisce False
    #   (i dettagli sono nel log del terminale del progetto)
    try:                                                                         # ← NUOVO
        load_metakernel(metakernel, kernel_folder)                               # ← NUOVO
        pool = (
            timeline_worker_pool(workers, metakernel, kernel_folder)
            if capacity is None
            else timeline_worker_pool(workers, metakernel, kernel_folder, capacity)
        )
        with pool as executor:                                                   # ← NUOVO
            main(name, project, output_folder, suppress, executor=executor, workers=workers,  # ← NUOVO
                 projects=projects)                                              # ← NUOVO
    except click.ClickException as error:                                        # ← NUOVO
        console.print(f"{stamp("ERROR")} Project {name} failed: {escape(error.format_message())}",  # ← NUOVO
                      soft_wrap=True)                                            # ← NUOVO
        return False                                                             # ← NUOVO
    except SystemExit:                                                           # ← NUOVO
        console.print(f"{stamp("ERROR")} Project {name} failed (see its terminal-log.log)", soft_wrap=True)  # ← NUOVO
        return False                                                             # ← NUOVO
    except Exception as error:                                                   # ← NUOVO
        console.print(f"{stamp("ERROR")} Project {name} failed: "              # ← NUOVO
                      f"{escape(type(error).__name__)}: {escape(str(error))}", soft_wrap=True)  # ← NUOVO
        return False                                                             # ← NUOVO
    # MICHELE: messaggio preceduto da "[dataToraZ INFO  soim]"
    console.print(f"{stamp()} Task {name} ended", soft_wrap=True)                # ← NUOVO
    return True                                                                  # ← NUOVO


# MICHELE: funzione eseguita da ogni processo: codice di uscita 1 se il progetto fallisce
#   (merge: riceve anche workers/capacity dell'allocazione adattiva del collega)
def run_task(elem, workers=1, capacity=None):                                    # ← NUOVO
    if readSK_run(elem, workers, capacity) is False:                             # ← NUOVO
        sys.exit(1)                                                              # ← NUOVO
