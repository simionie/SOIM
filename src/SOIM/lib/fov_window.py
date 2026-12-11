# MICHELE2: nuovo file
"""Instrument field of view, optionally reduced to a pixel window.

A line of ``timeline_Dic.txt`` may give, after the instrument (frame) name, a
detector window of 4 integers::

    <start> | <step> | <stop> | MPO_SIMBIO-SYS_HRIC_FPA  L0 C0 L1 C1

ORDER OF THE 4 VALUES (as given by the instrument command):
    L0 = first line (row),  C0 = first column,
    L1 = last line (row),   C1 = last column.
All values are numbered from 0 and first/last values are included. Without the
4 values the full FoV of the instrument is used. The meaning depends on the
instrument (see WINDOW_RULES):

HRIC (MPO_SIMBIO-SYS_HRIC_*), 2D frame detector:
    lines are pixels (0-2047); COLUMNS ARE BLOCKS OF 64 PIXELS (0-31):
        first column pixel = C0 * 64
        last column pixel  = (C1 + 1) * 64 - 1
    "0 0 2047 31" is the full detector.

VIHI (MPO_SIMBIO-SYS_VIHI_*), push broom slit (kernel: 256 samples x 1 line)
on a 264 x 264 detector (IK: "Detector Array Size 264x264"):
    COLUMNS ARE DETECTOR COLUMNS (0-263, not multiplied by 64) ALONG THE SLIT,
    i.e. the kernel samples (across track). The 256 spatial pixels of the kernel
    FoV are the detector columns 4-259 (slit_first_column = 4); columns outside
    are mapped by extending the FoV with the same pixel scale. Lines are the
    detector rows (0-263, spectral direction): they are checked but do not
    change the footprint.
    "8 4 263 259" (256 x 256 pixels) is the full slit; "8 68 263 131" is a slit
    of 64 spatial pixels.

STC (MPO_SIMBIO-SYS_STC_FPA only), one 2048 x 2048 detector shared by the two
channels STC-H and STC-L. The kernels give no FoV for STC_FPA, so the window
(lines 0-2047, COLUMNS IN BLOCKS OF 64 PIXELS as HRIC) is computed in the frame
of the channel that contains it, chosen from the lines (IK detector layout):
    STC-H: lines 32-820,   STC-L: lines 1227-2016,   both: column blocks 9-22
    (= detector columns 576-1471, the 896 columns of each channel).
A window outside one channel is an error. Lines -> angle along track: linear
fit through the boresights of the channel filters (FK frames + IK FoVs:
STC-H F750 32-95, F420 240-303, P700 437-820; STC-L F920 1953-2016, F550
1745-1808, P700 1227-1610); in both channels the lines grow towards +X.
Columns -> angle across track: the channel FoV (CROSS_ANGLE) over its 896
columns, first column (576) on the +Y side (IK drawings). The IK table
numbers are taken as numbered from 0, like timeline_Dic.txt (576 = 9 * 64).
STC_FPA without a window, STC-H, STC-L and the STC filters are unchanged.

Other instruments: lines and columns are pixels (column block = 1).

The kernels (IK tables "First Pixel"/"Last Pixel") number the pixels from 1, so
1 is added to each pixel value before computing the window.

Frame detector convention (HRIC): lines run along X (along track), samples
along Y. LINE 1 IS ON THE -X SIDE, as implied by the filter frames of the FK
(bc_mpo_v41.tf: the MPO_SIMBIO-SYS_HRIC_FPAN/F550/F750/F880 boresights), so that
e.g. the window "938 0 1577 31" of MPO_SIMBIO-SYS_HRIC_FPA (lines 939-1578,
samples 1-2048 in the kernel numbering) coincides with the FoV of
MPO_SIMBIO-SYS_HRIC_FPAN. NOTE: the IK drawing/tables (bc_mpo_simbio-sys_v11.ti)
put line 1 on the +X side instead; the kernels are inconsistent and SOIM follows
the FK. Sample 1 is on the -Y side (IK; the FK says nothing about samples).
The 4 corners returned by getfov are therefore::

    V3 (+X,-Y) = line last, sample 1      V0 (+X,+Y) = line last, sample last
    V2 (-X,-Y) = line 1,    sample 1      V1 (-X,+Y) = line 1,    sample last

Slit convention (VIHI, IK drawing and table "Horiz. FOV Start 1.833"): spatial
pixel 1 of the kernel FoV (detector column 4) is on the +Y side.
"""

import rich_click as click
import numpy as np
import spiceypy as spice

from SOIM.lib.spice_errors import spice_call

# MICHELE2: regole della finestra per strumento (prefisso del nome):
#   - "frame": righe = pixel lungo X, colonne = pixel lungo Y a blocchi di column_block
#     pixel (HRIC: blocchi di 64 nel comando di strumento);
#   - "slit": colonne = colonne del detector lungo la fenditura (trasversali alla
#     traccia, lungo Y, i "samples" del kernel), righe = direzione spettrale (solo
#     controllate, non cambiano l'impronta) (VIHI). Il detector di VIHI e' 264 x 264: i
#     256 pixel spaziali del FoV del kernel sono le colonne slit_first_column (4) - 259
#     MICHELE2: corretto: prima righe e colonne erano invertite (righe lungo la fenditura)
#   Gli strumenti non elencati sono "frame" con colonne in pixel (column_block = 1).
WINDOW_RULES = {                                                                 # ← NUOVO
    "MPO_SIMBIO-SYS_HRIC": {"kind": "frame", "column_block": 64},                # ← NUOVO
    "MPO_SIMBIO-SYS_VIHI": {"kind": "slit", "column_block": 1,                   # ← NUOVO
                            "detector_rows": 264, "detector_columns": 264,       # ← NUOVO
                            "slit_first_column": 4},                             # ← NUOVO
}                                                                                # ← NUOVO
DEFAULT_RULE = {"kind": "frame", "column_block": 1}                              # ← NUOVO
# MICHELE2: STC: la finestra si scrive solo dopo MPO_SIMBIO-SYS_STC_FPA, in coordinate del
#   detector intero (righe 0-2047, colonne a blocchi di 64 come HRIC). STC_FPA non ha un
#   FoV nei kernel: la finestra viene calcolata nel frame del canale (STC-H o STC-L) che
#   la contiene, scelto in base alle righe. Righe dei canali e dei filtri dalla tabella
#   dell'IK (bc_mpo_simbio-sys_v11.ti, "Detector Layouts"); i kernel non vengono modificati
WINDOW_RULES["MPO_SIMBIO-SYS_STC_FPA"] = {                                       # ← NUOVO
    "kind": "stc", "column_block": 64, "column_blocks": (9, 22),                 # ← NUOVO
    "channels": {                                                                # ← NUOVO
        "MPO_SIMBIO-SYS_STC-H": {"lines": (32, 820),                             # ← NUOVO
                                 "filters": {"F750": (32, 95), "F420": (240, 303),  # ← NUOVO
                                             "P700": (437, 820)}},               # ← NUOVO
        "MPO_SIMBIO-SYS_STC-L": {"lines": (1227, 2016),                          # ← NUOVO
                                 "filters": {"F920": (1953, 2016), "F550": (1745, 1808),  # ← NUOVO
                                             "P700": (1227, 1610)}},             # ← NUOVO
    },                                                                           # ← NUOVO
}                                                                                # ← NUOVO


# MICHELE2: regola della finestra dello strumento (in base al prefisso del nome)
def window_rule(instrument):                                                     # ← NUOVO
    for prefix, rule in WINDOW_RULES.items():                                    # ← NUOVO
        if instrument.startswith(prefix):                                        # ← NUOVO
            return rule                                                          # ← NUOVO
    return DEFAULT_RULE                                                          # ← NUOVO


def split_instruments(tokens, where=""):
    """Split the instrument field of a timeline line.

    ``tokens`` are the whitespace separated items after the third ``|``. Every
    name may be followed by 0 or 4 integers (the window, in the order first
    line, first column, last line, last column). Returns the list of instrument
    names and a dict {name: (L0, C0, L1, C1)} for the windowed ones.
    """
    instruments = []
    numbers = {}
    for token in tokens:
        if token.lstrip("+-").isdigit():
            if not instruments:
                raise click.ClickException(
                    f"Timeline {where}: pixel value '{token}' before the instrument name"
                )
            numbers[instruments[-1]].append(int(token))
        else:
            instruments.append(token)
            numbers[token] = []

    windows = {}
    for name, values in numbers.items():
        if len(values) == 4:
            windows[name] = tuple(values)
        elif values:
            raise click.ClickException(
                f"Timeline {where}: after {name} give either nothing (full FoV) or 4 "
                f"values 'first_line first_column last_line last_column', "      # ← NUOVO
                f"found {values}"
            )
    return instruments, windows


# MICHELE2: finestra STC_FPA tutta fuori dalla zona ottica (nessun pixel in comune con le
#   righe di STC-H o STC-L nei blocchi colonna 9-22): sono finestre di controllo, che non
#   vedono il pianeta; vengono escluse dal calcolo invece di fermare SOIM. Una finestra
#   solo in parte fuori (o a cavallo dei due canali) resta un errore in stc_window_fov
def outside_optics(instrument, window):                                          # ← NUOVO
    rule = window_rule(instrument)                                               # ← NUOVO
    if rule["kind"] != "stc":                                                    # ← NUOVO
        return False                                                             # ← NUOVO
    l0, c0, l1, c1 = window                                                      # ← NUOVO
    if l0 > l1 or c0 > c1:                                                       # ← NUOVO
        return False  # finestra malformata: la segnala stc_window_fov           # ← NUOVO
    b_first, b_last = rule["column_blocks"]                                      # ← NUOVO
    if c1 < b_first or c0 > b_last:                                              # ← NUOVO
        return True                                                              # ← NUOVO
    return all(l1 < first or l0 > last                                           # ← NUOVO
               for first, last in (c["lines"] for c in rule["channels"].values()))  # ← NUOVO


# MICHELE2: toglie dalla riga della timeline gli strumenti con finestra fuori dalla zona
#   ottica (vedi outside_optics). Restituisce strumenti e finestre rimasti e la lista
#   degli esclusi (nome, finestra)
def drop_control_windows(instruments, windows):                                  # ← NUOVO
    dropped = [(name, windows[name]) for name in instruments                     # ← NUOVO
               if name in windows and outside_optics(name, windows[name])]       # ← NUOVO
    names = {name for name, _ in dropped}                                        # ← NUOVO
    kept = [name for name in instruments if name not in names]                   # ← NUOVO
    kept_windows = {k: v for k, v in windows.items() if k not in names}          # ← NUOVO
    return kept, kept_windows, dropped                                           # ← NUOVO


def window_text(window, instrument=""):                                          # ← NUOVO
    """Readable description of a window (for the log)."""
    if window is None:
        return "full FoV"
    l0, c0, l1, c1 = window                                                      # ← NUOVO
    # MICHELE2: valori come scritti in timeline_Dic.txt (numerati da 0) e, tra parentesi,
    #   il loro significato per lo strumento
    rule = window_rule(instrument)                                               # ← NUOVO
    if rule["kind"] == "slit":                                                   # ← NUOVO
        first = rule["slit_first_column"]                                        # ← NUOVO
        return (f"lines {l0}-{l1} (spectral), columns {c0}-{c1} (= slit spatial "  # ← NUOVO
                f"pixels {c0 - first}-{c1 - first} of the kernel FoV), from 0")  # ← NUOVO
    block = rule["column_block"]                                                 # ← NUOVO
    # MICHELE2: per STC_FPA anche il canale che contiene la finestra
    if rule["kind"] == "stc":                                                    # ← NUOVO
        channel = stc_channel(rule, l0, l1) or "outside STC-H/STC-L"             # ← NUOVO
        return (f"lines {l0}-{l1}, column blocks {c0}-{c1} "                     # ← NUOVO
                f"(= samples {c0 * block}-{(c1 + 1) * block - 1}), from 0, {channel}")  # ← NUOVO
    if block == 1:                                                               # ← NUOVO
        return f"lines {l0}-{l1}, columns {c0}-{c1}, from 0"                     # ← NUOVO
    return (f"lines {l0}-{l1}, column blocks {c0}-{c1} "                         # ← NUOVO
            f"(= samples {c0 * block}-{(c1 + 1) * block - 1}), from 0")          # ← NUOVO


# MICHELE2: canale STC (STC-H o STC-L) che contiene le righe l0-l1 (None se nessuno)
def stc_channel(rule, l0, l1):                                                   # ← NUOVO
    for channel, spec in rule["channels"].items():                               # ← NUOVO
        first, last = spec["lines"]                                              # ← NUOVO
        if first <= l0 <= l1 <= last:                                            # ← NUOVO
            return channel                                                       # ← NUOVO
    return None                                                                  # ← NUOVO


# MICHELE2: finestra di MPO_SIMBIO-SYS_STC_FPA (detector intero) calcolata nel frame del
#   canale che la contiene; righe -> angolo lungo traccia dai boresight dei filtri (FK),
#   colonne -> angolo trasversale dal FoV del canale. Restituisce gli stessi valori di
#   instrument_fov (frame del canale, boresight e angoli della finestra, vh_pix, vw_pix)
def stc_window_fov(instrument, window, rule):                                    # ← NUOVO
    l0, c0, l1, c1 = window                                                      # ← NUOVO
    block = rule["column_block"]                                                 # ← NUOVO
    b_first, b_last = rule["column_blocks"]                                      # ← NUOVO
    channel = stc_channel(rule, l0, l1)                                          # ← NUOVO
    if channel is None or not (b_first <= c0 <= c1 <= b_last):                   # ← NUOVO
        limits = ", ".join(f"{name.split('_')[-1]} lines {a}-{b}"                # ← NUOVO
                           for name, (a, b) in ((n, c["lines"])                  # ← NUOVO
                                                for n, c in rule["channels"].items()))  # ← NUOVO
        raise click.ClickException(                                              # ← NUOVO
            f"{instrument}: window '{' '.join(map(str, window))}' (first line, first column "  # ← NUOVO
            f"block, last line, last column block, numbered from 0) outside the STC "  # ← NUOVO
            f"channels: {limits} (whole window in one channel), column blocks "  # ← NUOVO
            f"{b_first}-{b_last}, first <= last"                                 # ← NUOVO
        )                                                                        # ← NUOVO
    spec = rule["channels"][channel]                                             # ← NUOVO
    channel_id = spice_call(spice.bods2c, channel, context=f"STC channel {channel}")  # ← NUOVO
    _, frame, _, _, corners = spice_call(                                        # ← NUOVO
        spice.getfov, channel_id, 5, context=f"FoV of {channel} (ID {channel_id})"  # ← NUOVO
    )                                                                            # ← NUOVO

    # lines -> tan(angle along X): linear fit through the filter boresights
    centres, tan_x = [], []                                                      # ← NUOVO
    for filt, (first, last) in spec["filters"].items():                          # ← NUOVO
        name = f"{channel}_{filt}"                                               # ← NUOVO
        filt_id = spice_call(spice.bods2c, name, context=f"STC filter {name}")   # ← NUOVO
        _, filt_frame, filt_bore, _, _ = spice_call(                             # ← NUOVO
            spice.getfov, filt_id, 5, context=f"FoV of {name} (ID {filt_id})"    # ← NUOVO
        )                                                                        # ← NUOVO
        rotation = spice_call(spice.pxform, filt_frame, frame, 0.0,              # ← NUOVO
                              context=f"frame {filt_frame} -> {frame}")          # ← NUOVO
        bore_ch = np.asarray(rotation) @ np.asarray(filt_bore)                   # ← NUOVO
        centres.append((first + last + 1) / 2)  # pixel n covers [n, n+1)        # ← NUOVO
        tan_x.append(bore_ch[0] / bore_ch[2])                                    # ← NUOVO
    slope_x, offset_x = np.polyfit(centres, tan_x, 1)                            # ← NUOVO

    # columns -> tan(angle along Y): channel FoV, first column on the +Y side
    edge_y = abs(corners[0][1] / corners[0][2])                                  # ← NUOVO
    first_col = b_first * block                                                  # ← NUOVO
    slope_y = 2 * edge_y / ((b_last - b_first + 1) * block)                      # ← NUOVO

    def tx(line):                                                                # ← NUOVO
        return slope_x * line + offset_x                                         # ← NUOVO

    def ty(col):                                                                 # ← NUOVO
        return edge_y - (col - first_col) * slope_y                              # ← NUOVO

    xs = sorted((tx(l0), tx(l1 + 1)))         # window edges along X             # ← NUOVO
    ys = sorted((ty(c0 * block), ty((c1 + 1) * block)))  # and along Y           # ← NUOVO

    def direction(x, y):                                                         # ← NUOVO
        v = np.array([x, y, 1.0])                                                # ← NUOVO
        return v / np.linalg.norm(v)                                             # ← NUOVO

    window_corners = np.array([                                                  # ← NUOVO
        direction(xs[1], ys[1]),  # 0: +X, +Y                                    # ← NUOVO
        direction(xs[0], ys[1]),  # 1: -X, +Y                                    # ← NUOVO
        direction(xs[0], ys[0]),  # 2: -X, -Y                                    # ← NUOVO
        direction(xs[1], ys[0]),  # 3: +X, -Y                                    # ← NUOVO
    ])                                                                           # ← NUOVO
    window_bore = direction(sum(xs) / 2, sum(ys) / 2)                            # ← NUOVO
    vh_pix = np.array([abs(slope_x), 0.0, 0.0])  # one detector line along X     # ← NUOVO
    vw_pix = np.array([0.0, slope_y, 0.0])       # one detector column along Y   # ← NUOVO
    return frame, window_bore, window_corners, vh_pix, vw_pix                    # ← NUOVO


def instrument_fov(instrument, instrument_id, window=None):
    """FoV of ``instrument``, reduced to ``window`` when given.

    Returns ``(frame, boresight, corners, vh_pix, vw_pix)``. Without a window
    these are exactly the getfov values used before. With a window the corners
    and the boresight (window centre) are those of the window, while the pixel
    size vectors vh_pix/vw_pix are always computed from the full FoV.
    """
    # MICHELE2: STC_FPA con finestra: calcolo nel frame del canale (STC_FPA non ha FoV);
    #   senza finestra si procede come prima
    if window is not None and window_rule(instrument)["kind"] == "stc":          # ← NUOVO
        return stc_window_fov(instrument, window, window_rule(instrument))       # ← NUOVO
    _, frame, bore, _, corners = spice_call(
        spice.getfov, instrument_id, 5,
        context=f"FoV of {instrument} (ID {instrument_id})",
    )
    samples = spice_call(
        spice.gdpool, f"INS{instrument_id}_PIXEL_SAMPLES", 0, 1,
        context=f"kernel variable INS{instrument_id}_PIXEL_SAMPLES of {instrument}",
    )[0]
    lines = spice_call(
        spice.gdpool, f"INS{instrument_id}_PIXEL_LINES", 0, 1,
        context=f"kernel variable INS{instrument_id}_PIXEL_LINES of {instrument}",
    )[0]
    # we assume
    #   3      -------> vw   0
    #                        ^
    #                        |vh
    #
    #   2                    1
    vh_pix = (corners[0] - corners[1]) / lines
    vw_pix = (corners[0] - corners[3]) / samples
    if window is None:
        return frame, bore, corners, vh_pix, vw_pix

    if len(corners) != 4:
        raise click.ClickException(
            f"{instrument}: a pixel window needs a rectangular FoV with 4 corners, "
            f"getfov gives {len(corners)}"
        )
    # ORDER OF THE WINDOW VALUES: first line, first column, last line, last column
    # MICHELE2: le righe e le colonne di timeline_Dic.txt sono numerate da 0; il loro
    #   significato dipende dallo strumento (WINDOW_RULES):
    #   - HRIC ("frame", blocchi di 64): righe = pixel; colonne = blocchi di 64 pixel,
    #       prima colonna = blocco_iniziale * 64, ultima colonna = (blocco_finale + 1) * 64 - 1
    #   - VIHI ("slit"): colonne = colonne del detector 264 x 264 lungo la fenditura
    #       (trasversali alla traccia); la colonna 4 e' il pixel spaziale 0 del FoV del
    #       kernel (dal lato +Y), la 259 l'ultimo; righe = direzione spettrale (0-263),
    #       controllate ma senza effetto sull'impronta (lungo traccia si usa tutta la
    #       fenditura)
    #   Poi si somma 1 a tutti i pixel, perche' i kernel li numerano da 1
    l0_file, c0_file, l1_file, c1_file = window                                  # ← NUOVO
    rule = window_rule(instrument)                                               # ← NUOVO
    where = (f"{instrument}: window '{' '.join(map(str, window))}' (first line, first "  # ← NUOVO
             f"column, last line, last column, numbered from 0) outside the detector:")  # ← NUOVO

    if rule["kind"] == "slit":                                                   # ← NUOVO
        # MICHELE2: righe e colonne del detector (264 x 264 per VIHI); le COLONNE sono
        #   convertite in pixel spaziali del FoV del kernel sottraendo slit_first_column
        #   (corretto: prima si usavano le righe)
        rows, cols = rule["detector_rows"], rule["detector_columns"]             # ← NUOVO
        if not (0 <= l0_file <= l1_file <= rows - 1                              # ← NUOVO
                and 0 <= c0_file <= c1_file <= cols - 1):                        # ← NUOVO
            raise click.ClickException(                                          # ← NUOVO
                f"{where} lines (spectral) 0-{rows - 1}, columns (detector "     # ← NUOVO
                f"columns along the slit) 0-{cols - 1}, first <= last"           # ← NUOVO
            )                                                                    # ← NUOVO
        p0 = c0_file - rule["slit_first_column"]  # spatial pixels of the kernel FoV  # ← NUOVO
        p1 = c1_file - rule["slit_first_column"]  # (negative: beyond the +Y edge)  # ← NUOVO
        u0, u1 = 0.0, 1.0  # whole slit width along track                        # ← NUOVO
        # pixel 1 on the +Y side: fractions from the -Y edge                     # ← NUOVO
        w0, w1 = 1 - (p1 + 1) / samples, 1 - p0 / samples                        # ← NUOVO
    else:                                                                        # ← NUOVO
        block = rule["column_block"]                                             # ← NUOVO
        columns = int(samples) // block                                          # ← NUOVO
        if not (0 <= l0_file <= l1_file <= lines - 1                             # ← NUOVO
                and 0 <= c0_file <= c1_file <= columns - 1):                     # ← NUOVO
            unit = f"column blocks of {block} px" if block > 1 else "columns"   # ← NUOVO
            raise click.ClickException(                                          # ← NUOVO
                f"{where} lines 0-{int(lines) - 1}, {unit} 0-{columns - 1}, "    # ← NUOVO
                f"first <= last"                                                 # ← NUOVO
            )                                                                    # ← NUOVO
        s0_file = c0_file * block                                                # ← NUOVO
        s1_file = (c1_file + 1) * block - 1                                      # ← NUOVO
        l0, s0, l1, s1 = (value + 1 for value in (l0_file, s0_file, l1_file, s1_file))  # ← NUOVO
        # pixel edges: first pixel starts at (n-1), last pixel ends at n
        # MICHELE2: righe contate dal lato -X (come i frame dei filtri nell'FK), cosi' FPA
        #   "938 0 1577 31" (pixel 939-1578 e 1-2048 nella numerazione dei kernel)
        #   coincide con FPAN: u0 = bordo +X = fine dell'ultima riga,
        #   u1 = bordo -X = inizio della prima riga
        u0, u1 = 1 - l1 / lines, 1 - (l0 - 1) / lines                            # ← NUOVO
        w0, w1 = (s0 - 1) / samples, s1 / samples                                # ← NUOVO

    # Pinhole camera: the pixels are uniform on the plane perpendicular to the
    # boresight, so the corners are interpolated there (bilinear in u, v).
    bore = np.asarray(bore, dtype=float)
    plane = [np.asarray(c, dtype=float) / np.dot(c, bore) for c in corners]
    v0_, v1_, v2_, v3_ = plane

    def direction(u, v):
        # u: fraction from the +X edge (V3-V0) to the -X edge (V2-V1),
        # v: fraction from the -Y edge (V3-V2) to the +Y edge (V0-V1);
        # V3 is (0, 0), V0 (0, 1), V1 (1, 1), V2 (1, 0)
        p = ((1 - u) * (1 - v) * v3_ + (1 - u) * v * v0_
             + u * v * v1_ + u * (1 - v) * v2_)
        return p / np.linalg.norm(p)

    # MICHELE2: angoli nell'ordine di getfov (0: +X+Y, 1: -X+Y, 2: -X-Y, 3: +X-Y)
    window_corners = np.array([
        direction(u0, w1),  # 0: +X, +Y                                          # ← NUOVO
        direction(u1, w1),  # 1: -X, +Y                                          # ← NUOVO
        direction(u1, w0),  # 2: -X, -Y                                          # ← NUOVO
        direction(u0, w0),  # 3: +X, -Y                                          # ← NUOVO
    ])
    window_bore = direction((u0 + u1) / 2, (w0 + w1) / 2) * np.linalg.norm(bore)
    return frame, window_bore, window_corners, vh_pix, vw_pix
