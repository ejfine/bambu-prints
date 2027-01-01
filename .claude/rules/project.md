# Project Purpose

This repository is a toolkit for designing 3D-printable models for one specific printer, a Bambu Lab P2S. It holds
whatever helps a person and an AI agent get from an idea to a good print: Claude skills, 3D tooling installed in the
devcontainer, Python scripts, and the models and print settings themselves.

The typical job is something fun for young children, such as a toy, so safety, sturdiness and looks all matter.
Functional household parts (e.g. a bracket sized to fit an existing object) come up occasionally.

# Target Printer

Design for this printer unless the user says otherwise:

- Bambu Lab P2S, enclosed, with an AMS holding up to four spools
- Build volume: 256 x 256 x 256 mm. Split larger parts and design the joints.
- Nozzle: 0.4 mm hardened steel, 300 °C max
- Bed: 110 °C max. The chamber is not actively heated.
- Slicer: Bambu Studio. The user slices and starts prints; the devcontainer should be assumed to have no connection to
  the printer.

Ask which filament is loaded instead of assuming. PLA softens easily in heat, so don't use it for parts near a heat
source.

# Designing Models

- Never guess a dimension that has to fit something real. Ask the user to measure it, and say exactly where to measure
  from and to.
- Model in millimeters. The user often measures in inches, so show both when confirming dimensions.
- Keep critical dimensions and clearances as named parameters, so a part can be adjusted after a test print.
- For a tight fit, suggest printing a small test piece before the full part.
- Assume young children will handle every print. Round edges and corners, avoid thin features that could snap off, and
  flag tipping and small parts that are a choking hazard. Don't design in loose magnets, which are dangerous if
  swallowed.

# Project Structure

- `src/bambu_prints/`: the installed Python package. Run a tool in it as `uv run python -m bambu_prints.<module>`
- `.claude/skills/`: Claude skills. Most come from the upstream template; check `.config/.copier-managed-files.json`
  before editing one.
- `.devcontainer/`: where 3D tooling gets installed

Design parts with build123d, and edit downloaded meshes with trimesh and manifold3d. Draw previews with
`uv run python -m bambu_prints.render_preview`, and slice with `bambu-studio-cli`. When slicing, always pass
`--outputdir`, and give `--export-3mf` only a file name, because Bambu Studio adds it to that folder. Every P2S slice
logs the error `Invalid T command (T65535)`. Ignore it: the preset's own end G-code uses that command, and Bambu
Studio's time estimate does not recognize it (bambulab/BambuStudio#13925). Check a model's sizes, pieces and joint
gaps as they will be printed with `uv run python -m bambu_prints.check_model`. Get a job's print time and filament,
and write the file that Bambu Studio opens for it, with `uv run python -m bambu_prints.job_file`. Find designs on
MakerWorld, with their pictures, ratings and P2S print times, with `uv run python -m bambu_prints.makerworld`. It opens
the site in Chromium, which is downloaded when the container is created unless `INSTALL_PLAYWRIGHT_BROWSERS` is `0` or
`false`. Two fonts are installed for text on parts: DejaVu Sans Bold at
`/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf`, and the rounded Nunito ExtraBold at
`~/.local/share/fonts/nunito/Nunito-ExtraBold.ttf`, which `.devcontainer/fonts/install-nunito.sh` puts there when the
container is created. Downloaded and finished models live in
`/workspaces/windows-file-mount`, which is a folder on the user's Windows PC. Update this file when a tool or a directory
for models is added.

This repository is meant to be open source. Keep personal details (names, location, photos, home layout) out of
committed files.

<!--
============== WARNING ==============================================================================
File is managed by copier template: gh:LabAutomationAndScreening/copier-generic-project.git
See .config/.copier-managed-files.json for details.

You are welcome to make changes to this file in your repo if they are custom to your project,
but if the change should be shared with other projects, please backport it to the template repo.
=====================================================================================================
-->
