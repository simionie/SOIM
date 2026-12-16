# SOIM
![Version](https://img.shields.io/badge/version-8.0.0.dev3-blue)
[![Coverage at least 80%](https://img.shields.io/badge/coverage-%E2%89%A580%25-brightgreen)](#tests)
![Python 3.13 to 3.15](https://img.shields.io/badge/python-3.13%20to%203.15-orange?style=plastic&logo=python)

# Install

From the repository root, install the locked dependencies and run the CLI with uv.

```console
uv sync --locked
uv run --locked soim --help
uv run --locked soim about
uv run --locked soim-starter --help
```

Use `uv add <package>` and `uv remove <package>` to update `pyproject.toml` and `uv.lock` together.

Build the source distribution and wheel with `uv build`.

## Download SPICE metakernels

`soim-download-metakernels` downloads ESA's BepiColombo `mk/` directory and
the kernels referenced by `bc_ops.tm`, `bc_plan.tm` and `bc_nadir.tm`.
Use `--exclude-ops`, `--exclude-plan` and `--exclude-nadir` to select which
families supply kernels. Excluding all three downloads just `mk/`.

For example, download the metakernels and the kernels required for planning.

```console
uv run --locked soim-download-metakernels kernels --exclude-ops --exclude-nadir
```

If `soim.toml` is in the same directory, set
`metakernel = "kernels/mk/bc_plan.tm"` to use the planning metakernel.
Use a dedicated destination directory. The downloader stages the new tree and
replaces the destination after a successful download.

The full archive mirror imported from SimCal is available as
`uv run --locked python -m SOIM.tools.download_spice_kernels kernels`.

## Run configuration

Copy [`soim.example.toml`](soim.example.toml) to `soim.toml` and adapt it to your
installation. SOIM reads `soim.toml` from the current directory by default.
Use `--config` to load a different TOML file.

The file accepts two optional top-level settings.

| Key | Purpose | Default when omitted |
| --- | --- | --- |
| `project_list` | Path to a YAML mapping of project names to project directories. Used by `soim list` and `soim run`. The example selects the repository's HRIC project through `project_list.yml`. | `projects/project_list.yml` |
| `metakernel` | Path to a local SPICE metakernel file used by `soim run` and `soim-starter`. Replace the example path with your own. | Latest BepiColombo MPO metakernel from ESA |

Relative paths in the TOML file are resolved from the directory containing it.

```console
cp soim.example.toml soim.toml
uv run --locked soim --config soim.toml list
```

After setting the metakernel path, run `uv run --locked soim --config soim.toml run`.
For each setting, the environment variable takes precedence over the CLI option,
followed by the value in TOML.

| Environment | CLI option | TOML key |
| --- | --- | --- |
| `SOIM_PROJECT_LIST` | `--project-list` | `project_list` |
| `SOIM_METAKERNEL` | `--metakernel` | `metakernel` |

For a local metakernel, relative `PATH_VALUES` are resolved from the
metakernel's directory. Referenced kernels must already be available locally.

Use `soim list` to check the project list before running. `soim run` applies
the daylight filter and writes results and logs to the output directory
(`output_soim` by default).
For runs with multiple instruments, daylight filtering uses STC mode: an epoch
is retained when at least one instrument has incidence at or below 90°. This
keeps the filtered timeline limits aligned across the instrument outputs.

Use `soim run --workers 4` to set the total simulation-worker budget. With
fewer workers than projects, SOIM emits a warning and runs projects in batches.
An equal worker/project count assigns one worker to each project. Exact
multiples are divided evenly. For a larger non-multiple budget, every project
gets one worker and the surplus follows the first active project, moving to the
next active project as runs complete. Timelines with at most 4,096 samples
after daylight filtering still run serially. Worker allocation does not change
the daylight filter or output format.

The installed `soim-starter` command uses the same metakernel settings. Select its single
project directory with `--project` and its output directory name with `--name`.
The default output directory is `my_project_results` inside the project.
Use `--dayside` to restrict the standalone run to sunlit acquisitions.
By default it also processes night-side acquisitions, as in SOIM 2026 v4.0.
Use `-s` or `--show-debug` to show additional warning and debug messages;
the detailed console output is also saved in `terminal-log.log`. Without this
option, the extra console output remains suppressed. This option applies to
`soim-starter`; `soim -s` retains its existing `--suppress-output` behavior.
During simulation, the required products are summarized on one line and the
overall epoch-processing status is reported in 10% increments. Each `Wait`
estimate also includes the current overall percentage on the same line.

```console
uv run --locked soim-starter --project projects/01_HRIC --config soim.toml
```

The earlier `uv run python SOIM_starter.py` invocation remains available from a source checkout.

For long timelines, use `--workers 4` to distribute contiguous blocks across
four processes. Each process loads the metakernel once, and the starter writes
the results in timeline order. By default, the starter uses the number of
available CPU cores minus one, with a minimum of one worker.

## Project files and outputs

### Local web interface

Start Project Overview from the workspace directory:

```console
uv run --locked soim-interface
```

Open http://127.0.0.1:5050 in your browser. To choose another port, run
`uv run --locked soim-interface --port 8080`. Use `--root` to select the
workspace and `--config` to select a SOIM TOML file. The interface scans
project folders directly within the workspace and under `projects/`.
Use **Add Project** in the sidebar to open an existing project folder,
including folders outside the workspace. Enter its absolute or
workspace-relative path. The browser remembers registered folders in a
cookie and shows them alongside discovered projects on the next visit.

**New Project** creates a folder in the workspace with the bundled instrument
catalog. When copying a project, its instrument definitions take precedence
over defaults with the same name. A blank project uses the scenario from
`my_project` when available. Add intervals and products before running it.

**Timeline** opens first. The forms display saved values and field
descriptions in read-only mode. Expand an interval, product or instrument
to see its fields. **Edit Section** unlocks the current tab.

- In **Timeline**, use the UTC date and time pickers for Start and End and
  select one or more instruments from the project. End initially follows
  Start until you set it manually. Save requires End to be later than Start.
- In **Products**, select an instrument or **All instruments**, choose a
  product, and tick its modes and destinations. **CSV** and **Shapefile**
  are set independently for each mode. The editor writes the existing
  `Mode` and `Sign` format in `products.csv`.

**Run soim-starter** uses the current project's saved files. Choose a
metakernel or leave the field blank to use the standard starter
configuration. Use **Browse** to navigate to a local `.tm` file, or drop a
`.tm` file to look up its original path. Drop matching checks the workspace,
common folders and the last browsed folder by SHA-256. The browser remembers
the last metakernel and worker count. Select a metakernel with SPICE coverage
for the timeline you want to simulate.

The **SOIM console** shows the run status, output and errors. The complete
`starter.log` and the simulation results are written to a new folder inside
the project. The footer shows the installed SOIM and Python versions.
Bootstrap and jQuery are bundled for offline use.

### Configuration files

Each project directory contains one `instruments*.yml`, `scenario*.yml`,
`timeline*.txt` and `products*.csv` file. A timeline row contains the UTC
start, sampling interval in seconds, UTC stop and one or more instrument names.

```text
13-Mar-2027 00:27:20|1|13-Mar-2027 00:32:20|MPO_SIMBIO-SYS_HRIC_FPAN
```

The fourth field of `products.csv` selects where each product mode is exported.
Use `c` for CSV, `s` for shapefile attributes and `b` for both. Legacy numeric
formats select both outputs.

The standalone starter writes `tot_timeline.csv` and the shapefile under
`<project>/<name>/results`. The first three CSV rows identify instruments,
products and units. Each acquisition has a UTC timestamp and an ephemeris time
in TDB seconds from J2000. SOIM corrects seams and polar geometry in the
shapefile export. A footprint split at the antimeridian stays one multipart
feature, with the same timestamp and attributes as the original acquisition.

Single-instrument timelines are computed and written in blocks. SOIM stages
the CSV and shapefile components until the export completes. A run reports
the total elapsed time after writing the results.

### Named surface parameters in Python

`Aquisition.surface_values(product, point, found=True)` returns a dictionary
with the fields requested by the product mode: `latitude`, `longitude`,
`radius`, `observer_distance`, `sun_distance`, `x`, `y`, `z`, `incidence`,
`emission`, `phase`, and `north_azimuth`. Units remain those defined by the
mode (degrees and kilometres). Missing intersections return `NaN` values.

`evalTimeline()` stores these dictionaries in `acq.results[product]` for
boresight, subnadiral and subsolar products. For corners, it stores one
parameter dictionary per vertex index:

```python
boresight = acq.results[boresight_product]
latitude = boresight["latitude"]
corner_zero = acq.results[corner_product][0]
longitude = corner_zero["longitude"]
```

Results are keyed by the `Product` object so that configurations can request
several modes for the same product name without overwriting each other.
`product.surface_row(parameters)` selects the dictionary values in mode order,
including repeated parameters. CSV export preserves product order from
`products.csv`, then vertex order for corners, then mode order, and applies
the configured CSV/shapefile output masks. Dictionary insertion order does
not affect columns. `Product.convert()` retains its list return type for
existing callers and derived products such as velocity and pixel size.

## Tests

Run the suite from the repository root. Coverage includes the `SOIM` package
and the compatibility wrapper. The coverage badge indicates the minimum checked
by the full-suite command.

```console
uv sync --locked
uv run --locked python -m pytest --cov --cov-report=term-missing --cov-fail-under=80
```

The tests use local fixtures and controlled SPICE geometry. They cover
configuration precedence, local metakernels, the daylight filter, product
modes, CSV and shapefile export, the installed starter entry point and its
wrapper, worker startup and block ordering, and polar and antimeridian
corrections. No mission kernel download is needed. Update the README version
badge when changing the package version.


```mermaid
sequenceDiagram
    participant C as Crontab
    participant SAR
    participant SOIM
    participant ESA
    C ->>SAR: activation
    activate SAR
    SAR ->>ESA: Check for new kernels
    activate ESA
    ESA ->> SAR: New kernels exists
    deactivate ESA
    SAR ->> SOIM: Start execution
    activate SOIM
    SOIM ->> SAR: Executex
    deactivate SOIM
    SAR ->> C: end of execution. Send Mail
    deactivate SAR
```


## Future Version

```mermaid
sequenceDiagram
    autonumber
    participant C as Crontab
    participant SAR
    participant SOIM
    participant I as Intersection
    participant T as Target Team
    participant ESA
    C ->>SAR: activation
    activate SAR
    SAR ->>ESA: Check for new kernels
    activate ESA
    ESA ->> SAR: New kernels exists
    deactivate ESA
    SAR ->> T: Check for updated Shape Files
    activate T
    T ->> SAR: Changed Shapefiles
    deactivate T
    SAR ->> SOIM: Start execution
    activate SOIM
    SOIM ->> I: Compute the intersection
    activate I
    I ->> T: Request of the Target Shapefiles
    activate T
    T ->> I: Updated Target Shapefiles
    deactivate T
    I ->> SOIM: List of occasions
    deactivate I
    SOIM ->> SAR: Executex
    deactivate SOIM
    SAR ->> C: end of execution. Send Mail
    deactivate SAR
```
