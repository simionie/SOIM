import csv
import pathlib
import sys
import time
import numpy as np
from datetime import datetime
from os import environ, path
from pathlib import Path

__lazy_modules__ = {"polars"}

import geopandas as gpd
import polars as _pl
import rich_click as click
import spiceypy as spice

# MICHELE: import per la gestione degli errori SPICE (modulo lib/spice_errors.py)
from SOIM.lib.spice_errors import SpiceCallError, spice_call                     # ← NUOVO
import yaml
from rich.panel import Panel
from shapely.geometry import Point, Polygon

from SOIM.lib.classes import Product, Timeline, listproducts
from SOIM.lib.console import console
# MICHELE2: lettura della finestra di pixel dopo il nome dello strumento
# MICHELE2: anche drop_control_windows (finestre STC_FPA fuori dalla zona ottica)
from SOIM.lib.fov_window import drop_control_windows, split_instruments          # ← NUOVO
from SOIM.lib.geometry_correction import footprint_polygon, correct_antimeridiam_table
from SOIM.lib.utility import (MSG, appendHOR, eprint, lprint, print_dic,
                              soimExit, wprint)


class Loader(yaml.SafeLoader):
    """Add to the YAML standar class the command !include to include slave yaml file"""

    def __init__(self, stream):

        self._root = path.split(stream.name)[0]
        super(Loader, self).__init__(stream)

    def include(self, node):
        filename = path.join(self._root, self.construct_scalar(node))
        with open(filename, 'r') as f:
            return yaml.load(f, Loader)
Loader.add_constructor('!include', Loader.include)
def read_yaml(filepath):
    ''' Read a yaml file'''
    with open(filepath, 'r') as f:
        return yaml.load(f, Loader)


# Detect if in a project folder is present 1 unique txt item with the
# defined prefix if not send an allert and stop the program 

def checkPrjTxtItem(name,name_project,prefix,extention,suppress):
    p=Path(name_project)
    #p.joinpath(prefix+'*.txt')
    items2=list(p.glob(prefix+'*.'+extention))
    if len(items2)==0:
        console.print(
            f"{MSG.ERROR} -{name}- no {prefix} file found. ({prefix}*."+extention+")")
        sys.exit()
    elif len(items2) == 1:
        if not suppress:
            console.print(
                f"{MSG.INFO} -{name}- File {prefix} detected. [magenta]{items2[0]}[/magenta]")
    else:
        console.print(
            f"{MSG.ERROR} -{name}- Please check <{name_project}> project")
        console.print(f"{MSG.ERROR}              Multiple {prefix} file found. Please Check")
        sys.exit()
    return items2[0]

# def checkPrjFolderNoLog(name_project,namefolder):
def checkPrjFolder(name,output_folder, namefolder,suppress):
    folder=Path(output_folder).joinpath(name).joinpath(namefolder)
    folder.mkdir(parents=True,exist_ok=True)
    if not folder.exists():
        console.print(f"{MSG.WARNING} -{name}- The folder {namefolder} not exists")
        console.print(f"{MSG.INFO} -{name}- Creating The folder {namefolder}")
        folder.mkdir()
    else:
        if not suppress:
            console.print(f"{MSG.INFO} -{name}- Detected the folder {namefolder}")
    return folder   


# PathFILE: containing MICE folder and reading spice kernels

def checkPathFile(name,PATHFILE):
     console.rule(f"Checking path file ", style='yellow')
     console.print(f"       {PATHFILE}")
     console.rule("", style='yellow')

     dic=read_yaml(PATHFILE)
     #if 'MICE' not in dic.keys():
     #    console.print(f"{MSG.ERROR} MICE not defined in Pathfile")
     #    return False
     #else:
     #    if not Path(dic['MICE']).exists():
     #        console.print(f"{MSG.ERROR} MICE folder not found {dic['MICE']}")
     #        return False
     #    else:
     #         lprint("MICE folder found")
     #         lprint("  "+dic['MICE'])
            
     if not 'SPICE' in dic.keys():
         console.print(f"{MSG.ERROR} SPICE MT not defined in Pathfile")
         return False
       
     else:
         if not Path(dic['SPICE']).exists():
             console.print(f"{MSG.ERROR} SPICE folder not found!")
             console.print(f"{MSG.ERROR}       {dic['SPICE']}")
             console.print(f"{MSG.ERROR}       Verify the PathFile: {PATHFILE}")            
             return False
         else:
             console.print(f"{MSG.INFO} SPICE TM found")
             console.print(f"{MSG.INFO} "+dic['SPICE'])
             console.print(f"{MSG.INFO} Furnshing MetaKernel")
             # MICHELE: kclear/furnsh protetti: l'errore SPICE viene riportato con funzione e motivo
             #   (prima solo 'Kernel Error')
             try:
                 spice_call(spice.kclear, context="unloading previous kernels")  # ← NUOVO
                 spice_call(                                                     # ← NUOVO
                     spice.furnsh, dic['SPICE'],                                 # ← NUOVO
                     context=f"loading metakernel {dic['SPICE']}",               # ← NUOVO
                 )                                                               # ← NUOVO
             except SpiceCallError:                                              # ← NUOVO
                 # Already reported on the console with function and reason.     # ← NUOVO
                 soimExit(error=True)
             console.print(' done.')
     return True

# InsFILE: reading NAIF frame kernels used 

def LoadInstrumentFile(INSTFILE,log_file:Path):
    with open(log_file,'a') as fl:
        fl.write("--------- Checking Instrument file -------\n")
        fl.write(f"       {INSTFILE}\n")
        fl.write("------------------------------------------\n")

    
    dic=read_yaml(INSTFILE)

    if (len(dic)==0):
        eprint(f"Instruments not defined in InstrumentFile({INSTFILE})")
    else:
        lprint('Instruements read',log_file)
        print_dic(dic,log_file)
    return dic


def LoadScenarioFile(SCENFILE,log_file:Path):
    with open(log_file,'a') as fl:
        fl.write("--------- Checking SCENARIO  file -------\n")
        fl.write(f"       {SCENFILE}\n")
        fl.write("------------------------------------------\n")

    dic=read_yaml(SCENFILE)

    if (len(dic)==0):
        eprint(f"Scenario not defined in ScenarioFile({SCENFILE})")
    else:
        lprint('Scenario read',log_file)

    if "ShapeSinc" not in dic.keys():
        wprint("Shape not defined. Default as Ellipsoid           for sinc")
        dic["ShapeSinc"]="Ellipsoid"

    if "ShapeSbnd" not in dic.keys():
        wprint("Shape not defined. Default as INTERCEPT/ELLIPSOID for sbnd")
        dic["ShapeSbnd"]="INTERCEPT/ELLIPSOID"
    else:
        method = str(dic["ShapeSbnd"]).strip()
        method_upper = method.upper()
        if method_upper == "ELLIPSOID":
            dic["ShapeSbnd"] = "INTERCEPT/ELLIPSOID"
        elif method_upper == "DSK/UNPRIORITIZED":
            dic["ShapeSbnd"] = "INTERCEPT/DSK/UNPRIORITIZED"
        
    if "Light" not in dic.keys():
        wprint("Light: Light correction not define defined. Default as LT+S")
        dic["Light"]="LT+S"

    if "DayMode" not in dic.keys():        
        wprint("DayMode possibility:")
        wprint("        - AllSide ")
        wprint("        - DaySide ")
        wprint("DEFAULT : AllSide ")
        # MICHELE2: corretto il refuso "DayModel": il default non veniva mai usato
        dic["DayMode"]="AllSide"                                                 # ← NUOVO

    # MICHELE2: tag facoltativo SpacecraftFrame (es. 'MPO_SPACECRAFT_PLAN'): frame dello
    #   spacecraft a cui agganciare gli strumenti; se manca si usa quello dei kernel
    #   (MPO_SPACECRAFT). Applicato dopo il caricamento dei kernel, solo in memoria
    #   (vedi lib/spacecraft_frame.py)
    if "Antimeridiam" not in dic.keys():        
        wprint("Antimeridiam: Antimeridiam is define True ")
        dic["Antimeridiam"]=True  
    else:
        # MICHELE2: il valore e' scritto tra apici come gli altri parametri ('True'), quindi
        #   arriva come testo: prima il confronto con True lo rendeva sempre falso. Ora
        #   'True'/'true'/'yes'/'1' (anche senza apici) = vero, 'False'/'false'/'no'/'0' =
        #   falso; un altro valore da' un avviso e vale falso
        value = str(dic["Antimeridiam"]).strip().lower()                         # ← NUOVO
        if value not in ("true", "yes", "1", "false", "no", "0"):                # ← NUOVO
            wprint(f"Antimeridiam: value '{dic['Antimeridiam']}' not recognised "  # ← NUOVO
                   f"(use 'True' or 'False'). Default as False")                 # ← NUOVO
        dic["Antimeridiam"] = value in ("true", "yes", "1")                      # ← NUOVO


    print_dic(dic, log_file)
    
    return dic    

# Reference frame IDs are not used as input and/or output arguments 
# in any high level user APIs

def checkInstrumentFile(INSFILE,log_file:Path):

    f = open(INSFILE,'r')
    ind=0
    InstFK=[]
    ID=[]
    
    while True:
        line = f.readline()
        if not line:
            break
        x=line.split("|");
        name=x[0].rstrip();
        nid=int(x[1].rstrip());
        InstFK.append(name)
        ID.append(nid)
        lprint(name+':'+str(nid), log_file)
        ind=ind+1;
    f.close()
    lprint('Found '+str(ind)+' instruments',log_file)
    lprint('INSTRUMENTS NOT VERFIED IN SPICE KERNEL POOL', log_file)
    lprint('REMOVE ID BY INSTRUMENT TXT FILE', log_file)
    return InstFK


def LoadProductsFile(PROFILE,Scenario,log_file:Path):

    #Return the list of products in the CSVFILE 
    #    INSTRUMENT	INSTRUMENT	INSTRUMENT	INSTRUMENT
    #    MPO_SIMBIO-SYS_HRIC_FPAN	Corners	LR	33
    #    MPO_SIMBIO-SYS_HRIC_FPAN	Subnadiral	LRD	333
    #    MPO_SIMBIO-SYS_HRIC_FPAN	Boresight	LRIEPS	338883
    #    MPO_SIMBIO-SYS_HRIC_FPAN	Pog	m	3
    #    MPO_SIMBIO-SYS_HRIC_FPAN	VelBor	mpd	333
    #    MPO_SIMBIO-SYS_HRIC_FPAN	Swath	dm	33
    #    MPO_SIMBIO-SYS_HRIC_FPAN	Subsolar	LR	33


    with open(log_file,'a') as fl:
        fl.write("--------- Loading Product file -------\n")
        fl.write(f"       {PROFILE}\n")
        fl.write("------------------------------------------\n")

 
    prod=[]
    with open(PROFILE, "r") as f:
    # file = open(PROFILE, "r")
        data = list(csv.reader(f, delimiter=","))
    # file.close()
    ind=0
    for x in data:
        if ind>0:
            if len(x)==3:
                n=len(x[2])
                d=""
                for i in range(n):
                    d=d+"6"
                txt=f"Format not spepecified for  <{x[0].strip()}:\t{x[1].strip()}> \nAll output set to 6 format"
                console.print(Panel(txt,title='WARNING',border_style='yellow',title_align='left',expand=False))
                p=Product(x[0],x[1],x[2],d,True)
                p.addScenario(Scenario)
                prod.append(p)
            else:
                p = Product(x[0],x[1],x[2],x[3],True)
                p.addScenario(Scenario)
                prod.append(p)
            lprint(str(ind)+".",log_file)
            prod[ind-1].print(log_file)
        ind=ind+1
    return prod
    

def  VelidateProducts(Products,log_file):

    Prod2beAdd=[]
    anyshape = {}
    anycsv = {}
    cornersdefined={}
    for p in Products:
        anyshape[p.instr]=False
        anycsv[p.instr]=False
        cornersdefined[p.instr] = ( cornersdefined.get(p.instr, False) or p.corners)

    boresightdefined=False
    veldegdefined=False
    for p in Products:
        if not set(p.print_mode) <= {"c", "s", "b", "n"}:
            raise click.ClickException(
                f"{p.instr}:{p.name}: expected output modes c (CSV), "
                "'s' (shapefile), or 'b' (both). No preanting required 'n'."
            )
        listprod=listproducts(p.instr,Products)
        
        for p2 in listprod:
            anyshape[p.instr]=anyshape[p.instr]| bool({'s', 'b'} & set(p2.mode))
            anycsv[p.instr]=anycsv[p.instr]| bool({'c', 'b'} & set(p2.mode))
            boresightdefined=boresightdefined|p2.boresight 
            cornersdefined[p.instr]=cornersdefined[p.instr]|p2.corners_latlong
            veldegdefined=veldegdefined| (p2.vel and 'd' in p2.mode)  

        if (p.pog|p.vel):
            
            if not(boresightdefined): #Boresight fastr is X TBC *123#
                if (p.pog):
                    lprint(p.instr+' pog requires Boresight definition',log_file,True)
                if (p.vel):
                    lprint(p.instr+' vel requires Boresight definition',log_file,True)
                Products.insert(Products.index(p), Product(p.instr,'Boresight', 'X', ' ',False))
                boresightdefined=True

        if not(cornersdefined[p.instr]): #cornersdefined fastr is X TBC *123#
            if (p.f_swath):
                lprint(p.instr+' Swath  requires Corners definition',log_file,True)
                p2=Product(p.instr,'Corners', 'L', 'n',False)
                Products.insert(Products.index(p), p2)
                #Products.insert(Products.index(Prod2beAdd), Product(p.instr,'Boresight', 'X', ' ',False))
                #boresightdefined=True
                cornersdefined[p.instr]=True
               
                

        if not(veldegdefined):
            if (p.f_swath) & ('s' in p2.mode):
                lprint(p.instr+' RT[s]  requires Deg Velocity definition',log_file,True)
                Prod2beAdd.append(Product(p.instr,'Velocity', 'd', ' ',False))

        if ('2' in p.mode):             #Gerarchy 2 need L in corners
            if (not 'L' in p.mode):
                lprint(p.instr+' 2Corners  require LatLong Corner definition',log_file,True)
                p.mode='L'+p.mode
                p.print_mode='n'+p.print_mode
    
    instruments = list(anyshape.keys())
    for ins in instruments:
        if (anyshape[ins]& (not cornersdefined[ins])):
            Products.append(Product(ins,'Corners', 'L', ' ',False))
            lprint(ins+' SHAPE file saving requires Corner definition',log_file,True)


    #Aggiungi la lista dei prodotti piu importanti prima
    Products = Prod2beAdd + Products

    instruments = list(anyshape.keys())

    InstrUsed=[]
    for p in Products:
        ins=p.instr
        new=True
        for ins_ in InstrUsed:
            if (ins_==ins):
                new=False
        if (new):
            InstrUsed.append(ins)

    lprint('List of product after validation:',log_file,True)
    for p in Products:  
        p.print(log_file,True,True)

    return Products, InstrUsed

# TimFILE: reading timeline and associated instruments  

def LoadTimingFile(TIMFILE,log_file:Path):
    with open(log_file, 'a') as fl:
        fl.write("--------- Reading timing file  file -------\n")
        fl.write(f"       {TIMFILE}\n")
        fl.write("------------------------------------------\n")
   
    # f = open(TIMFILE,'r')
    ind=1
    timeLines=[]
    control_windows = {}  # MICHELE2: finestre di controllo escluse -> conteggio  # ← NUOVO
    with open(TIMFILE, 'r') as f:
    # while True:
        lines = f.readlines()
        
    
    for line in lines:
        if line.isspace():
            wprint(f"Timeline #X")
            wprint(f"Removed last timeline becouse empty")
        else:
            x=line.split("|")
            starting_time=x[0].strip()
            step_time=x[1].strip()
            stopping_time=x[2].strip()
            list_fk=x[3].strip()
            # MICHELE2: dopo il nome dello strumento (frame) si possono dare 4 valori che riducono
            #   il FoV a una finestra, NELL'ORDINE del comando di strumento:
            #     prima riga, prima colonna, ultima riga, ultima colonna
            #   numerati da 0, estremi inclusi. Il significato dipende dallo strumento:
            #   - HRIC: righe = pixel (0-2047); colonne = blocchi di 64 pixel (0-31),
            #     prima colonna = blocco * 64, ultima colonna = (blocco + 1) * 64 - 1;
            #     es. "MPO_SIMBIO-SYS_HRIC_FPA 938 0 1577 31"
            #   - VIHI: righe e colonne del detector 264 x 264 (0-263, non moltiplicate);
            #     le colonne sono lungo la fenditura, trasversali alla traccia (colonne
            #     4-259 = i 256 pixel del FoV del kernel), le righe sono spettrali e non
            #     cambiano l'impronta; es. "MPO_SIMBIO-SYS_VIHI_FPA 8 4 263 259" (256 x 256
            #     pixel, fenditura intera), "... 8 68 263 131" (64 pixel spaziali)
            #   - STC: solo dopo MPO_SIMBIO-SYS_STC_FPA; righe 0-2047 e colonne a blocchi di
            #     64 (come HRIC) sul detector intero; la finestra deve stare tutta in un
            #     canale (STC-H righe 32-820, STC-L righe 1227-2016, blocchi 9-22);
            #     es. "MPO_SIMBIO-SYS_STC_FPA 437 9 820 22" (zona del filtro STC-H_P700)
            #   - altri strumenti: righe e colonne in pixel.
            #   Nel calcolo si somma poi 1 a ogni pixel, perche' i kernel numerano da 1.
            #   Senza numeri si usa il FoV intero. Vedi lib/fov_window.py (WINDOW_RULES)
            x, windows = split_instruments(list_fk.split(), f"#{ind} of {TIMFILE}")  # ← NUOVO
            # MICHELE2: le finestre STC_FPA tutte fuori dalla zona ottica (finestre di
            #   controllo, es. "MPO_SIMBIO-SYS_STC_FPA 100 3 163 4") sono escluse dal
            #   calcolo; se nella riga non resta nessuno strumento la riga e' saltata.
            #   Alla fine un solo avviso con il conteggio
            x, windows, dropped = drop_control_windows(x, windows)               # ← NUOVO
            for name, window in dropped:                                         # ← NUOVO
                key = (name, window)                                             # ← NUOVO
                control_windows[key] = control_windows.get(key, 0) + 1           # ← NUOVO
            if not x:                                                            # ← NUOVO
                continue                                                         # ← NUOVO
            t_item=Timeline(starting_time,stopping_time,step_time,x,windows=windows)  # ← NUOVO
            timeLines.append(t_item)
            lprint(f"Timeline #{ind}",log_file)
            t_item.print(log_file)
            ind +=1
    # MICHELE2: avviso riassuntivo delle finestre di controllo escluse
    for (name, window), count in control_windows.items():                       # ← NUOVO
        message = (f"{name}: {count} window(s) '{' '.join(map(str, window))}' "  # ← NUOVO
                   f"outside the optical area (control window), excluded from the "  # ← NUOVO
                   f"calculation")                                               # ← NUOVO
        wprint(message)                                                          # ← NUOVO
        lprint(message, log_file)                                                # ← NUOVO
    lprint(f'Found {len(timeLines)} timelines',log_file)

    
    return timeLines


def getname_vars(title_cols1,title_cols2,title_cols3):
    ris=[]
    for i in range(0,len(title_cols1)):
        str=title_cols2[i]+title_cols3[i]
#        str=str.replace('°]','deg')
#        str=str.replace('[°/s]','_DpS')
#        str=str.replace('[','_')
#        str=str.replace(']','')
        str=str.replace('Vel@BAT[°/s]','VB_at[°/s')
        str=str.replace('[°]','°')
        str=str.replace('[km/s]','[kms')
        ris.append(str)
    return ris


# Save all the output defined in convert_Acqs2TabData

def writeShapeFile(namefile,title_cols1,title_cols2,title_cols3,risTIME,START_CORNERS,STEP_CORNERS,log_file, *, print_shp=None, append=False):
    lprint('WRITING SHAPEFILE ', log_file)
    lprint('             NAME '+str(namefile), log_file)

    #START_CORNERS=3
    #STEP_CORNERS=3

    crs_string = 'GEOGCRS["Mercury_2015",DATUM["Mercury_2015",ELLIPSOID["Mercury_2015",2439400,0,LENGTHUNIT["metre",1]]],PRIMEM["Reference_Meridian",0,ANGLEUNIT["degree",0.0174532925199433]],CS[ellipsoidal,2],AXIS["geodetic latitude (Lat)",north,ORDER[1],ANGLEUNIT["degree",0.0174532925199433]],AXIS["geodetic longitude (Lon)",east,ORDER[2],ANGLEUNIT["degree",0.0174532925199433]],ID["ESRI",104974]]'
    
    #Correct antimeridian geenrating ristTIME,xcoord,ycoor
    risTIME_mod,Lat_coord,Long_coord=correct_antimeridiam_table(risTIME,title_cols2)
    LEN=len(risTIME_mod)
    
    #Use only selected
    var_names = getname_vars(title_cols1, title_cols2, title_cols3)
    selected = {
        index: name for index, name in enumerate(var_names)
        if print_shp is None or print_shp[index]
    }
    attributes = _pl.DataFrame({
        str(index): [row[index] for row in risTIME_mod] for index in selected
    })
    data = {
        selected[int(index)]: values
        for index, values in attributes.to_dict(as_series=False).items()
    }
    if not append:
        for name in data:
            console.print(name)

    if len(data) == 0:
        lprint("No attributes selected: skipping shapefile writing", log_file)
        return

    poly=[]
    # MICHELE2: acquisizioni senza footprint (almeno un angolo del FoV non interseca il
    #   pianeta, es. STC che guarda lo spazio oltre il lembo): angoli NaN. Prima
    #   Polygon() andava in errore (GEOSException "Points of LinearRing do not form a
    #   closed linestring") e il run si fermava. Ora la riga resta nello shapefile con i
    #   suoi attributi (come nel CSV) ma con geometria vuota, e il log riporta quante sono
    no_footprint = 0                                                             # ← NUOVO
    for i in range(0,LEN):
        latitudes=Lat_coord[i]    # dipende dalla struttura
        longitudes=Long_coord[i]
        if not np.all(np.isfinite(np.asarray([*latitudes, *longitudes], dtype=float))):  # ← NUOVO
            poly.append(None)                                                    # ← NUOVO
            no_footprint += 1                                                    # ← NUOVO
            continue                                                             # ← NUOVO
        polygon =Polygon(zip(longitudes, latitudes, strict=True))                               # REMOVE *123#[(START_CORNERS+1):(STEP_CORNERS*4+START_CORNERS):STEP_CORNERS]
        poly.append(polygon)
        #poly.append(footprint_polygon(latitudes, longitudes))
    if no_footprint:                                                             # ← NUOVO
        lprint(f"{no_footprint} acquisitions without footprint (FoV not fully on the "  # ← NUOVO
               f"target): written with empty geometry", log_file)               # ← NUOVO
    poly = gpd.GeoSeries(poly)  

    newdata = gpd.GeoDataFrame(data=data,geometry=poly,crs=crs_string)
    #print("VAR_NAMES:", var_names)
    #print("SELECTED:", selected)
    #print("DATA COLUMNS:", list(data.keys()))
    #print("DATAFRAME COLUMNS:", newdata.columns.tolist())
    #print("APPEND:", append)
    newdata.to_file(str(namefile), mode="a" if append else "w")
    lprint(f"Footprints saved in block: {LEN}", log_file)







