import csv
import math
import time
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import geopandas as gpd
import numpy as np
# MICHELE: import per la gestione degli errori SPICE (modulo lib/spice_errors.py)
import rich_click as click                                                       # ← NUOVO
import spiceypy as spice
from spiceypy.utils.exceptions import SpiceyError                                # ← NUOVO
from rich.panel import Panel
from shapely.geometry import Point, Polygon

from SOIM.lib.classes import Aquisition, Product, listproducts,Timeline
from SOIM.lib.console import console
# MICHELE2: FoV dello strumento, eventualmente ridotto a una finestra di pixel
from SOIM.lib.fov_window import instrument_fov                                   # ← NUOVO
# MICHELE2: frame dello spacecraft scelto nello scenario (SpacecraftFrame)
from SOIM.lib.spacecraft_frame import apply_spacecraft_frame                    # ← NUOVO
from SOIM.lib.spice_errors import epoch_context, report_spice_error, safe_et2utc, spice_call  # ← NUOVO
from SOIM.lib.IO_functions import writeShapeFile
from SOIM.lib.Verify_DarkSide import Verify_DarkSide, stc_dayside_required
from SOIM.lib.simulator import (convert_Acqs2TabData, evalTimeline,
                                solar_gravitational_parameter, timelog)
from SOIM.lib.utility import MSG, eprint, lprint, print_dic, wprint, soimExit, appendHOR
from SOIM.lib.utility import (appendHOR, eprint, lprint, print_dic, soimExit,
                              wprint)
from SOIM.lib.geometry_correction import correct_meridian


class _RunProgress:
    def __init__(self, total_epochs):
        self.total_epochs = total_epochs
        self.processed_epochs = 0
        self.reported_percent = 0
        if self.total_epochs:
            console.print(f"{MSG.INFO} Status 0%")

    def advance(self, completed_epochs):
        if not self.total_epochs:
            return 0
        self.processed_epochs = min(
            self.total_epochs, self.processed_epochs + completed_epochs
        )
        percent = self.processed_epochs * 100 // self.total_epochs
        milestone = min(percent // 10 * 10, 90)
        if milestone > self.reported_percent:
            self.reported_percent = milestone
            console.print(f"{MSG.INFO} Status {milestone}%")
        return percent

    def finish(self):
        if self.total_epochs and self.reported_percent < 100:
            self.reported_percent = 100
            console.print(f"{MSG.INFO} Status 100%")


def _product_summary(products):
    return " ".join(
        f"|{index}.{product.name}" for index, product in enumerate(products, start=1)
    )


# Python program to convert a list to string
def list2str(l,tab):
 
    str1 = ""
    i=0
    for ele in l:
        if (i==0):
            str1 += ele
        else:
            str1 += tab+ele
        i=i+1
    return str1





#def listproducts(lookforins,Products):
#    lp=[]
#    for p_ in Products:
#        if ((p_.instr== lookforins)|(p_.instr=='ALL')):
#            lp.append(p_)
#    return lp




def evaluate_timeline_block(
    epochs,
    instrument,
    fov,
    products,
    scenario,
    first_instrument,
    sun_gm,
    progress_callback=None,
    defer_wait=False,
):
    # Apply the selected spacecraft frame once in each worker process.
    apply_spacecraft_frame(scenario)
    wait_estimates = []
    wait_callback = wait_estimates.append if defer_wait else None
    acquisitions, *counters = evalTimeline(
        SimpleNamespace(t=epochs), instrument, fov[0], products, scenario, *fov[1:],
        sun_gm=sun_gm,
        progress_callback=progress_callback,
        wait_callback=wait_callback,
    )
    table = convert_Acqs2TabData(
        acquisitions, [], [], [], products, instrument, first_instrument, [], False
    )
    if defer_wait:
        return table, counters, wait_estimates[0] if wait_estimates else None
    return table, counters


def ordered_timeline_blocks(
    epochs, instrument, fov, products, scenario, sun_gm, executor, workers, progress=None
):
    block_size = 4096
    blocks = iter(
        epochs[start : start + block_size]
        for start in range(0, len(epochs), block_size)
    )
    if executor is None or len(epochs) <= block_size:
        for block in blocks:
            yield evaluate_timeline_block(
                block,
                instrument,
                fov,
                products,
                scenario,
                True,
                sun_gm,
                progress.advance if progress else None,
            )
        return

    pending = deque()
    exhausted = False
    try:
        while pending or not exhausted:
            limit = max(1, int(workers.value if hasattr(workers, "value") else workers))
            while not exhausted and len(pending) < limit:
                try:
                    block = next(blocks)
                except StopIteration:
                    exhausted = True
                    break
                pending.append(
                    (
                        executor.submit(
                            evaluate_timeline_block,
                            block,
                            instrument,
                            fov,
                            products,
                            scenario,
                            True,
                            sun_gm,
                            None,
                            progress is not None,
                        ),
                        len(block),
                    )
                )
            if pending:
                future, block_epochs = pending.popleft()
            else:
                continue
            try:
                result = future.result()
                if progress:
                    percent = progress.advance(block_epochs)
                    if len(result) == 3:
                        table, counters, estimated_seconds = result
                        if estimated_seconds is not None:
                            wprint(
                                f"Wait {timelog(estimated_seconds)} "
                                f"| Status {percent}%"
                            )
                        result = table, counters
                yield result
            # MICHELE: errori gia' riportati da SOIM (es. errori SPICE): uscita senza traceback
            except click.ClickException:                                         # ← NUOVO
                raise  # already reported (e.g. SPICE failure)                   # ← NUOVO
            except Exception:
                console.print_exception(show_locals=True)
                raise
    finally:
        for future, _ in pending:
            future.cancel()


def write_timeline_blocks(timelines, nowstr, scenario, products, path_results, merge, shape_file,csv_file, log_file,
                          sun_gm, executor, workers, progress):
    started = time.perf_counter()
    published = set()
    with TemporaryDirectory(dir=path_results, prefix=".soim-") as staging:
        output = Path(staging)
        
        for index, timeline in enumerate(timelines):
            timeline.print(log_file)
            instrument, = timeline.instr
            selected_products = listproducts(instrument, products)
            instrument_id = scenario["Instruments"][instrument]
            
            # MICHELE: getfov/gdpool protetti: errore SPICE riportato (funzione e motivo), poi
            #   uscita pulita
            # MICHELE2: getfov/gdpool sostituiti dalla funzione unica instrument_fov: FoV intero
            #   oppure ridotto alla finestra di pixel scritta in timeline_Dic.txt (angoli e
            #   boresight della finestra; vh_pix/vw_pix sempre dal FoV intero)
            frame, bore, corners, vh_pix, vw_pix = instrument_fov(               # ← NUOVO
                instrument, instrument_id, timeline.window(instrument)           # ← NUOVO
            )                                                                    # ← NUOVO
            fov = (corners, frame, bore, vh_pix, vw_pix)                         # ← NUOVO
            
            stem = instrument if merge else f"timeline_{index}_{timeline.tostring()}"
            
            csv_path = output / f"{stem}_{nowstr}.csv"
            csv_path = csv_path.parent.parent / csv_path.name
            shp_path = output / f"{stem}_{nowstr}.shp"
            shp_path = shp_path.parent.parent / shp_path.name
            #console.print(f"Evaluating timeline {index} instrument: {instrument}")
            counts = np.zeros(6, dtype=int)
            for table, counters in ordered_timeline_blocks(
                timeline.t,
                instrument,
                fov,
                selected_products,
                scenario,
                sun_gm,
                executor,
                workers,
                progress,
            ):
                rows, titles1, titles2, titles3, csv_mask, shp_mask, first_corner, corner_step = table
                append = csv_path in published
                if csv_file:

                    if not append:
                        console.print(f"{MSG.INFO} Writing {csv_path.name}")
                    # MICHELE: la scrittura e' fuori da 'if not append': prima veniva scritto
                    #   solo il primo blocco/orbita e tutti i successivi venivano scartati
                    timeline.write2file(                                         # ← NUOVO
                        csv_path, titles1, titles2, titles3, rows, log_file,     # ← NUOVO
                        print_csv=csv_mask, append=append,                       # ← NUOVO
                    )                                                            # ← NUOVO
                if shape_file:
                    console.print(f"{MSG.INFO} Writing {shp_path.name}")

                    writeShapeFile(
                        shp_path, titles1, titles2, titles3, rows, first_corner, corner_step,
                        log_file, print_shp=shp_mask, append=append,
                    )
                published.add(csv_path)
                counts += counters
            lprint(f"{instrument} SPICE misses/insufficient data (boresight, subnadir, corners): "
                   f"{counts.tolist()}", log_file,True)

        for path in output.iterdir():
            path.replace(Path(path_results) / path.name)
    lprint("Simulation and save ended", log_file)
    lprint(f"Time required {(time.perf_counter() - started) / 60} m", log_file)


def SOIM_simulation(Timelines:list,nowstr,Scenario,Products,PATH_RESULTS,MERGE_TIMELINES,SHAPE_FILE,CSV_FILE,ANTI_MERIDAN,DAYSIDE,log_file:Path, *, executor=None, workers=1):

    if (DAYSIDE):
        if stc_dayside_required(Timelines, Products, Scenario):
            lprint("Applying STC dayside union across instruments", log_file)
            oversampling = min(
                [60] + [timeline.dt for timeline in Timelines if timeline.dt > 0]
            )
            Timelines = Verify_DarkSide(
                Timelines, Scenario, Products, oversampling, log_file
            )
        else:
            # Keep the legacy per-instrument filter for single-instrument runs.
            if (len(Timelines)==1):
                Timelines=Timelines[0].removeNights(Timelines[0].instr,Scenario,log_file)
            else:
                TimelinesNewW=[]
                for t in Timelines:
                    TimelinesNewW.extend(t.removeNights(t.instr,Scenario,log_file))
                Timelines=TimelinesNewW
    # List of Timelines 
    #  each dimeline is relative to 1 dayside and 1 instrument    

    t0=time.time()
    progress = _RunProgress(sum(len(timeline.t) for timeline in Timelines))
    sun_gm = solar_gravitational_parameter() if any(p.mta for p in Products) else None
    instruments = {tuple(timeline.instr) for timeline in Timelines}
    if (instruments and all(len(item) == 1 for item in instruments) and not ANTI_MERIDAN
            and (not MERGE_TIMELINES or len(instruments) == 1)):
        write_timeline_blocks(
            Timelines,nowstr, Scenario, Products, PATH_RESULTS, MERGE_TIMELINES, SHAPE_FILE,CSV_FILE,
            log_file, sun_gm, executor, workers, progress,
        )
        progress.finish()
        return

    #Timelines divse per instruments 
    TimelinesXInstr = [
        [tl for tl in Timelines if tuple(tl.instr) == ins]
        for ins in instruments
    ]
    metsinc_=Scenario["ShapeSinc"]
    metsbnd_=Scenario["ShapeSbnd"]
    tar_=Scenario["Target"]
    tfr_=Scenario["Target Frame"]
    lc_=Scenario["Light"]
    obs_=Scenario["Orbiter"]
    
    lprint("\n\n\n\nRun all timelines", log_file)
    it=0



    ntimeline=0
    firstimeline=True
    for Timelines in TimelinesXInstr:

        #INSTRUMENT

        current_ins=Timelines[0].instr[0]
        idinstr=Scenario['Instruments'][current_ins]
        with open(log_file,'a') as fl:
            lprint('# Running Instrument:'+current_ins+"->"+str(idinstr), log_file,True)
        # MICHELE: gdpool protetto: errore SPICE riportato (funzione e motivo), poi uscita pulita
        samples = spice_call(                                                    # ← NUOVO
            spice.gdpool, f"INS{idinstr}_PIXEL_SAMPLES", 0, 1,                   # ← NUOVO
            context=f"kernel variable INS{idinstr}_PIXEL_SAMPLES of {current_ins}",  # ← NUOVO
        )                                                                        # ← NUOVO
        lines = spice_call(                                                      # ← NUOVO
            spice.gdpool, f"INS{idinstr}_PIXEL_LINES", 0, 1,                     # ← NUOVO
            context=f"kernel variable INS{idinstr}_PIXEL_LINES of {current_ins}",  # ← NUOVO
        )                                                                        # ← NUOVO
        listprod=listproducts(current_ins,Products)


        title_cols1=[] #output document first  row (instrument)
        title_cols2=[] #                second row (products)
        title_cols3=[] #                third  row (measurement unit)
        print_csv = []
        print_shp = []
        risTIME=[]    
        risINS=[]    
        risTOT=[]
        AcquisitionsTOT=[]

        
       
        # MICHELE: getfov protetto: un errore SPICE viene riportato (funzione e motivo) e SOIM si
        #   ferma in modo pulito; prima l'errore veniva solo stampato e il codice andava in crash
        #   subito dopo
        # Read FoV (a SPICE failure is reported and stops the run cleanly)       # ← NUOVO
        # MICHELE2: getfov e vh_pix/vw_pix spostati dentro il ciclo sulle timeline (instrument_fov),
        #   perche' ogni timeline puo' avere una finestra di pixel diversa

        first_ins=True
        # MICHELE: True solo per la prima timeline dello strumento (intestazioni del file)
        first_tl=True                                                            # ← NUOVO

        for tl in Timelines:
            tl.print(log_file)
            # MICHELE2: FoV della timeline: intero oppure ridotto alla sua finestra di pixel
            #   (vh_pix/vw_pix sempre dal FoV intero)
            fr, Bor, FOVBoundaryVectors, vh_pix, vw_pix = instrument_fov(        # ← NUOVO
                current_ins, idinstr, tl.window(current_ins)                     # ← NUOVO
            )                                                                    # ← NUOVO
                                                                                # Run all the simulations
                      
            with open(log_file,'a') as fl: #output document ris
                fl.write(f"------- Running sub-timeline <{ntimeline+1}> ---------\n")
            
            lprint(f"   |Required products: {_product_summary(listprod)}", log_file, True)
            for p in listprod:
                p.print(compact=True, log_file=log_file)

            console.print(f"{MSG.INFO} Evaluating timeline or orbit")

            if executor is None or ANTI_MERIDAN or len(tl.t) <= 4096:
                Aquisitions, *counters = evalTimeline(
                    tl, current_ins, FOVBoundaryVectors, listprod, Scenario, fr, Bor, vh_pix, vw_pix,
                    sun_gm=sun_gm,
                    progress_callback=progress.advance,
                )
                console.print(f"{MSG.INFO} Converting table")
                table = convert_Acqs2TabData(
                    Aquisitions, [], [], [], listprod, current_ins, first_ins, [], firstimeline
                )
                risINS, titles1, titles2, titles3, print_c, print_s, START_CORNERS, STEP_CORNERS = table
                a=1
            else:
                # Slice the existing epochs to preserve the exact serial time grid.
                fov = (FOVBoundaryVectors, fr, Bor, vh_pix, vw_pix)
                blocks = [
                    executor.submit(
                        evaluate_timeline_block, tl.t[start:start + 4096],
                        current_ins, fov, listprod, Scenario, first_ins, sun_gm,
                        None, progress is not None,
                    )
                    for start in range(0, len(tl.t), 4096)
                ]
                # MICHELE: righe della sola timeline corrente (prima si sommavano tra timeline)
                risINS = []                                                      # ← NUOVO
                Aquisitions = []
                counters = [0] * 6
                for index, block in enumerate(blocks):
                    block_result = block.result()
                    estimated_seconds = None
                    if len(block_result) == 3:
                        table, block_counters, estimated_seconds = block_result
                    else:
                        table, block_counters = block_result
                    percent = progress.advance(
                        min(4096, len(tl.t) - index * 4096)
                    )
                    if estimated_seconds is not None:
                        wprint(
                            f"Wait {timelog(estimated_seconds)} | Status {percent}%"
                        )
                    rows, *metadata = table
                    if index == 0:
                        titles1, titles2, titles3, print_c, print_s, START_CORNERS, STEP_CORNERS = metadata
                    risINS.extend(rows)
                    counters = [left + right for left, right in zip(counters, block_counters)]
            # MICHELE: blocco riportato DENTRO il ciclo 'for tl' (dal commit 132e3d6 era fuori:
            #   veniva eseguito una sola volta e salvava solo l'ultima orbita in CSV e SHP).
            #   Intestazioni e maschere di stampa vengono aggiunte solo per la prima timeline.
            if first_tl:                                                         # ← NUOVO
                title_cols1.extend(titles1)                                      # ← NUOVO
                title_cols2.extend(titles2)                                      # ← NUOVO
                title_cols3.extend(titles3)                                      # ← NUOVO
                print_csv.extend(print_c)                                        # ← NUOVO
                print_shp.extend(print_s)                                        # ← NUOVO
            BORENOTFOUND, BOREINSUFFIC, SBNANOTFOUND, SBNAINSUFFIC, CORNNOTFOUND, CORNINSUFFIC = counters  # ← NUOVO
            # MICHELE: righe della sola timeline corrente (prima si accumulavano in orizzontale)
            risTIME = risINS                                                     # ← NUOVO

            if (BORENOTFOUND>0):                                                 # ← NUOVO
                wprint(':Spice NOT FOUND point in sincpt BORE ['+str(BORENOTFOUND)+']')  # ← NUOVO
            if (BOREINSUFFIC>0):                                                 # ← NUOVO
                wprint(':Spice INSUFFICIENT EFF in sincpt BORE ['+str(BOREINSUFFIC)+']')  # ← NUOVO
            if (SBNANOTFOUND>0):                                                 # ← NUOVO
                wprint(':Spice NOT FOUND point in SUBNAD ['+str(SBNANOTFOUND)+']')  # ← NUOVO
            if (SBNAINSUFFIC>0):                                                 # ← NUOVO
                wprint(':Spice INSUFFICIENT EFF in SUBNAD ['+str(SBNAINSUFFIC)+']')  # ← NUOVO
            if (CORNNOTFOUND>0):                                                 # ← NUOVO
                wprint(':Spice NOT FOUND point in sincpt CORNER ['+str(CORNNOTFOUND)+']')  # ← NUOVO
            if (CORNINSUFFIC>0):                                                 # ← NUOVO
                wprint(':Spice NOT FOUND point in sincpt CORNER ['+str(CORNINSUFFIC)+']')  # ← NUOVO

            if (not MERGE_TIMELINES):                                            # ← NUOVO
            #Save CSV file 
                if (CSV_FILE):                                                   # ← NUOVO
                    namefile=Path(PATH_RESULTS).joinpath(f"{current_ins}_{str(ntimeline)}_{tl.tostring()}.csv")  # ← NUOVO
                    console.print(f"{MSG.INFO} Writing CSV file MERGE_TIMELINES=false")  # ← NUOVO
                    tl.write2file(namefile,title_cols1,title_cols2,title_cols3,risTIME,log_file=log_file,print_csv=print_csv)  # ← NUOVO

                if (SHAPE_FILE):                                                 # ← NUOVO
                    # Create an empty geopandas GeoDataFrame
                    console.print(f"{MSG.INFO} Writing SHP file MERGE_TIMELINES=false ")  # ← NUOVO
                    namefile = Path(PATH_RESULTS).joinpath(                      # ← NUOVO
                        f"timeline_{str(ntimeline)}_{tl.tostring()}.shp")        # ← NUOVO
                    writeShapeFile(namefile,title_cols1,title_cols2,title_cols3,risTIME,START_CORNERS,STEP_CORNERS,log_file=log_file,print_shp=print_shp)  # ← NUOVO
            else:                                                                # ← NUOVO
                # MICHELE: accumula le righe e le acquisizioni di ogni timeline/orbita
                risTOT.extend(risTIME)                                           # ← NUOVO
                AcquisitionsTOT.extend(Aquisitions)                              # ← NUOVO
            firstimeline=False                                                   # ← NUOVO
            first_tl=False                                                       # ← NUOVO
            ntimeline=ntimeline+1                                                # ← NUOVO

        # MICHELE: fine del ciclo sulle timeline dello strumento
        lprint('# Ended  Instrument:'+current_ins+"->" +                         # ← NUOVO
            str(idinstr)+"\n\n\n", log_file)                                     # ← NUOVO



        # MICHELE: antimeridian_claening disattivata: andava sempre in crash ('Aquisition' object
        #   is not subscriptable) e il suo risultato AcquisitionsTOT_FIN non viene usato; la
        #   correzione dell'antimeridiano per lo shapefile la fa gia' writeShapeFile
        # if (ANTI_MERIDAN):
        #     AcquisitionsTOT_FIN=antimeridian_claening(AcquisitionsTOT)
        # else:
        #     AcquisitionsTOT_FIN=AcquisitionsTOT
        AcquisitionsTOT_FIN=AcquisitionsTOT                                      # ← NUOVO
        
        if (MERGE_TIMELINES):
            #Save CSV file 

            lprint("Simulation ended", log_file)
            console.print(f"{MSG.INFO} Simlation ENDED")
            t_end=time.time()-t0
            lprint('Time required '+str(t_end/60)+'[m]', log_file)
            if (CSV_FILE):
                console.print(f"{MSG.INFO} Writing {current_ins}_{str(ntimeline)}_{tl.tostring()}.csv")
                
                namefile=Path(PATH_RESULTS).joinpath(f"{current_ins}_{str(ntimeline)}_{tl.tostring()}.csv") 
                tl.write2file(namefile, title_cols1, title_cols2,
                            title_cols3, risTOT, log_file=log_file, print_csv=print_csv)
            # Create an empty geopandas GeoDataFrame
            if (SHAPE_FILE):   
                console.print(f"{MSG.INFO} Writing {current_ins}_{str(ntimeline)}_{tl.tostring()}.shp")
                namefile = Path(PATH_RESULTS).joinpath(f"{current_ins}_{str(ntimeline)}_{tl.tostring()}.shp")
                writeShapeFile(namefile, title_cols1, title_cols2,title_cols3, risTOT,START_CORNERS,STEP_CORNERS, log_file=log_file, print_shp=print_shp)



            it=it+1
            
    lprint("Simulation and save ended", log_file)
    t_end=time.time()-t0
    lprint("Time required "+str(t_end/60)+" m ", log_file)
    progress.finish()
    




def SOIM_simulationFOOTPRINT(Timelines:list,Scenario,Products,PATH_RESULTS,log_file):




    t0=time.time()
    progress = _RunProgress(
        sum(len(timeline.t) * len(timeline.instr) for timeline in Timelines)
    )
    metsinc_=Scenario["ShapeSinc"]
    metsbnd_=Scenario["ShapeSbnd"]
    tar_=Scenario["Target"]
    tfr_=Scenario["Target Frame"]
    lc_=Scenario["Light"]
    obs_=Scenario["Orbiter"]
    
    lprint("\n\n\n\nRun all timelines",log_file)
    it=0

    

    ntimeline=0
    for tl in Timelines:                                                                        # Run all the simulations
        title_cols1=[] #output document first  row (instrument)
        title_cols2=[] #                second row (products)
        title_cols3=[] #                third  row (measurement unit)
        risTIME=[]     #output document ris
        
        with open(log_file,'a') as fl:
            fl.write(f"Running timeline <{it+1}>")

        # console.rule(" Running timeline <"+str(it+1)+">", style='green')

        tl.print(log_file)
        
        first_ins=True
        for ins in tl.instr:  
            risINS=[]                                                                      # For all the instrument required
            listprod=listproducts(ins,Products)
            idinstr=Scenario['Instruments'][ins]
            lprint('# Starting  Instrument:'+ins+"->"+str(idinstr),log_file)
            # MICHELE: gdpool protetto: errore SPICE riportato (funzione e motivo), poi uscita
            #   pulita
            samples = spice_call(                                                # ← NUOVO
                spice.gdpool, f"INS{idinstr}_PIXEL_SAMPLES", 0, 1,               # ← NUOVO
                context=f"kernel variable INS{idinstr}_PIXEL_SAMPLES of {ins}",  # ← NUOVO
            )                                                                    # ← NUOVO
            lines = spice_call(                                                  # ← NUOVO
                spice.gdpool, f"INS{idinstr}_PIXEL_LINES", 0, 1,                 # ← NUOVO
                context=f"kernel variable INS{idinstr}_PIXEL_LINES of {ins}",    # ← NUOVO
            )                                                                    # ← NUOVO

            # MICHELE: getfov protetto: un errore SPICE viene riportato (funzione e motivo) e SOIM
            #   si ferma in modo pulito; prima l'errore veniva solo stampato e il codice andava in
            #   crash subito dopo
            # Read FoV (a SPICE failure is reported and stops the run cleanly)   # ← NUOVO
            # MICHELE2: FoV intero oppure ridotto alla finestra di pixel della timeline
            fr, Bor, FOVBoundaryVectors, vh_pix, vw_pix = instrument_fov(        # ← NUOVO
                ins, idinstr, tl.window(ins)                                     # ← NUOVO
            )                                                                    # ← NUOVO
            # we assume                                                          # ← NUOVO
            #   3      -------> vw   0                                           # ← NUOVO
            #                        ^                                           # ← NUOVO
            #                        |vh                                         # ← NUOVO
            #                                                                    # ← NUOVO
            #   2                    1                                           # ← NUOVO
            #                                                                    # ← NUOVO
            #  where vh represent the line of the detector                       # ← NUOVO
            #        vw represent the line of the detector                       # ← NUOVO
            # MICHELE2: vh_pix/vw_pix ora calcolati da instrument_fov (sempre dal FoV intero)


            n_p=1
            n_p=1
            lprint('   |Required products:',log_file)
            for p in listprod:                                                                  
                lprint('   |'+str(n_p)+'.', log_file)
                p.print(True)
                n_p=n_p+1
            lprint('   |End Required products for the instrument', log_file)
            lprint('   Analizing...', log_file)



# START ACQUSIRION
# input ins et  *123#
 #output risET acq

            net=1

            BORENOTFOUND=0
            BOREINSUFFIC=0
            SBNANOTFOUND=0
            SBNAINSUFFIC=0
            CORNNOTFOUND=0
            CORNINSUFFIC=0
            

            first_et=True
            
            # Start simulation

            Acquisitions=[]


            for et in tl.t:                                                                     # For each time

                
                acq=Aquisition(ins,et)

                if (net==1):
                    t = time.time()

                risET=[]
                if (first_ins):
                    if (first_et):
                        title_cols1.extend(['Time'])
                        title_cols2.extend(['ISOC'])
                        title_cols3.extend(['[txt]'])                
                        title_cols1.extend(['Time'])
                        title_cols2.extend(['J2000'])
                        title_cols3.extend(['[s]'])
                    # MICHELE: et2utc protetto: se fallisce l'errore viene riportato e la colonna
                    #   contiene 'ET <valore>'
                    risET.extend([safe_et2utc(et, 'ISOC', 6, context=ins)])      # ← NUOVO
                    risET.extend([str(et)]) 
                    risET.extend(str(acq.norbit))                  

                for p in listprod:                                                              # For each products

                    if p.corners:                                                               # CASE CORNERS
                        index=0
                        lat=[]
                        long=[]
                        for v in FOVBoundaryVectors:
                            found=False
                            try:
                                [point, iep, v_ob2p]=spice.sincpt(metsinc_, tar_, et, tfr_ , lc_, obs_, fr, v)
                                found=True
                            except spice.NotFoundError as message: 
                                CORNNOTFOUND=CORNNOTFOUND+1
                                point=[0,0,0] 
                                found=False
                            # MICHELE: ogni altro errore SPICE di sincpt viene riportato (funzione e
                            #   motivo) e si prosegue senza un punto valido (NaN)
                            except SpiceyError as error:                         # ← NUOVO
                                report_spice_error("sincpt", error, epoch_context(ins, et))  # ← NUOVO
                                CORNINSUFFIC=CORNINSUFFIC+1; 
                                point=[0,0,0] 
                                found=False
                            #add results                                
                            converted=p.convert(point,et,found)
                            risET.extend(converted)
                            lat.append(converted[0])
                            long.append(converted[1])

                            if (first_et):
                                title_cols1.extend(p.getInstr(ins))
                                title_cols2.extend(p.getNamesPost(str(index)))
                                title_cols3.extend(p.getLabels())
                            index=index+1
                        acq.add_corners(lat,long)
                        
# END ACQUSIRION
#
                risINS.append(risET)
                #Correct antimeridian *123#
                for acq_ in acqs:
                    acqs=correct_antimer(acq)

                Acquisitions.append(acq)
                progress_percent = progress.advance(1)
                if net == 1:
                    elapsed = time.time() - t
                    wprint(
                        f"Wait {timelog(elapsed * len(tl.t))} "
                        f"| Status {progress_percent}%"
                    )
                net=net+1
                first_et=False

            risTIME=appendHOR(risTIME,risINS)

            if (BORENOTFOUND>0):
                wprint(':Spice NOT FOUND point in sincpt BORE ['+str(BORENOTFOUND)+']')
            if (BOREINSUFFIC>0):
                wprint(':Spice INSUFFICIENT EFF in sincpt BORE ['+str(BOREINSUFFIC)+']')
            if (SBNANOTFOUND>0):
                wprint(':Spice NOT FOUND point in SUBNAD ['+str(SBNANOTFOUND)+']')
            if (SBNAINSUFFIC>0):
                wprint(':Spice INSUFFICIENT EFF in SUBNAD ['+str(SBNAINSUFFIC)+']')
            if (CORNNOTFOUND>0):
                wprint(':Spice NOT FOUND point in sincpt CORNER ['+str(CORNNOTFOUND)+']')
            if (CORNINSUFFIC>0):
                wprint(':Spice NOT FOUND point in sincpt CORNER ['+str(CORNINSUFFIC)+']')
            lprint('# Ended  Instrument:'+ins+"->" +
                   str(idinstr)+"\n\n\n", log_file)
            first_et=True
            first_ins=False
            #End instrument---------------------------------- 
        
        
        
        #Save CSV file 
        namefile=str(PATH_RESULTS)+'\\timeline_'+str(ntimeline)+"_"+tl.tostring()+'.csv' 
        tl.write2file(namefile, title_cols1, title_cols2,
                      title_cols3, risTIME, log_file=log_file)
        ntimeline=ntimeline+1
                
        # Create an empty geopandas GeoDataFrame
        namefile=str(PATH_RESULTS)+'\\timeline_'+str(ntimeline)+"_"+tl.tostring()+'.shp' 
        Acquisitions_AM=antimeridian_claening(Acquisitions)  
        writeShapeFile(Acquisitions_AM,namefile,log_file)



        it=it+1
    lprint("Done", log_file)
    t_end=time.time()-t0
    lprint('Time required '+str(t_end)+'[s]', log_file)
    progress.finish()
    




def antimeridian_claening(AquisitionsTOT):
    a=1
    AquisitionsTOTNew=[]

    for acq in AquisitionsTOT:
        ris, changed=correct_meridian(acq['CornersLat'], acq['CornersLing'], False)
        if not changed:
            AquisitionsTOTNew.extend(acq)
        else:
            AquisitionsTOTNew.extend(ris[0])
            AquisitionsTOTNew.extend(ris[1])



    return AquisitionsTOTNew





#Correct antimeridian *123#
def correct_antimer(acq): 
    # Input
    th=40 
    thLAT=80
    l=acq.corners_long
    L=acq.corners_lat
    acq1=acq.clone()
    ris, changed=duplicate_in_case_of_meridian(l,L)
    if (changed):
        lprint('Duplicated')
        ris1_,changed1=extends_in_case_of_poles(ris(0).l,ris(0).L,thLAT,ris(0).l0,ris(0).L0,ris(0).l1,ris(0).L1)
        ris2_,changed2=extends_in_case_of_poles(ris(1).l,ris(1).L,thLAT,ris(1).l0,ris(1).L0,ris(1).l1,ris(1).L1)
        acq1.add_corners(ris1_.L,ris1_.l)
        acq2=acq.clone()
        acq2.add_corners(ris2_.L,ris2_.l)
        ris[0]=acq1
        ris[1]=acq2
        






        if (changed1):                   lprint('   1: Extended')
        if (changed2):                   lprint('   2: Extended')

    else:
        ris_Ll, changed  =extends_in_case_of_poles(ris(0).l,ris(0).L,thLAT,ris.l0,ris.L0,ris.l1,ris.L1)
        acq1.add_corners(ris_Ll.L,ris_Ll.l)
        ris[0]=acq1
        if (changed):                    lprint('Extended')
    return ris


#%% ---------------------------------------------------------------------------------------duplicate_in_case_of_meridian
#Consider 4 elements lat long in l(long)e L (lat)
# define if meridian issue
# return a list of data which could be:
#
# ris(1)
#        ris(1).l (same as previous) [deg]
#        ris(1).L (same as previous) [deg]
#        ris(1).l0 (1th point  as previous) [deg]
#        ris(1).L0 (1th point  as previous) [deg]
#
# in case of no changes or:
#
# ris(1)
#        ris(1).l [deg]
#        ris(1).L [deg]
#        ris(1).l0 (1th point  as previous) [deg]
#        ris(1).L0 (1th point  as previous) [deg]
# ris(2)
#        ris(2).l [deg]
#        ris(2).L [deg]
#        ris(2).l0 (1th point  as previous) [deg]
#        ris(2).L0 (1th point  as previous) [deg]


def duplicate_in_case_of_meridian(l,L):

    s=1; #id second verted 

    ris(0).l=l;        ris(0).L=L
    ris(0).l0=l(0);    ris(0).L0=L(0)
    ris(0).l1=l(s);    ris(0).L1=L(s)
    changed=false

    torad=pi/180
    isexternal, x, y, SIGN =consider_poles(L*torad,l*torad,80*torad)

    if (isexternal):
        x=cos(L*torad)*sin(l*torad)
        y=cos(L*torad)*cos(l*torad)
        z=sin(L*torad)
        X=[x,y,z]; X=X.reshape(3,1)
        inters=false
        cutted=[]
        Xsol=[]
        for k in range(0, 3):
            j=k+1
            if (j==4):
                j=0
            end
            # From equation Y=X(:,k)+lambda*[X(:,j)-X(:,k)]
            l0=-X(1,k)/(X(1,j)-X(1,k));  # intersezione su x=0;
            y0=X(2,k)+l0*(X(2,j)-X(2,k))
            if ((l0>0) and (l0<1) and (y0<0)):
                inters=true;  # generate intersection
                cutted=np.vstack((cutted,[k,j])) # indici degli intersecati
                Xsol=np.vstack((Xsol,X[:,k]+l0*(X[:,j]-X[:,k]))) # cordinate di intersezione
 
        
        if (inters):
            # CASE A: 2 intersect consecutivi (1 spigolo rimane tagliato fuori)
            if (cutted(0,1)==cutted(1,0))|(cutted(0,0)==cutted(1,1)):  
                if (cutted(0,1)==cutted(1,0)):
                    Xnew1=[Xsol[:,1],Xsol[:,0],X[:,cutted(0,1)],Xsol[:,1]]; # triangolo tagliato fuori
                    next=cutted(1,1)+1
                    if (next>3):
                        next=0
                    end
                    Xnew2=[Xsol[:,1],X[:,cutted(1,1)],X[:,next],X[:,cutted(0,0)],Xsol[:,0]]; #resto del poligono
                else:
                    Xnew1=[Xsol[:,1],Xsol[:,0],X[:,cutted(0,0)],Xsol[:,1]]; #triangolo tagliato fuori
                    prev=cutted(1,0)-1
                    if (prev==-1):
                        prev=0
                    Xnew2=[Xsol[:,1],X[:,cutted(1,0)],X[:,prev],X[:,cutted(0,1)],Xsol[:,0]]; #resto del poligono

                    
                l1New=np.arctan2(Xnew1[0, :], Xnew1[1, :])/torad
                l2New=np.arctan2(Xnew2[0, :], Xnew2[1, :])/torad
                if (l1New(2)<0):
                    l1New[1,3,0]=-180
                    l2New[:len(l2New)]=180
                else:
                    l1New[1,3,0]=180
                    l2New[:len(l2New)]=-180
                
                L1New=SIGN*acos(Xnew1[1, :]/cos(l1New*torad))/torad
                L2New=SIGN*acos(Xnew2[1, :]/cos(l2New*torad0))/torad
                tf1 = ispolycw(l1New,L1New)
                if (not tf1):
                    l1New[:len(l1New)]=l1New[::-1] 
                    L1New[:len(L1New)]=L1New[::-1] 

                tf2 = ispolycw(l2New,L2New)
                if (not tf2):
                    l2New[:len(l2New)]=l2New[::-1] 
                    L2New[:len(l2New)]=L2New[::-1] 

                # Saving
                ris(0).l=l1New;                ris(0).L=L1New
                ris(0).l0=l(0);                ris(0).L0=L(0)
                ris(0).l1=l(s);                ris(0).L1=L(s)
                ris(1).l=l2New;                ris(1).L=L2New
                ris(1).l0=l(0);                ris(1).L0=L(0)
                ris(1).l1=l(s);                ris(1).L1=L(s)
                changed=true
            # CASE B: 2 intersect non consecutivi (1 lato rimane tagliato fuori)
            else:
                Xnew1=[Xsol[:,0],X[:,cutted(0,0)],X[:,cutted(1,1)],Xsol[:,1],Xsol[:,0]]
                Xnew2=[Xsol[:,0],X[:,cutted(1,0)],X[:,cutted(0,1)],Xsol[:,0],Xsol[:,1]]
                l1New=np.arctan2(Xnew1[0,:],Xnew1[1,:])/torad
                l2New=np.arctan2(Xnew2[0,:],Xnew2[1,:])/torad
                if (l1New(1)<0):
                    l1New[0,3,4]=-180
                    l2New[0,3,4]=180
                else:
                    l1New[0,3,3]=180
                    l2New[0,3,3]=-180

                L1New=SIGN*acos(Xnew1[1,:]/cos(l1New*torad))/torad;
                L2New=SIGN*acos(Xnew2[1,:]/cos(l2New*torad))/torad;
                tf1 = ispolycw(l1New,L1New)
                if (not tf1):
                    l1New[:len(l1New)]=l1New[::-1]
                    L1New[:len(L1New)]=L1New[::-1]


                tf2 = ispolycw(l2New,L2New);
                if (not tf2):
                    l2New[:len(l2New)]=l2New[::-1]
                    L2New[:len(L2New)]=L2New[::-1]
                #Saving
                ris(0).l=l1New;                ris(0).L=L1New;
                ris(0).l0=l(0);                ris(0).L0=L(0);
                ris(0).l1=l(s);                ris(0).L1=L(s);
                ris(1).l=l2New;                ris(1).L=L2New;
                ris(1).l0=l(0);                ris(1).L0=L(0);
                ris(1).l1=l(s);                ris(1).L1=L(s);
                changed=true
    return ris,changed



# ---------------------------------------------------------------------------------------extends_in_case_of_poles
#
#Consider 4 elements lat long in l(long)e L (lat)              MATLAB CONVENTION IN ALL THE COMMENTS
# define if pole issue
# return a list of data which could be:

# ris(1)
# %       ris(1).l (same as previous) [deg]
# %       ris(1).L (same as previous) [deg]
# %       ris(1).l0 (1th point  as previous) [deg]
# %       ris(1).L0 (1th point  as previous) [deg]

# in case of no changes or:

# ris(1)
# %       ris(1).l [deg] (longer vector)
# %       ris(1).L [deg] (longer vector)
# %       ris(1).l0 (1th point  as previous) [deg]
# %       ris(1).L0 (1th point  as previous) [deg]
# ris(1).l0 and ris(1).L0 can be imposed using all the input 


def extends_in_case_of_poles(l,L,thLAT,l0,L0,l1,L1):

    s=1

    ris(0).l=l
    ris(0).L=L
    if (nargin<8):
        ris(0).l0=l(0)
        ris(0).L0=L(0)
        ris(0).l1=l(s)
        ris(0).L1=L(s)
    else:
        ris(0).l0=l0
        ris(0).L0=L0
        ris(0).l1=l1
        ris(0).L1=L1

    changed=false
    torad=pi/180

    Lr=L*torad
    lr=l*torad

    npoints=len(Lr)
    
    if (npoints==4) :
        isexternal,x,y,SIGN=consider_poles4(Lr,lr,thLAT*torad)
        tbc = np.array([[0,1], [1,2], [2,3], [3,0]], np.int32)
    else:
        isexternal,x,y,SIGN=consider_poles5(Lr,lr,thLAT*torad)
        tbc = np.array([[0,1], [1,2], [2,3], [3,4],[4,0]], np.int32)

        if (not isexternal): # entrambi esterni
            changed=true

            # dei punti volgio trovare quello che ha un intersezione con
            # x=0 e y<0
            # xy=[x(1);y(1)]+lambda*([x(2);y(2)]-[x(1);y(1)])  EQ 1
            # x=0 -> lambda=-x(1)/(x(2)-x(1))
            # lambda tra 0 e 1

            int_p=NaN; # indici 1234 dei due punti che si intersecano col meridiano
            int_l=NaN; # lambda di EQ1 
            int_y=NaN; # coordinate y dell'intersezione
            int_k=NaN; # k di tbc
            for k in range(0,npoints-1):
                p=tbc[k,:]
                lambda_=-x(p(0))/(x(p(1))-x(p(0)))
                yn=y(p(0))-x(p(0))*(y(p(1))-y(p(0)))/(x(p(1))-x(p(0)))
                if ((lambda_<1) and (lambda_>0) and yn<0):
                    int_p=p;
                    int_l=lambda_;
                    int_y=yn;
                    int_k=k;

            # caso in cui un lato sia sul meridiano , risulta lmbda inf
            if (1-isfinite(lambda_)):
                change=false
                return
            if ((len(int_p)==1) and (isnan(int_p))):
                change=false;
                return


            int_x=x(int_p(0))+int_l*(x(int_p(1))-x(int_p(0))); # coordinate x dell'intersezione

            deltar=0.0001
            N_ang=10
            ang=(2*pi*range(0,N_ang)/N_ang)-pi
            if (SIGN<0):
               ang=ang[::-1]

            xc=deltar*sin(ang)
            yc=deltar*cos(ang)

            #  1-int            2:5-rect                      6-int   7:end limits   
            x1=[int_x,x(tbc(range(int_k,len(tbc)),1)),x(tbc(range(1,(int_k-1)),1)),int_x,xc]
            y1=[int_y,y(tbc(range(int_k,len(tbc)),1)),y(tbc(range(1,(int_k-1)),1)),int_y,yc]


            l2=np.atan2(x1,y1)/torad
            l2[0]=abs(l2(0))*sign(l2(1))
            l2[5]=abs(l2(5))*sign(l2(4))
            L2=SIGN*acos(y1/cos(l2*torad))/torad
            L2[range(6,len(L))]=SIGN*90

            tf2 = ispolycw(l2,L2)
            if (not tf2):
                l2[:len(l2)]=l2[::-1]
                L2[:len(L2)]=L2[::-1]

            ris(0).l=l2
            ris(0).L=L2
            ris(0).l0=ris(0).l0
            ris(0).L0=ris(0).L0
            ris(0).l1=ris(0).l1
            ris(0).L1=ris(0).L1
    return ris,changed



## CONSIDER POLES DIFFERRENT VERSIONS



##-------------------------------------------------CONSIDER_POLES
# Conside the frame defined by the four point 
# L,l (Lats e longs) 1x4 in rad
# return if the poles are external to the frame
# It ignores all Latitudes >thLAT <-thLAT

def consider_poles(L,l,thLAT):
  isexternal=false
  x=[]
  y=[]
  SIGN=sign(mean(L*180/pi))
  if any((L<-thLAT) or (L>thLAT)):
    x=cos(L)*sin(l);
    y=cos(L)*cos(l);
    # Area definition
    At1_=area_tri(x([0,1,2]),y([0,1,2]));
    At1p_=area_triangle_and_point(x([0,1,2]),y([0,1,2]),0,0);
    At2_=area_tri(x([2,3,0]),y([2,3,0]));
    At2p_=area_triangle_and_point(x([2,3,0]),y([2,3,0]),0,0);
    isexternal=(((At1p_-At1_)>1e-10) and ((At2p_-At2_)>1e-10)); # entrambi esterni nuemric error
  else:
    isexternal=true
    return isexternal,x,y,SIGN



##-------------------------------------------------CONSIDER_POLES4
# Conside the frame defined by the four point 
# L,l (Lats e longs) 1x4 in rad
# return if the poles are external to the frame
# It ignores all Latitudes >thLAT <-thLAT
def consider_poles4(L,l,thLAT):
    isexternal=false;
    x=[];
    y=[];
    SIGN=sign(mean(L*180/pi))
    if any((L<-thLAT) or (L>thLAT)):
        
        x=cos(L)*sin(l);
        y=cos(L)*cos(l);
        # Area definition
        At1_=area_tri(x([0,1,2]),y([0,1,2]))
        At1p_=area_triangle_and_point(x([0,1,2]),y([0,1,2]),0,0)
        At2_=area_tri(x([2,3,0]),y([2,3,0]))
        At2p_=area_triangle_and_point(x([2,3,0]),y([2,3,0]),0,0)

        isexternal=(((At1p_-At1_)>1e-10) and ((At2p_-At2_)>1e-10)) # entrambi esterni nuemric error
    else:
        isexternal=true;
    
    return isexternal,x,y,SIGN


##-------------------------------------------------CONSIDER_POLES5
# Conside the frame defined by the five point 
# L,l (Lats e longs) 1x5 in rad
# return if the poles are external to the frame
# It ignores all Latitudes >thLAT <-thLAT
def consider_poles5(L,l,thLAT):


    isexternal1,x1,y1,SIGN1=consider_poles4(L([0,1,2,3]),l([0,1,2,3]),thLAT);
    isexternal2,x2,y2,SIGN2=consider_poles4(L([0,1,3,4]),l([0,1,3,4]),thLAT);
    
    isexternal=(isexternal1 and isexternal2);
    x=cos(L)*sin(l);
    y=cos(L)*cos(l);
    SIGN=sign(mean(L*180/pi));
    return isexternal,x,y,SIGN


## OTHER FUNCTIONS
# -----------------------------------------------------------AREA



def area_tri(x,y):
    A=abs(det(np.hstack(x,y,np.vstack(1,1,1))))/2;
    return A

def area_triangle_and_point(x,y,x0,y0):
    A=0;
    tbc=np.hstack([0,1], 
         [1,2],
         [2,0])
    for i in range(1,3):
        p=tbc[i,:];
        A1=area_tri([x(p(1)),x(p(2)),x0],[y(p(1)),y(p(2)),y0]);
        A=A+A1;
    return A


# -----------------------------------------------------------CLOCKWISE

def ispolycw(x, y):
    #ISPOLYCW True if polygon vertices are in clockwise order
    #
    #   TF = ISPOLYCW(X, Y) returns true if the polygonal contour vertices 
    #   represented by X and Y are ordered in the clockwise direction.  X and Y
    #   are numeric vectors with the same number of elements.
    #
    #   Alternatively, X and Y can contain multiple contours, either in
    #   NaN-separated vector form or in cell array form.  In that case,
    #   ISPOLYCW returns a logical array containing one true or false value
    #   per contour.
    #
    #   ISPOLYCW always returns true for polygonal contours containing two or
    #   fewer vertices.
    #
    #   Vertex ordering is not well defined for self-intersecting polygonal
    #   contours (e.g., "bowties"), but ISPOLYCW uses a signed area test which
    #   is robust with respect to self-intersection defects localized to a few
    #   vertices near the edge of a relatively large polygon.
    #
    #   Class Support
    #   -------------
    #   X and Y may be any numeric class.
    #
    #   Example
    #   -------
    #   Orientation of a square:
    #
    #       x = [0 1 1 0 0];
    #       y = [0 0 1 1 0];
    #       ispolycw(x, y)                     % Returns 0
    #       ispolycw(fliplr(x), fliplr(y))     % Returns 1
    #
    #   See also POLY2CW, POLY2CCW, POLYSHAPE
    
    if isempty(x):
       tf = true
    else:

        sum = 0.0

        x0=x(len(x)-1)
        y0=x(len(y)-1)
        for i in range (0,len(x)):
            x1=x(i)
            y1=y(i)
            sum += (v2.X - v1.X) * (v2.Y + v1.Y);
            x0=x1
            y0=y1
        tf=(sum>0)
    return tf
