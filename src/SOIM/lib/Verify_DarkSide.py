import csv
import time

import geopandas as gpd
import numpy as np
import rich_click as click
import spiceypy as spice
from rich.panel import Panel
from shapely.geometry import Point, Polygon
# MICHELE: import per la gestione degli errori SPICE (modulo lib/spice_errors.py)
from spiceypy.utils.exceptions import SpiceNOFRAMECONNECT, SpiceyError           # ← NUOVO

from SOIM.lib.classes import (
    Aquisition,
    Product,
    Timeline,
    boresight_incidence,
    listproducts,
)
from SOIM.lib.console import console
# MICHELE2: FoV dello strumento, eventualmente ridotto a una finestra di pixel
from SOIM.lib.fov_window import instrument_fov                                   # ← NUOVO
from SOIM.lib.spice_errors import epoch_context, report_spice_error, spice_call  # ← NUOVO
from SOIM.lib.utility import (appendHOR, eprint, lprint, missing_attitude_error, print_dic, soimExit,
                              wprint)


def stc_dayside_required(Timelines, Products, Scenario):
    """Detect when products or timelines use multiple instruments."""
    known_instruments = Scenario.get("Instruments", {})
    instruments = {
        ins for timeline in Timelines for ins in timeline.instr
        if ins in known_instruments
    }
    instruments.update(
        product.instr for product in Products
        if product.instr in known_instruments
    )
    return len(instruments) > 1


def _verify_stc_dayside(Timelines, Scenario, SEC_OF_OVERSAMPLING, log_file):
    """Keep acquisitions whenever at least one instrument is on the dayside."""
    instrument_timelines = {}
    for timeline in Timelines:
        for ins in timeline.instr:
            instrument_timelines.setdefault(ins, []).append(timeline)

    sample_epochs = []
    for timeline in Timelines:
        sampled = np.arange(timeline.t0, timeline.te, SEC_OF_OVERSAMPLING)
        if timeline.t.size:
            sampled = np.append(sampled, timeline.t[-1])
        sample_epochs.extend(sampled.tolist())
    sample_epochs = np.unique(sample_epochs)

    fovs = {}
    for ins, timelines_for_instrument in instrument_timelines.items():
        idinstr = Scenario["Instruments"][ins]
        p = Product(idinstr, "Boresight", "I", "0", False)
        p.addScenario(Scenario)
        for timeline in timelines_for_instrument:
            fovs[(ins, id(timeline))] = (
                timeline,
                p,
                *instrument_fov(ins, idinstr, timeline.window(ins))[:2],
            )

    dayside = np.zeros(sample_epochs.size, dtype=bool)
    for index, et in enumerate(sample_epochs):
        for timeline, product, frame, boresight in fovs.values():
            if timeline.t0 <= et <= timeline.te:
                incidence = boresight_incidence(et, product, frame, boresight)
                if np.degrees(incidence) <= 90:
                    dayside[index] = True
                    break

    intervals = []
    interval_start = None
    for et, is_dayside in zip(sample_epochs, dayside):
        if is_dayside and interval_start is None:
            interval_start = et
        elif not is_dayside and interval_start is not None:
            intervals.append((interval_start, et))
            interval_start = None
    if interval_start is not None:
        intervals.append((interval_start, max(timeline.te for timeline in Timelines)))

    filtered = []
    for timeline in Timelines:
        for interval_start, interval_stop in intervals:
            start = max(interval_start, timeline.t0)
            stop = min(interval_stop, timeline.te)
            if stop > start:
                for ins in timeline.instr:
                    filtered.append(
                        Timeline(
                            start, stop, timeline.dt, [ins], True,
                            windows=timeline.windows,
                        )
                    )

    lprint(
        f"STC dayside union retained {len(intervals)} common interval(s) "
        f"for {len(instrument_timelines)} instrument(s)",
        log_file,
    )
    if not filtered:
        message = (
            "No timeline passed the daylight filter. "
            "Simulation stopped before writing CSV or shapefile results."
        )
        lprint(message, log_file)
        raise click.ClickException(message)
    return filtered


def Verify_DarkSide(Timelines,Scenario,Products,SEC_OF_OVERSAMPLING,log_file):

    if stc_dayside_required(Timelines, Products, Scenario):
        return _verify_stc_dayside(
            Timelines, Scenario, SEC_OF_OVERSAMPLING, log_file
        )

    t0=time.time()
    metsinc_=Scenario["ShapeSinc"]
    metsbnd_=Scenario["ShapeSbnd"]
    tar_=Scenario["Target"]
    tfr_=Scenario["Target Frame"]
    lc_=Scenario["Light"]
    obs_=Scenario["Orbiter"]
    
    lprint("\n\n\n\n VERIFING DARKSIDE", log_file)
    it=0

    Timelines_DaySide=[]

    ntimeline=0
    for tl in Timelines:                                                                        # Run all the simulations
        with open(log_file,'a') as fl:
            fl.write(" Running timeline <"+str(it+1)+"> with Oversampling "+str(SEC_OF_OVERSAMPLING)+"[s]")

        first_ins=True
        for ins in tl.instr:  
            idinstr=Scenario['Instruments'][ins]
            lprint('# Starting  Instrument:'+ins+"->"+str(idinstr), log_file)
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
            #Fake product to define incindence angle
            p=Product(idinstr, 'Boresight', 'LRIEP', '33888',False) 
            p.addScenario(Scenario)
            # MICHELE: getfov protetto: un errore SPICE viene riportato (funzione e motivo) e SOIM
            #   si ferma in modo pulito; prima l'errore veniva solo stampato e il codice andava in
            #   crash subito dopo
            # Read FoV (a SPICE failure is reported and stops the run cleanly)   # ← NUOVO
            # MICHELE2: FoV ridotto alla finestra di pixel della timeline, se c'e' (il controllo
            #   del lato notturno usa il centro della finestra)
            fr, Bor, FOVBoundaryVectors, _, _ = instrument_fov(ins, idinstr, tl.window(ins))  # ← NUOVO
            # we assume                                                          # ← NUOVO
            #   3      -------> vw   0                                           # ← NUOVO
            #                        ^                                           # ← NUOVO
            #                        |vh                                         # ← NUOVO
            #                                                                    # ← NUOVO
            #   2                    1                                           # ← NUOVO
            #                                                                    # ← NUOVO
            #  where vh represent the line of the detector                       # ← NUOVO
            #        vw represent the line of the detector                       # ← NUOVO
            BORENOTFOUND=0
            BOREINSUFFIC=0

            time_sampled=np.arange(tl.t[0],tl.t[-1],SEC_OF_OVERSAMPLING)
            # MICHELE2: si controlla sempre anche l'ultima acquisizione; prima una riga con
            #   una sola acquisizione (durata = passo) dava un campionamento vuoto e un crash
            #   (IndexError su time_sampled[-1])
            if time_sampled.size == 0 or time_sampled[-1] < tl.t[-1]:           # ← NUOVO
                time_sampled = np.append(time_sampled, tl.t[-1])                 # ← NUOVO
            whole_day = True  # MICHELE2: nessun passaggio giorno/notte          # ← NUOVO
            lprint("# Number of acqusitiopns " +
                   str(len(time_sampled)), log_file)
            ind=0
            # Start simulation
            starting_time=tl.t0_str
            stop_time=0 
            tstep=tl.dt
            INDAY=True
            first_et=True
            for et in time_sampled: # *123#                                                                     # For each time

                t = time.time()
                try:
                    [point_bor, iep, v_ob2p]=spice.sincpt(metsinc_, tar_, et, tfr_ , lc_, obs_, fr, Bor)
                    found=True
                except spice.NotFoundError as message:
                    BORENOTFOUND=BORENOTFOUND+1
                    point_bor= [0,0,0]
                    found=False
                except SpiceNOFRAMECONNECT as error:
                    # MICHELE: assetto mancante (CK/SCLK): il messaggio indica anche la funzione
                    #   SPICE fallita; arresto controllato come prima
                    raise missing_attitude_error(ins, fr, et, "sincpt", error) from error  # ← NUOVO
                # MICHELE: ogni altro errore SPICE di sincpt viene riportato (funzione e motivo) e
                #   si prosegue senza un punto valido (NaN)
                except SpiceyError as error:                                     # ← NUOVO
                    report_spice_error("sincpt", error, epoch_context(ins, et))  # ← NUOVO
                    BOREINSUFFIC=BOREINSUFFIC+1
                    point_bor=[0,0,0] 
                    found=False
                pconv=p.convert(point_bor,et,found)
                inc=pconv[3]
                #lprint("#  "+str(pconv[0])+" "+str(pconv[1])+" "+str(pconv[2])+" * "+str(pconv[3])+" "+str(pconv[4])+" "+str(pconv[5])+" ")
                if (first_et):
                    if (inc>=90):
                        INDAY=False
                    else:
                        INDAY=True
                        # MICHELE: et2utc protetto (anche nelle righe NUOVO seguenti): errore SPICE
                        #   riportato, poi uscita pulita
                        starting_time=spice_call(spice.et2utc, et, 'ISOC', 6)    # ← NUOVO

                if (inc>=90)&(INDAY):
                    INDAY=False
                    whole_day = False                                            # ← NUOVO
                    stop_time=spice_call(spice.et2utc, et, 'ISOC', 6)            # ← NUOVO
                    # MICHELE2: i pezzi diurni conservano la finestra di pixel
                    tln=Timeline(starting_time, stop_time, tstep, tl.instr, windows=tl.windows)  # ← NUOVO
                    Timelines_DaySide.append(tln)
                if (inc<90)&(1-INDAY):
                    whole_day = False                                            # ← NUOVO
                    starting_time=spice_call(spice.et2utc, et, 'ISOC', 6)        # ← NUOVO
                    stop_time=0
                    INDAY=True
                first_et=False
            # MICHELE2: l'ultimo pezzo diurno arriva alla fine originale della riga (prima si
            #   fermava all'ultimo campione a 60 s: le righe piu' corte di 60 s diventavano
            #   vuote e quelle lunghe perdevano la coda). Una riga tutta diurna e' tenuta
            #   identica, senza riconvertire i tempi
            if (INDAY) and whole_day:                                            # ← NUOVO
                Timelines_DaySide.append(tl)                                     # ← NUOVO
            elif (INDAY):                                                        # ← NUOVO
                stop_time=spice_call(spice.et2utc, tl.te, 'ISOC', 6)             # ← NUOVO
                # MICHELE2: i pezzi diurni conservano la finestra di pixel
                tln=Timeline(starting_time, stop_time, tstep, tl.instr, windows=tl.windows)  # ← NUOVO
                Timelines_DaySide.append(tln)

            if (BORENOTFOUND>0):
                wprint(':Spice NOT FOUND point in sincpt BORE ['+str(BORENOTFOUND)+']')
            if (BOREINSUFFIC>0):
                wprint(':Spice INSUFFICIENT EFF in sincpt BORE ['+str(BOREINSUFFIC)+']')
    
            lprint('# Ended  Instrument:'+ins+"->" +
                   str(idinstr)+"\n\n\n", log_file)

            #End instrument---------------------------------- 
    lprint("Done", log_file)
    t_end=time.time()-t0
    lprint('Time required '+str(t_end)+'[s]', log_file)
    if not Timelines_DaySide:
        message = (
            "No timeline passed the daylight filter. "
            "Simulation stopped before writing CSV or shapefile results."
        )
        lprint(message, log_file)
        raise click.ClickException(message)
    return Timelines_DaySide
    

