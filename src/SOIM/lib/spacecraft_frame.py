# MICHELE2: nuovo file
"""Spacecraft reference frame chosen in the scenario (tag ``SpacecraftFrame``).

The instrument frames are defined in the FK as fixed (TK) rotations relative to
the spacecraft frame of the orbiter (for BepiColombo MPO: ``MPO_SPACECRAFT``),
whose orientation comes from the CK attitude kernels. With, for example,

    SpacecraftFrame: 'MPO_SPACECRAFT_PLAN'

in scenario_Dic.yml, every TK frame relative to the spacecraft frame is linked
to ``MPO_SPACECRAFT_PLAN`` instead. This is done ONLY in the SPICE kernel pool
in memory (spice.pcpool) after the metakernel is loaded: the kernel files are
never modified. Useful when the planning CK covers an interval that the
MPO_SPACECRAFT mapping segments do not (they are shrunk by one minute on each
side, see the FK bc_mpo_v*.tf).

The frames centred on a spacecraft part (e.g. -121600 SIMBIO-SYS) are also
centred on the spacecraft itself (about 1 m away), because the position of
those parts is given in the MPO_SPACECRAFT frame and would be needed by
sincpt with light-time correction.

Without the tag (or with the spacecraft frame itself) nothing changes.
"""

# MICHELE2: PERCHE' ESISTE QUESTO MODULO (memoria del problema, dicembre 2026)
#
#   Problema. Nei kernel ESA di pianificazione (es. bc_mtp.tm) l'assetto pianificato e'
#   dato per il frame MPO_SPACECRAFT_PLAN (CK con SCLK fittizio -121999). In coda a ogni
#   CK di pianificazione c'e' un segmento di "mappatura" (SCLK vero) che collega
#   MPO_SPACECRAFT_PLAN a MPO_SPACECRAFT; per scelta ESA questi segmenti sono ristretti
#   di UN MINUTO per lato (FK bc_mpo_v41.tf, sezione "MPO Spacecraft Planning Frame").
#   Esempio con bc_mtp.tm (MTP del 14-Mar-2027):
#     MPO_SPACECRAFT_PLAN  14-Mar-2027 02:43:52 -> 09-May-2027 02:43:01
#     MPO_SPACECRAFT       14-Mar-2027 02:44:52 -> 11-Apr-2027 10:58:34,
#                          11-Apr-2027 11:00:29 -> ...
#   Le timeline che coincidono con i bordi del CK di pianificazione (il primo e l'ultimo
#   minuto, e i buchi tra un segmento e l'altro) restano senza assetto per MPO_SPACECRAFT
#   e SOIM si fermava con SPICE(NOFRAMECONNECT).
#
#   Vincolo. I kernel non si possono modificare (FK e CK sono quelli ufficiali ESA) e
#   ESA non estende il frame kernel/segmenti di MPO_SPACECRAFT a tutto l'intervallo.
#
#   Soluzione adottata (solo in memoria, nel kernel pool di SPICE, dopo il metakernel):
#   1) i frame TK definiti relativi a MPO_SPACECRAFT (gli strumenti, 37 variabili
#      TKFRAME_*_RELATIVE con i kernel attuali) vengono agganciati al frame scelto nello
#      scenario (MPO_SPACECRAFT_PLAN). I due frame hanno gli stessi assi (il segmento di
#      mappatura e' una identita'): verificato che dove esistono entrambi la rotazione
#      dello strumento e' identica;
#   2) RICALCOLO DEI CENTRI rispetto a -121. Il punto 1 da solo non basta: con la
#      correzione di aberrazione (LT, LT+S, CN+S) sincpt usa anche la posizione del
#      CENTRO del frame dello strumento. Nell'FK i frame degli strumenti e
#      MPO_SPACECRAFT_PLAN hanno come centro una parte della struttura (es. -121600
#      SIMBIO-SYS per HRIC, -121000 per MPO_SPACECRAFT_PLAN); la posizione di queste
#      parti rispetto allo spacecraft (-121) e' data dall'SPK di struttura ESPRESSO NEL
#      FRAME MPO_SPACECRAFT, quindi senza il suo assetto SPICE fallisce ancora (con
#      'NONE' invece funziona). Per questo ogni FRAME_*_CENTER con un ID di parte dello
#      spacecraft (-121999 ... -121000) viene posto a -121 (90 variabili con i kernel
#      attuali). Effetto misurato: le parti distano ~1 m da -121 (-121000: 0.86 m,
#      -121600: 1.25 m) e il punto a terra del boresight non cambia (differenza 0.0 m),
#      perche' il centro serve solo per l'istante a cui valutare l'orientazione.
#
#   Requisito per altri frame in futuro: il frame scritto in SpacecraftFrame deve avere
#   gli STESSI ASSI di MPO_SPACECRAFT (come MPO_SPACECRAFT_PLAN), perche' le rotazioni
#   degli strumenti nell'FK sono definite rispetto a quegli assi.

import rich_click as click
import spiceypy as spice

from SOIM.lib.spice_errors import spice_call

# MICHELE2: frame gia' applicato in questo processo (i worker lo applicano una sola volta)
_applied = None


def spacecraft_frame_name(orbiter):
    """Nominal spacecraft frame of the orbiter (e.g. MPO_SPACECRAFT)."""
    code = spice_call(spice.bods2c, orbiter, context=f"orbiter {orbiter}")
    # convenzione NAIF: frame dello spacecraft = ID del corpo * 1000 (-121 -> -121000)
    name = spice.frmnam(code * 1000)
    if not name:
        raise click.ClickException(
            f"No spacecraft frame with ID {code * 1000} for orbiter {orbiter}"
        )
    return name


def apply_spacecraft_frame(scenario):
    """Link the instrument frames to scenario['SpacecraftFrame'] (if given).

    Returns the list of the re-linked frame variables (empty if nothing
    changed). Safe to call many times in the same process.
    """
    global _applied
    target = scenario.get("SpacecraftFrame")
    if not target:
        return []
    target = str(target).strip().upper()
    if _applied == target:
        return []

    if spice.namfrm(target) == 0:
        raise click.ClickException(
            f"SpacecraftFrame '{target}' is not a frame defined in the loaded kernels"
        )
    base = spacecraft_frame_name(scenario["Orbiter"]).upper()
    changed = []
    if target != base:
        found, names = _pool_names("TKFRAME_*_RELATIVE")
        for name in names if found else []:
            value = spice.gcpool(name, 0, 1)
            if value and value[0].strip().upper() == base:
                spice.pcpool(name, [target])
                changed.append(name)
        if not changed:
            raise click.ClickException(
                f"SpacecraftFrame '{target}': no frame is defined relative to {base}"
            )
        # MICHELE2: con la correzione di aberrazione (LT, LT+S) sincpt usa anche la
        #   posizione del CENTRO del frame. I frame degli strumenti e MPO_SPACECRAFT_PLAN
        #   hanno come centro un punto della struttura (es. -121600 SIMBIO-SYS, -121000),
        #   la cui posizione e' data da un SPK espresso nel frame MPO_SPACECRAFT: senza il
        #   suo assetto SPICE fallirebbe comunque. Questi frame vengono quindi centrati
        #   sullo spacecraft (-121): lo spostamento e' di circa 1 m e il punto a terra
        #   non cambia (verificato: differenza 0 m)
        code = spice_call(spice.bods2c, scenario["Orbiter"], context="orbiter")
        changed += _recenter_on_spacecraft(code)
    _applied = target
    return changed


def _recenter_on_spacecraft(code):
    """Set to ``code`` the centre of the frames centred on a spacecraft part.

    Spacecraft parts have IDs code*1000 - 999 ... code*1000 (e.g. -121999 ...
    -121000 for MPO).
    """
    low, high = sorted((code * 1000, code * 1000 - 999))
    changed = []
    found, names = _pool_names("FRAME_*_CENTER")
    for name in names if found else []:
        _, kind = spice.dtpool(name)
        if kind != "N":
            continue
        centre = int(spice.gdpool(name, 0, 1)[0])
        if low <= centre <= high:
            spice.pipool(name, [code])
            changed.append(name)
    return changed


def _pool_names(template):
    names = []
    start = 0
    while True:
        try:
            chunk = spice.gnpool(template, start, 200)
        except spice.utils.exceptions.NotFoundError:
            break
        if not chunk:
            break
        names.extend(chunk)
        if len(chunk) < 200:
            break
        start += len(chunk)
    return bool(names), names
