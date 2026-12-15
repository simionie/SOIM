import csv
import math
import time
from pathlib import Path

import numpy as np
import spiceypy as spice
# MICHELE: import per la gestione degli errori SPICE (modulo lib/spice_errors.py)
from spiceypy.utils.exceptions import NotFoundError, SpiceNOFRAMECONNECT, SpiceyError  # ← NUOVO
from prettytable import PrettyTable
from rich.table import Table

from SOIM.lib.console import console
# MICHELE2: FoV dello strumento, eventualmente ridotto a una finestra di pixel
from SOIM.lib.fov_window import instrument_fov, window_text                      # ← NUOVO
from SOIM.lib.product_types import PRODUCT_BY_ALIAS
# MICHELE: import per la gestione degli errori SPICE (modulo lib/spice_errors.py)
from SOIM.lib.spice_errors import (                                              # ← NUOVO
    SpiceCallError, epoch_context, report_spice_error, spice_call,               # ← NUOVO
)                                                                                # ← NUOVO
from SOIM.lib.utility import eprint, lprint, missing_attitude_error, pprint, print_dic, wprint  # ← NUOVO

class instr:
    nameFk = ""
    naifID = 0

    def __init__(self, nameFk_, naifID_):
        self.nameFk = nameFk_
        self.naifID = naifID_


class Aquisition:
    # Class of the single acqusition including all the output requered
    instr = ""
    time = 0
    norbit = 0
    time_str = []
    # 3D points
    pbore = []
    pcorners = []
    psubnad = []
    psubsol = []

    # 3D points coordinates
    boresight_latlong = []
    corners_lat = []
    corners_long = []
    subnad = []
    swath_vect = []

    covLat = 0
    covLong = 0

    pog_h = 0
    pog_w = 0
    vel = 0
    smearing=0
    ill_ise = []
    nord_az = []

    mta = 0

    def __init__(self, instr_, time_):
        self.instr = instr_
        self.time = time_
        self.norbit = epoch2orbs(time_)
        self._surface_values = {}
        # Key by Product, rather than its name: configurations may repeat a
        # product with different modes. Corner results are keyed by vertex index.
        self.results = {}
        self.boresight_latlong = []
        self.subnad = []
        self.nord_az = []
        self.ill_ise = []
        self._body_positions = {}

    def surface_values(self, product, point, found=True):
        """Return named surface parameters, cached per product, point and validity."""
        key = (product, tuple(point), found)
        if key not in self._surface_values:
            values = product.convert(
                point, self.time, found=found, positions=self._body_positions
            )
            # Repeated mode fields share a value in the dictionary; the export
            # schema can still select that field more than once.
            if (len(product.surface_fields())==len(values)):
                self._surface_values[key] = dict(
                    zip(product.surface_fields(), values, strict=True))

            else:
                err=1

            
        return self._surface_values[key]

    def add_borep(self, pbore_):
        self.pbore = pbore_

    def add_bore(self, lat, long):
        self.boresight_latlong.append(lat)
        self.boresight_latlong.append(long)

    def add_naz(self, naz):
        self.nord_az.append(naz)

    def add_subnp(self, ps):
        self.psubnad = ps

    def add_subn(self, lat, long):
        self.subnad.append(lat)
        self.subnad.append(long)
    def add_cornersp(self,a_ps):
        self.pcorners=a_ps
    def add_corners(self,lat,long):
        self.corners_lat=lat
        self.corners_long=long
    def add_coverage(self,c1,c2):
        self.covLat=c1
        self.covLong=c2
    def add_pog(self,pog):
        self.pog_h=pog
        self.pog_w=pog
    def add_pog(self,pog_h,pog_w):
        self.pog_h=pog_h
        self.pog_w=pog_w
    def add_swaths(self,swvect):
        self.swath_vect=swvect
    def add_vel(self,vel):
        self.vel=vel
    def add_smearing(self,smearing):
        self.smearing=smearing
    def add_ill_ise(self,inc,sol,emi):
        self.ill_ise=[inc,sol,emi]
    def add_subsolar(self,lat,long):
        self.ss_lat=lat
        self.ss_long=long
    def add_subsolarp(self,ss_p):
        self.subsolarp=ss_p
    def add_mta(self,mta):
        self.mta=mta
    def get_foot(self):
        return [(self.corners_lat[0], self.corners_long[0]), (self.corners_lat[1], self.corners_long[1]), (self.corners_lat[2], self.corners_long[2]), (self.corners_lat[3], self.corners_long[3])] 
    def get_inc(self):
        return self.ill_ise[0]
    def get_foot_longlat(self):
        return [
            (self.corners_long[0], self.corners_lat[0]),
            (self.corners_long[1], self.corners_lat[1]),
            (self.corners_long[2], self.corners_lat[2]),
            (self.corners_long[3], self.corners_lat[3]),
        ]

    def has_foot(self):
        return len(self.corners_lat) > 0

    def get_orbit(self):
        return self.norbit

    def get_time(self):
        return self.time

    def get_strtime(self):
        return self.time_str

    def clone(self):
        acq = Aquisition(self.instr_, self.time_)
        acq.add_borep(self.pbore_)
        acq.add_naz(self.nord_az)
        acq.add_bore(self.lat, self.long)
        acq.add_subnp(self.ps)
        acq.add_subn(self.lat, self.long)
        acq.add_cornersp(self.a_ps)
        acq.add_corners(self.lat, self.long)
        acq.add_pog(self.pog)
        acq.add_pog(self.pog_h, self.pog_w)
        acq.add_coverage(self.covLat, self.covLong)
        acq.add_swaths(self.swvect)
        acq.add_vel(self.vel)
        acq.add_smearing(self.smearing)
        acq.add_ill_ise(self.inc,self.sol,self.emi)
        acq.add_subsolar(self.lat,self.long)
        acq.add_subsolarp(self.ss_p)
        acq.add_mta(self.mta)
        return acq


class Product:
    # Class of the Product required
    instr = ""
    name = ""
    mode = ""
    print_mode = ""

    #prof scenario
    metSic  = ""
    metSbnd = ""
    tar = ""
    tfr = ""
    lc = ""
    obs = ""

    boresight = False
    corners = False
    corners_latlong = False
    subnadiral = False
    subsolar = False
    pog = False
    vel = False
    smearing = False
    f_swath = False
    f_coverage = False
    mta = False
    # formats
    f_latlong = False
    f_ray = False
    f_ill_ise = False
    f_x = False
    f_inc = False
    f_emi = False
    f_pha = False
    f_naz = False
    f_sun2bore = False


    met = ""
    tar = ""
    tfr = ""
    lc = ""
    obs = ""
    vel_deg=0
    swath_deg_h=0

    def __init__(self, instr_, name_, mode_, print_mode_, print_outputs=True):

        # Class of the Product required.
        # Example of the CSV file describing:
        # instr, name,mode, format

        #     INSTRUMENT	       Product	Mode	Sign
        # MPO_SIMBIO-SYS_STC-L_P700	Corners	    LR	  33
        # MPO_SIMBIO-SYS_STC-L_P700	Subnadiral	LRD	  333
        # MPO_SIMBIO-SYS_STC-L_P700	Boresight	LIEPS 33883
        # MPO_SIMBIO-SYS_STC-L_P700	Pog	        m	  3
        # MPO_SIMBIO-SYS_STC-L_P700	VelBor	    mpd	  333
        # MPO_SIMBIO-SYS_STC-L_P700	Swath	    dm	  33

        self.instr = instr_
        self.name = name_
        self.mode = mode_
        # Numeric legacy formats exported all columns.
        self.print_mode = (
            "b" * len(print_mode_) if print_mode_.isdigit() else print_mode_
        )
        self.print_outputs = print_outputs
        if len(mode_) != len(print_mode_):
            eprint(
                f"Error in definition of product:\n   {instr_}:{name_}\n Check Product file\n Print Modes not coherent with Mode (they should have the same length)"
            )
            eprint(f"                              :\n   mode      :{mode_}\n ")
            eprint(f"                              :\n   print_mode: {print_mode_}\n ")
            exit()
        definition = PRODUCT_BY_ALIAS.get(self.name)
        if definition is not None:
            self.name, flag = definition
            setattr(self, flag, True)

        # Possible modes

        if "L" in mode_:  # lat logn
            self.f_latlong = True
        if "R" in mode_:  # ray
            self.f_ray = True
        if 'I' in mode_:  #ill_iseumination angles
            self.f_ill_ise = True
        if 'X' in mode_:  #3D point coordinates
            self.f_x = True
        if "I" in mode_:  # incidence angle
            self.f_inc = True
        if "E" in mode_:  # Emission Angles
            self.f_emi = True
        if "P" in mode_:  # Phase angle
            self.f_pha = True
        if "N" in mode_:  # Nord Azimuth
            self.f_naz = True
        if "S" in mode_:  # Nord Azimuth
            self.f_sun2bore = True


    def addScenario(self, s):
        # Example of scenario:
        #    Orbiter: 'BEPICOLOMBO MPO'
        #    Target: 'Mercury'
        #    Target Frame: 'IAU_Mercury'

        self.metSic = s["ShapeSinc"]  # mode of interpolation with Sinc
        self.metSbnd = s["ShapeSbnd"]  # mode of interpolation with subnadiral
        self.tar = s["Target"]  # target name
        self.tfr = s["Target Frame"]  # target frame
        self.lc = s["Light"]  # Light correction
        self.obs = s["Orbiter"]  # Orbiter

    def _body_position(self, body, et, positions):
        """Position of ``body`` w.r.t. the target, or None if SPICE fails."""    # ← NUOVO
        key = (body, et, self.tfr, self.lc, self.tar)
        # MICHELE: spkpos protetto: se fallisce l'errore viene riportato (funzione e motivo) e la
        #   posizione vale None
        if positions is not None and key in positions:                           # ← NUOVO
            return positions[key]                                                # ← NUOVO
        try:                                                                     # ← NUOVO
            position = spice.spkpos(*key)[0]                                     # ← NUOVO
        except SpiceyError as error:                                             # ← NUOVO
            report_spice_error("spkpos", error, epoch_context(body, et))         # ← NUOVO
            position = None                                                      # ← NUOVO
        if positions is not None:                                                # ← NUOVO
            positions[key] = position                                            # ← NUOVO
        return position                                                          # ← NUOVO

    def surface_fields(self):
        """Parameter keys in mode order, including repeated fields for CSV export.
        L2 calls 2 times L
        """
        fields = {
            "L": ("latitude", "longitude"),
            "R": ("radius",),
            "D": ("observer_distance",),
            "S": ("sun_distance",),
            "X": ("x", "y", "z"),
            "I": ("incidence",),
            "E": ("emission",),
            "P": ("phase",),
            "N": ("north_azimuth",),
            "2": (),
        }
        return [key for mode in self.mode for key in fields[mode]]

    def surface_row(self, parameters):
        """Select named values in the order specified by this product's mode."""
        return [parameters[key] for key in self.surface_fields()]

    #   convert a product considering the mode
    def convert(self, point3D, et=0, found=True, *, positions=None):
        ris = []
        
        if found and ("L" in self.mode or "R" in self.mode):
            # MICHELE: reclat protetto: errore SPICE riportato, il punto viene considerato non
            #   valido (NaN)
            try:                                                                 # ← NUOVO
                ray, longitude, latitude = spice.reclat(point3D)                 # ← NUOVO
            except SpiceyError as error:                                         # ← NUOVO
                report_spice_error("reclat", error, epoch_context(self.obs, et)) # ← NUOVO
                found = False                                                    # ← NUOVO
            else:                                                                # ← NUOVO
                long = math.degrees(longitude)                                   # ← NUOVO
                lat = math.degrees(latitude)                                     # ← NUOVO
        if found and any(field in self.mode for field in "IEPN"):
            # MICHELE: ilumin protetto: errore SPICE riportato, il punto viene considerato non
            #   valido (NaN)
            try:                                                                 # ← NUOVO
                _, _, phase, incidence, emission = spice.ilumin(                 # ← NUOVO
                    self.metSic, self.tar, et, self.tfr, self.lc, self.obs, point3D  # ← NUOVO
                )                                                                # ← NUOVO
            except SpiceyError as error:                                         # ← NUOVO
                report_spice_error("ilumin", error, epoch_context(self.obs, et)) # ← NUOVO
                found = False                                                    # ← NUOVO
            else:                                                                # ← NUOVO
                pha = math.degrees(phase)                                        # ← NUOVO
                inc = math.degrees(incidence)                                    # ← NUOVO
                emi = math.degrees(emission)                                     # ← NUOVO
        for c in self.mode:
            if c == "L":  # Lat Long
                if found:
                    ris.append(lat)
                    ris.append(long)
                else:
                    ris.append(np.nan)
                    ris.append(np.nan)

            if c == "R":  # Ray
                if found:
                    ris.append(ray)
                else:
                    ris.append(np.nan)
            if c == "D":  # Distance vs Observer
                if found:
                    # define position of obs respect target
                    position = self._body_position(self.obs, et, positions)
                    # MICHELE: posizione non disponibile per un errore SPICE -> NaN
                    if position is None:                                         # ← NUOVO
                        ris.append(np.nan)                                       # ← NUOVO
                    else:                                                        # ← NUOVO
                        ris.append(np.linalg.norm(point3D - position))           # ← NUOVO
                else:
                    ris.append(np.nan)
            if c == "S":  # Distance sun vs Observer
                if found:
                    # define position of sun respect target
                    position = self._body_position("SUN", et, positions)
                    # MICHELE: posizione non disponibile per un errore SPICE -> NaN
                    if position is None:                                         # ← NUOVO
                        ris.append(np.nan)                                       # ← NUOVO
                    else:                                                        # ← NUOVO
                        ris.append(np.linalg.norm(point3D - position))           # ← NUOVO
                else:
                    ris.append(np.nan)

            if c == "X":  # 3D coordinates xyz
                if found:
                    ris.append(point3D[0])
                    ris.append(point3D[1])
                    ris.append(point3D[2])
                else:
                    ris.append(np.nan)
                    ris.append(np.nan)
                    ris.append(np.nan)

            if c == "N":  # Distance sun vs Observer
                if found:
                    posSun = self._body_position("SUN", et, positions)
                    # MICHELE: posizione non disponibile per un errore SPICE -> NaN
                    if posSun is None:                                           # ← NUOVO
                        ris.append(np.nan)                                       # ← NUOVO
                    else:                                                        # ← NUOVO
                        ris.append(get_NordAz(point3D, posSun, inc))             # ← NUOVO
                else:
                    ris.append(np.nan)

            if c == "I":  # Incience angle
                if found:
                    ris.append(inc)
                else:
                    ris.append(np.nan)
            if c == "E":  # Emission angle
                if found:
                    ris.append(emi)
                else:
                    ris.append(np.nan)
            if c == "P":  # Phase angle
                if found:
                    ris.append(pha)
                else:
                    ris.append(np.nan)

            # Caso pog or vel
            if c == "k":  # km for pog or km/s for velocity
                if (not self.pog) & (not self.vel) & (not self.f_swath):
                    eprint(
                        "Mode [k='km' or 'km/s'] can be used only for pog or vel product"
                    )
                    exit()
                if found:
                    if self.pog:
                        ris.append(np.linalg.norm(point3D))
                    if self.vel:
                        
                        ris.append(point3D[0])
                    if self.f_swath:
                        ris.append(point3D[0] * point3D[2])
                        ris.append(point3D[1] * point3D[2])

                else:
                    ris.extend([np.nan] * (2 if self.f_swath else 1))
            if c == "m":  # m for pog or m/s for velocity
                if (
                    (not self.pog)
                    & (not self.vel)
                    & (not self.f_swath)
                    & (not self.smearing)
                ):
                    eprint(
                        "Mode m can be used only for pog or vel swath , Smearing, product"
                    )
                    exit()
                if found:
                    if self.pog:
                        ris.append(np.linalg.norm(point3D) * 1000)
                    if self.vel:
                        ris.append(point3D[0] * 1000)
                    if self.smearing:
                        ris.append(1000 * 0.25 * point3D[1] / point3D[0])
                    if self.f_swath:
                        # radh radw r
                        ris.append(point3D[0] * point3D[2] * 1000)
                        ris.append(point3D[1] * point3D[2] * 1000)
                else:
                    ris.extend([np.nan] * (2 if self.f_swath else 1))
            if c == "d":  # m for pog or m/s for velocity
                if (not self.f_swath) & (not self.vel) & (not self.mta):
                    eprint("Mode m='d' can be used only for swath, mta and vel product")
                    exit()
                if found:
                    if self.f_swath:
                        # radh radw r
                        swath_deg_h=point3D[0] * (180 / math.pi)
                        ris.append(swath_deg_h)
                        ris.append(point3D[1] * (180 / math.pi))
                    if self.vel:
                        # p[0] is the velocity in m/s
                        # p[2] is the Ray of the planet
                        vel_deg=(point3D[0] / point3D[2]) * (180.0 / math.pi)
                        ris.append(vel_deg)
                    if self.f_coverage:
                        ris.append(0)
                        ris.append(0)

                else:
                    if self.f_swath:
                        ris.append(np.nan)
                        ris.append(np.nan)
                    if self.vel:
                        ris.append(np.nan)
                    if self.f_coverage:
                        ris.append(np.nan)
                        ris.append(np.nan)
            if c == "s":  # s for semaring 1/4 : point3D[2]=pogh point3D[1]=vel
                if self.smearing:
                    ris.append(0.25 * point3D[1] / point3D[0])
                if (self.f_swath)&(self.vel):
                    ris.append(swath_deg_h/vel_deg)
            if c == "p":  # s for px
                if not self.vel:
                    pprint("Mode [p='ms/pix'] can be used only for vel product")
                    exit()
                if found:
                    if point3D[0] == 0:
                        ris.append(np.nan)
                    else:
                        ris.append(1000 * point3D[1] / point3D[0])
                else:
                    ris.append(np.nan)

        # if (len(ris)==1):
        #     return ris[0]
        # else:
        return ris

    def print(self, log_file: Path,CONSOLE_WRITE=False, compact=False):
        if compact:
            lprint(
                "       "
                + self.name
                + "("
                + self.instr
                + ") ["
                + self.mode
                + "("
                + self.print_mode
                + ")]",
                log_file,CONSOLE_WRITE,
            )
        else:
            lprint("      Instruments:" + self.instr, log_file,CONSOLE_WRITE)
            lprint("      Name       :" + self.name, log_file,CONSOLE_WRITE)
            lprint("      Mode       :" + self.mode, log_file,CONSOLE_WRITE)
            lprint("      PrintMode     :" + self.print_mode, log_file,CONSOLE_WRITE)
        if('c' in self.print_mode)|('b' in self.print_mode):
            lprint("      to be printed in CSV", log_file,CONSOLE_WRITE)
        else:
            lprint("      NOT to be printed in CSV", log_file,CONSOLE_WRITE)
        if('s' in self.print_mode)|('b' in self.print_mode):
            lprint("      to be printed in SHAPEFILE", log_file,CONSOLE_WRITE)
        else:
            lprint("      NOT to be printed in SHAPEFILE", log_file,CONSOLE_WRITE)            

    def getLabels(self,add2latlong=False):
        ris = []

        if (add2latlong):
           #(c == '2'):
            ris.append('La[°]')
            ris.append('Lo[°]')               
        else:       
            for c in self.mode:
                if (c == 'L'):
                    ris.append('La[°]')
                    ris.append('Lo[°]')
                if (c == 'R'):
                    ris.append('R[km]')
                if (c == 'D'):
                    ris.append('Di[km]')
                if (c == 'S'):
                    ris.append('2S[km]')
                if (c == 'X'):
                    ris.append('X[km]')
                    ris.append('Y[km]')
                    ris.append('Z[km]')
                if (c == 'I'):
                    ris.append('Inc[°]')
                if (c == 'E'):
                    ris.append('Emi[°]')
                if (c == 'P'):
                    ris.append('Pha[°]')
                if (c == 'N'):
                    ris.append('NaZ[°]')
                # pixel on ground
                if (c == 'k'):
                    if ((self.pog)|(self.f_swath)):
                        ris.append('h[km]')
                        ris.append('w[km]')
                    if (self.vel):
                        ris.append('[km/s]')
                        
                if (c == 'm'):
                    if ((self.pog)|(self.f_swath)):
                        ris.append('h[m]')
                        ris.append('w[m]')  
                    if (self.smearing):
                        ris.append('[ms]')
                    if (self.vel):
                        ris.append('[m/s]')
                if (c == 's'):
                    if (self.smearing):
                        ris.append('[s]')
                    if (self.f_swath):
                        ris.append('RT[s]')
                if (c == 'd'):
                    if (self.vel):
                        ris.append('AT[°/s]')
                    if (self.f_swath):
                        ris.append('h[°]')
                        ris.append('w[°]')
                    if (self.f_coverage):
                        ris.append('Lat[°]')
                        ris.append('Long[°]')
                    if (self.mta):
                        ris.append('[°]')

                if (c == 'p'):
                    ris.append('AT[ms/px]')
 
        return ris

    # Fast call without postfix
    def getNames(self,add2latlong=False):

        ris = []
        if (add2latlong):
           #(c == '2'):
            ris.append(self.name)
            ris.append(self.name)                
        else:                
            for c in self.mode:
                if (c == 'L'):
                    ris.append(self.name)
                    ris.append(self.name)
                if (c == 'S'):
                    ris.append(self.name)
                if (c == 'R'):
                    ris.append(self.name)
                if (c == 'D'):
                    ris.append(self.name)
                if (c == 'X'):
                    ris.append(self.name)
                    ris.append(self.name)
                    ris.append(self.name)
                if (c == 'I'):
                    ris.append(self.name)
                if (c == 'E'):
                    ris.append(self.name)
                if (c == 'P'):
                    ris.append(self.name)
                if (c == 'N'):
                    ris.append(self.name)
                if (c == '2'):
                    ris.append(self.name)
                    ris.append(self.name)
                # pixel on groundor vel
                if ((c == 'k')|(c == 'm')):
                    if (self.pog):
                        ris.append(self.name)
                        ris.append(self.name)
                    if (self.vel):
                        ris.append(self.name)
                    if (self.f_swath):
                        ris.append(self.name)
                        ris.append(self.name)
                    if (self.smearing):
                        ris.append(self.name)

                if (c == 'd'):
                    if ((self.vel)|(self.mta)):
                        ris.append(self.name)
                    if (self.f_swath):
                        ris.append(self.name)
                        ris.append(self.name)
                    if (self.f_coverage):
                        ris.append(self.name)
                        ris.append(self.name)
                if (c == 's'):
                    if (self.smearing):
                        ris.append(self.name)
                    if (self.f_swath):
                        ris.append(self.name)
                if c == 'p':
                    ris.append(self.name)
        return ris

    def getPrintMode(self,add2latlong=False):
        risc = []
        riss = []       
        if (add2latlong): #(c == '2'):
            index = self.mode.find('2')

            if index != -1:
                p = self.print_mode[index]
                risc.append((p=='c')|(p=='b'))
                risc.append((p=='c')|(p=='b'))
                riss.append((p=='s')|(p=='b'))
                riss.append((p=='s')|(p=='b'))               
        else:                          
            for (c,p) in zip(self.mode,self.print_mode):
                if (c == 'L'):
                    risc.append((p=='c')|(p=='b'))
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                if (c == 'S'):
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                if (c == 'R'):
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                if (c == 'D'):
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                if (c == 'X'):
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                if (c == 'I'):
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                if (c == 'E'):
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                if (c == 'P'):
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                if (c == 'N'):
                    risc.append((p=='c')|(p=='b'))
                    riss.append((p=='s')|(p=='b'))
                # pixel on groundor vel
                if ((c == 'k')|(c == 'm')):
                    if (self.pog):
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                    if (self.vel):
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                    if (self.f_swath):
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                    if (self.smearing):
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))

                if (c == 'd'):
                    if ((self.vel)|(self.mta)):
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                    if (self.f_swath):
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                    if (self.f_coverage):
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                if (c == 's'):
                    if (self.smearing):
                        risc.append((p=='c')|(p=='b'))
                        riss.append((p=='s')|(p=='b'))
                if c == 'p':
                    risc.append(p in "cb")
                    riss.append(p in "sb")
        return (risc, riss) if self.print_outputs else ([False] * len(risc), [False] * len(riss))

    # Fast call with postfix
    def getNamesPost(self,postfix,add2latlong=False):

        ris = []
        str=self.name+postfix
        if (add2latlong):
           #(c == '2'):
                ris.append(str)
                ris.append(str)                  
        else:        
            
            for c in self.mode:
                if (c == 'L'):
                    ris.append(str)
                    ris.append(str)
                if (c == 'R'):
                    ris.append(str)
                if (c == 'S'):
                    ris.append(str)
                if (c == 'D'):
                    ris.append(str)
                if (c == 'X'):
                    ris.append(str)
                    ris.append(str)
                    ris.append(str)

                if (c == 'I'):
                    ris.append(str)
                if (c == 'E'):
                    ris.append(str)
                if (c == 'P'):
                    ris.append(str)
                if (c == 'N'):
                    ris.append(str)
        return ris    
    def getInstr(self,ins,add2latlong=False):
        ris = []
        if (add2latlong):
           #(c == '2'):
                ris.append(ins)
                ris.append(ins)                  

        else:

            for c in self.mode:
                if (c == 'L'):
                    ris.append(ins)
                    ris.append(ins)
                if (c == 'R'):
                    ris.append(ins)
                if (c == 'D'):
                    ris.append(ins)
                if (c == 'X'):
                    ris.append(ins)
                    ris.append(ins)
                    ris.append(ins)

                if (c == 'I'):
                    ris.append(ins)
                if (c == 'E'):
                    ris.append(ins)
                if (c == 'P'):
                    ris.append(ins)
                if (c == 'N'):
                    ris.append(ins)
                if (c == 'S'):
                    ris.append(ins)
                # pixel on groundor vel
                if ((c == 'k')|(c == 'm')):
                    if (self.pog):
                        ris.append(ins)
                        ris.append(ins)
                    if (self.f_swath):
                        ris.append(ins)
                        ris.append(ins)
                    if (self.smearing):
                        ris.append(ins)
                    if (self.vel):
                        ris.append(ins)
                if ((c == 'd')):
                    if (self.f_swath):
                        ris.append(ins)
                        ris.append(ins)
                    if (self.f_coverage):
                        ris.append(ins)
                        ris.append(ins)
                    if (self.mta):
                        ris.append(ins)
                    if (self.vel):
                        ris.append(ins)
                if (c == 'p'):
                    ris.append(ins)
                if (c == 's'):
                    if (self.smearing):
                        ris.append(ins)  
                    if (self.f_swath):
                        ris.append(ins)  

        return ris


def listproducts(lookforins, Products):
    lp = []
    for p_ in Products:
        if (p_.instr == lookforins) | (p_.instr == "ALL"):
            lp.append(p_)
    return lp

def has_print_mode_bs(products):
    return any(
        'b' in p.print_mode or 's' in p.print_mode
        for p in products
    )
def has_print_mode_bc(products):
    return any(
        'b' in p.print_mode or 'c' in p.print_mode
        for p in products
    )




class Timeline:
    #               starting_time   string et
    #               stop_time       string et
    #               tstep           float seconds
    #               instr_          instrument
    # MICHELE2: windows = {strumento: (prima riga, prima colonna, ultima riga, ultima colonna)}
    #   letta da timeline_Dic.txt; gli strumenti senza finestra usano il FoV intero
    #               windows         {instrument: pixel window} (optional)        # ← NUOVO
    def __init__(self, starting_time, stop_time, tstep, instr_,is_et=False, windows=None):  # ← NUOVO
        if is_et:
            self.t0 = float(starting_time)
            self.te = float(stop_time)

            # MICHELE: et2utc protetto: errore SPICE riportato (funzione e motivo), poi uscita
            #   pulita
            self.t0_str = spice_call(                                            # ← NUOVO
                spice.et2utc, self.t0, 'ISOC', 3, context="timeline start time"  # ← NUOVO
            )                                                                    # ← NUOVO
            self.te_str = spice_call(                                            # ← NUOVO
                spice.et2utc, self.te, 'ISOC', 3, context="timeline stop time"   # ← NUOVO
            )                                                                    # ← NUOVO

        else:
            self.t0_str = starting_time
            self.te_str = stop_time

            # MICHELE: str2et protetto: l'errore SPICE viene riportato con funzione e motivo, poi si
            #   esce come prima
            # An invalid date is reported (SPICE function and reason) and        # ← NUOVO
            # stops SOIM, as before.                                             # ← NUOVO
            try:
                self.t0 = spice_call(                                            # ← NUOVO
                    spice.str2et, starting_time,                                 # ← NUOVO
                    context=f"Starting Date in timeline is not correct: {starting_time}",  # ← NUOVO
                )                                                                # ← NUOVO
                self.te = spice_call(                                            # ← NUOVO
                    spice.str2et, stop_time,                                     # ← NUOVO
                    context=f"Stop Date in timeline is not correct: {stop_time}",  # ← NUOVO
                )                                                                # ← NUOVO
            except SpiceCallError:                                               # ← NUOVO
                exit(1)                                                          # ← NUOVO

        self.dt = float(tstep)
        self.instr = instr_
        # MICHELE2: finestra di pixel per strumento (solo quelli che la hanno)
        self.windows = {k: v for k, v in (windows or {}).items() if k in instr_} # ← NUOVO

        self.t = np.arange(self.t0, self.te, self.dt)

    # MICHELE2: finestra di pixel dello strumento ins (None = FoV intero)
    def window(self, ins):                                                       # ← NUOVO
        return self.windows.get(ins)                                             # ← NUOVO

    def add_incidence(self, inc):
        self.incidence = inc

    # Convert timeline to string
    def tostring(self):
        s = self.t0_str + " " + self.te_str + "d" + str(self.dt)
        s = s.replace(" ", "_")
        s = s.replace(":", ".")
        return s

    # Print details on the output window
    def print(self, log_file):
        tb = PrettyTable(header=False)
        # tb=Table(show_header=False)
        # tb.add_column()
        # tb.add_column()
        tb.add_row(["Start Time", f"{self.t0_str} ({self.t0})"])
        tb.add_row(["End Time", f"{self.te_str} ({self.te})"])
        tb.add_row(["t_step", f"{self.dt} s"], divider=True)
        # MICHELE2: nel log anche la finestra di pixel di ogni strumento
        for ins in self.instr:                                                   # ← NUOVO
            tb.add_row([f"FoV {ins}", window_text(self.window(ins), ins)])       # ← NUOVO
        st4 = ""
        for x in self.instr:
            st4 = st4 + "  " + x

        dur = self.te - self.t0
        dur_min = (dur) / 60
        dur = f"{dur:.2f}"
        dur_min = f"{dur_min:.2f}"
        tb.add_row(["Duration", f"{dur} s= {dur_min} m"])
        # lprint("      Duration "+str(dur)+"s ="+str(dur_min)+"m")
        tb.add_row(["N-Acq", str(len(self.t))])
        # lprint("      "+st5)
        with open(log_file, "a") as fl:
            fl.write(str(tb) + "\n")

    # write to file
    # Write a csv file with first row  title_cols1
    # second row title_cols2
    # third row title_cols2
    # followed by the row of risINS

    def write2file(
        self,
        namefile,
        title_cols1,
        title_cols2,
        title_cols3,
        risINS,
        log_file: Path,
        tab=";",
        *,
        print_csv=None,
        append=False,
    ):
        if print_csv is None:
            print_csv = [True] * len(title_cols1)
        with open(
            namefile, "a" if append else "w", newline="", encoding="utf-8-sig"
        ) as file:
            writer = csv.writer(file)
            if not append:
                for header in (title_cols1, title_cols2, title_cols3):
                    writer.writerow(
                        [value for value, keep in zip(header, print_csv) if keep]
                    )
            for row in risINS:
                writer.writerow([value for value, keep in zip(row, print_csv) if keep])
        lprint("Done writing", log_file)



    def removeNights(self ,ins, Scenario, log_file):
        
        # Per ora ins[0]  *123#
        index_ins=0
        metsinc_=Scenario["ShapeSinc"]
        metsbnd_=Scenario["ShapeSbnd"]
        tar_=Scenario["Target"]
        tfr_=Scenario["Target Frame"]
        lc_=Scenario["Light"]
        obs_=Scenario["Orbiter"]
        # MICHELE: bods2c/getfov protetti: errore SPICE riportato (funzione e motivo), poi uscita
        #   pulita
        ins_id = spice_call(                                                     # ← NUOVO
            spice.bods2c, ins[index_ins], context=f"instrument {ins[index_ins]}" # ← NUOVO
        )                                                                        # ← NUOVO

        # MICHELE2: FoV (frame e boresight) ridotto alla finestra di pixel della timeline, se c'e':
        #   il controllo giorno/notte usa il centro della finestra
        fr, Bor, FOVBoundaryVectors, _, _ = instrument_fov(                      # ← NUOVO
            ins[index_ins], ins_id, self.window(ins[index_ins])                  # ← NUOVO
        )                                                                        # ← NUOVO
        p=Product(ins[index_ins], "Boresight", "I", '0', False)
        p.addScenario(Scenario)
        net=1
        it = 0
        timelines=[]
        lprint("  > [index inc°]  [index inc°]        < Removing darksides", log_file)                                    

        while it < len(self.t):

            if (net==1):
                t = time.time()

            et = self.t[it]  

            
            d ,inc=func_dayside_plus_inc(et, p,fr, Bor)   #remove inc


            if d:
                et0=et
                nextsunrise_index=it
            else:
                nextsunrise_index = find_first_sunrise_index(
                    self.t, func_dayside, et, p, fr, Bor
                )

                if nextsunrise_index is None:
                    break

                et0 = self.t[nextsunrise_index]
                
            nextsunset_index = find_first_sunset_index(
                                    self.t, func_dayside, et0, p, fr, Bor
                                )

            et1=self.t[nextsunset_index]

            # MICHELE2: i pezzi diurni conservano la finestra di pixel
            tln=Timeline(et0, et1, self.dt, [ins[index_ins]],True, windows=self.windows)  # ← NUOVO
            # MICHELE2: il pezzo diurno contiene esattamente le acquisizioni originali dalla
            #   prima all'ultima diurna (incluse). Prima veniva ricalcolato con
            #   arange(et0, et1, dt), che esclude et1: si perdeva sempre l'ultima
            #   acquisizione diurna (e un pezzo di una sola acquisizione restava vuoto)
            tln.t = self.t[nextsunrise_index:nextsunset_index + 1].copy()       # ← NUOVO
            timelines.append(tln)

            d ,inc0=func_dayside_plus_inc(et0, p,fr, Bor) #remove inc
            d ,inc1=func_dayside_plus_inc(et1, p,fr, Bor) #remove inc
            
            lprint(f"  >[{nextsunrise_index}  {inc0}][{nextsunset_index}  {inc1}]", log_file)                                    
            
            it = nextsunset_index+1  # night frame after last sunset

            if (net==1):
                elapsed = time.time() - t
                #wprint('Wait '+timelog(elapsed*len(self.t)))
            net=net+1
        
        return  timelines



def epoch2orbs(et):
    origin = 827529239.6856
    duration = 8503.3919
    return math.floor((et - origin) / duration)


def get_NordAz(x, posSun, solar):

    if solar >= 90:
        return np.nan

    # MICHELE: reclat/latrec protetti: un errore SPICE viene riportato e il nord-azimut vale NaN (le
    #   altre righe NUOVO sono solo re-indentate)
    dlat = 0.001                                                                 # ← NUOVO
    dlon = 0.001                                                                 # ← NUOVO
    function = "reclat"                                                          # ← NUOVO
    try:                                                                         # ← NUOVO
        radius, lon, lat = spice.reclat(x)                                       # ← NUOVO

        function = "latrec"                                                      # ← NUOVO
        if lat + dlat > np.pi / 2:
            xn = spice.latrec(radius, lon, lat - dlat)
            n = x - xn
        else:
            xn = spice.latrec(radius, lon, lat + dlat)
            n = xn - x

        if lon + dlon > np.pi:
            xe = spice.latrec(radius, lon - dlon, lat)
            e = x - xe
        else:
            xe = spice.latrec(radius, lon + dlon, lat)
            e = xe - x
    except SpiceyError as error:                                                 # ← NUOVO
        report_spice_error(function, error, "north azimuth")                     # ← NUOVO
        return np.nan                                                            # ← NUOVO

    n = n / np.linalg.norm(n)                                                    # ← NUOVO
    e = e / np.linalg.norm(e)                                                    # ← NUOVO

    s = posSun - x                                                               # ← NUOVO

    r2 = e - np.dot(n, e) * n                                                    # ← NUOVO
    r2 = r2 / np.linalg.norm(r2)                                                 # ← NUOVO

    R = np.vstack((n, r2, np.cross(n, r2)))                                      # ← NUOVO
    s = R @ s                                                                    # ← NUOVO

    azimuth = (180.0 / np.pi) * np.arctan2(s[1], s[0])                           # ← NUOVO
    if azimuth < 0:                                                              # ← NUOVO
        azimuth += 360.0                                                         # ← NUOVO
    return azimuth                                                               # ← NUOVO




def find_first_sunrise_index(timeline, func_dayside, t0, P,frBor, Bor):
    t1=t0+138*60*3/4 #138*60*3/4
    return  search_first_sunrise_index(timeline, func_dayside, t0, t1,P,frBor, Bor)


def find_first_sunset_index(timeline, func_dayside, t0, P,frBor, Bor):
    t1=t0+138*60*3/4 #138*60*3/4
    return  search_first_sunset_index(timeline, func_dayside, t0, t1,P,frBor, Bor)


def search_first_sunrise_index(timeline, func_dayside, t0, t1,P,frBor, Bor):

    n = len(timeline)

    # Indici dei tempi che racchiudono la transizione
    i0 = np.searchsorted(timeline, t0)
    i1 = min(np.searchsorted(timeline, t1), n-1)

    # Verifica che esista ancora un intervallo da analizzare
    if i0 >= n:
        return None

    # Verifica che la transizione avvenga nell'intervallo
    if func_dayside(timeline[i0], P, frBor, Bor):
        return i0

    if not func_dayside(timeline[i1], P, frBor, Bor):
        return None

    # Ricerca binaria
    while i1 - i0 > 1:

        im = (i0 + i1) // 2

        if func_dayside(timeline[im], P, frBor, Bor):
            i1 = im
        else:
            i0 = im

    return i1

def search_first_sunset_index(timeline, func_dayside, t0, t1,P,frBor, Bor):

    # Indici dei tempi che racchiudono la transizione
    i0 = np.searchsorted(timeline, t0)
    i1 = np.searchsorted(timeline, t1)

    # Ricerca binaria
    while i1 - i0 > 1:

        im = (i0 + i1) // 2
        #console.print(f"{i0} {i1} {im}:{func_dayside(timeline[im],P,frBor, Bor)}")

        if not func_dayside(timeline[im],P,frBor, Bor):
            i1 = im
        else:
            i0 = im

    return i1-1

# MICHELE: nuova funzione: sincpt/ilumin protetti; se il boresight non interseca il pianeta o SPICE
#   fallisce, l'istante e' considerato notte (prima andava in crash)
def boresight_incidence(et, P: Product, frBor, Bor):                             # ← NUOVO
    """Boresight solar incidence [rad] at ``et``.

    Returns NaN (treated as night side) when the boresight misses the target
    or SPICE fails; SPICE failures are reported on the console.
    """                                                                          # ← NUOVO
    try:                                                                         # ← NUOVO
        point_bor, _, _ = spice.sincpt(P.metSic, P.tar, et, P.tfr, P.lc, P.obs, frBor, Bor)  # ← NUOVO
    except NotFoundError:                                                        # ← NUOVO
        return np.nan                                                            # ← NUOVO
    except SpiceNOFRAMECONNECT as error:                                         # ← NUOVO
        raise missing_attitude_error(P.instr, frBor, et, "sincpt", error) from error  # ← NUOVO
    except SpiceyError as error:                                                 # ← NUOVO
        report_spice_error("sincpt", error, epoch_context(P.instr, et))          # ← NUOVO
        return np.nan                                                            # ← NUOVO
    try:                                                                         # ← NUOVO
        _, _, _, incidence, _ = spice.ilumin(P.metSic, P.tar, et, P.tfr, P.lc, P.obs, point_bor)  # ← NUOVO
    except SpiceyError as error:                                                 # ← NUOVO
        report_spice_error("ilumin", error, epoch_context(P.instr, et))          # ← NUOVO
        return np.nan                                                            # ← NUOVO
    return incidence                                                             # ← NUOVO


def func_dayside(et, P: Product,frBor, Bor):                                     # ← NUOVO
     # MICHELE: usa boresight_incidence (gestione degli errori SPICE)
     incidence = boresight_incidence(et, P, frBor, Bor)                          # ← NUOVO
     #console.print(f'DAY-NIGHT SIDE: Jumping to next orbit: current incidence {incidence*180/3.1415}'  )
     return bool(incidence<1.57079633)  #90° (False if NaN)                      # ← NUOVO
def func_dayside_plus_inc(et, P: Product,frBor, Bor):
     # MICHELE: usa boresight_incidence (gestione degli errori SPICE)
     incidence = boresight_incidence(et, P, frBor, Bor)                          # ← NUOVO
     #console.print(f'DAY-NIGHT SIDE: Jumping to next orbit: current incidence {incidence*180/3.1415}'  )
     return bool(incidence<1.57079633),(np.degrees(incidence))  #90°             # ← NUOVO