import csv
import math
# MICHELE: serve per data e ora nel prefisso dei messaggi [INFO]
import time                                                                      # ← NUOVO
from os import environ
from sys import exit

import rich_click as click
# MICHELE: import per la gestione degli errori SPICE (modulo lib/spice_errors.py)
from rich.markup import escape                                                   # ← NUOVO
from spiceypy import et2utc  # noqa: F401  (kept for backward compatibility)     # ← NUOVO
from rich.table import Table
from rich.panel import Panel
from rich.text import Text

from SOIM.lib.console import console
from pathlib import Path
from prettytable import PrettyTable


class MSG:
    WARNING = "[yellow][WARNINIG][/yellow]"
    INFO = "[green][INFO][/green]"
    ERROR = "[red][ERROR][/red]"


# MICHELE: prefisso "[dataToraZ INFO  soim]" (o "[dataToraZ ERROR soim]") per i messaggi sul
#   terminale; ora in UTC (suffisso Z), livello allineato a 5 caratteri ("INFO " / "ERROR");
#   "\[" e' la parentesi quadra letterale per rich, il livello resta colorato
def stamp(level="INFO"):                                                         # ← NUOVO
    color = {"INFO": "green", "ERROR": "red", "WARNING": "yellow"}.get(level, "white")  # ← NUOVO
    now = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())                     # ← NUOVO
    return f"\\[{now} [{color}]{level:<5}[/{color}] soim]"                       # ← NUOVO


# MICHELE: aggiunti function/error: il messaggio indica la funzione SPICE fallita e il motivo, e
#   viene scritto anche nel log del terminale
def missing_attitude_error(instrument, frame, epoch, function="sincpt", error=None):  # ← NUOVO
    """Report a missing-attitude SPICE failure and build the exception to raise."""  # ← NUOVO
    from SOIM.lib.spice_errors import safe_et2utc, spice_reason                  # ← NUOVO

    utc = safe_et2utc(epoch, "ISOC", 3, report=False)                            # ← NUOVO
    reason = spice_reason(error) if error is not None else "SPICE(NOFRAMECONNECT)"  # ← NUOVO
    message = (                                                                  # ← NUOVO
        f"SPICE {function} failed: cannot resolve the attitude for {instrument} "  # ← NUOVO
        f"(frame {frame}) at {utc} UTC ({reason}). "                             # ← NUOVO
        "Check that the metakernel loads a spacecraft attitude kernel (CK) "
        "covering this time and its matching spacecraft clock kernel (SCLK)."
    )
    console.print(f"{MSG.ERROR} {escape(message)}", soft_wrap=True)              # ← NUOVO
    return click.ClickException(message)                                         # ← NUOVO


def wprint(wstr):
    if environ.get("SOIM_DEBUG") == "1":
        console.print(f"{MSG.WARNING} " + wstr)


def lprint(lstr,log_file,CONSOLE_WRITE=False):
     with open(log_file,'a') as fl:
         fl.write(f"{lstr}\n")
     if (CONSOLE_WRITE):
        console.print(f"{MSG.INFO} "+lstr)


def eprint(lstr):
    console.print(f"{MSG.ERROR} "+lstr)

def pprint(lstr,tp:str="ERROR",cl:str='red'):
    p=Panel(Text(lstr),border_style=cl,title=tp,title_align='left')
    console.print(p)

def print_dic(dct,log_file:Path):
    # tb=Table.grid()
    tb=PrettyTable()
    tb.field_names = ["Instrument","","Amount"]
    # tb.add_column("Instrument")
    # tb.add_column()
    # tb.add_column("Amount")
    for item in dct.keys():  # dct.iteritems() in Python 2
        tb.add_row([item,'    ',f"[cyan]{dct[item]}[/cyan]"])
        # console.print(f"{MSG.INFO} "+"   {} ({})".format(item, amount))
    with open(log_file,'a') as fl:
        fl.write(str(tb)+"\n")
    # console.print(tb)
        
def soimExit(error=False):
    # console.save_text(environ['SOIM_LOG'], styles=False)
    if error:
        exit(1)
    else:
        exit(0)

#risTIME is a list of items 
#   [a 2 3]
#   [b 2 3]
#   [c 2 3]
#   [d 2 3]
#risINS  is a list (same length) of items 
#   [a e 8]
#   [b f 8]
#   [c g 8]
#   [d f 8]
#result is a horizontal merging
#   [a 2 3  a e 8]
#   [b 2 3  b f 8]
#   [c 2 3  c g 8]
#   [d 2 3  d f 8]
def appendHOR(risTIME,risINS):
    if len(risTIME)==0:
        return risINS
    else:
        merged=[]
        for x in range(len(risTIME)):
            l1=risTIME[x]
            l2=risINS[x]
            merged.append(l1+l2)
        return merged

# Area of a triangle defined by 3d points
def getAof3D(p0,p1,p2): 
    x1=p0[0]
    y1=p0[1]
    z1=p0[2]
    x2=p1[0]
    y2=p1[1]
    z2=p1[2]
    x3=p2[0]
    y3=p2[1]
    z3=p2[2]
           
    return 0.5*math.sqrt( (x2*y1 - x3*y1 - x1*y2 + x3*y2 + x1*y3 - x2*y3)^2 + (x2*z1 - x3*z1 - x1*z2 + x3*z2 + x1*z3 - x2*z3)^2 + (y2*z1 - y3*z1 - y1*z2 + y3*z2 + y1*z3 - y2*z3)^2 ) 

# Area of quadrangle defined by 3d points (clockwise)
def getAof3D(p0,p1,p2,p3): 
    return getAof3D(p0,p1,p2)+getAof3D(p0,p2,p3)
# Area of quadrangle defined by 3d points (clockwise)
# we assume followoing position
#
#  c0            c1
#  p0  --------  p1
#  |             |
#  |             |
#  |             |
#  |             |
#  |             |
#  c3            c2
#  p3  --------  p2

def getOverATof3D(p0,p1,p2,p3,c0,c1,c2,c3): 
    return getAof3D(p0,p1,c2,c3)/getAof3D(p0,p1,p2,p3)
