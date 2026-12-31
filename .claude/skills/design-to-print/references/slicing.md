# Slicing: print time, filament, plate layouts and files for Bambu Studio

`bambu-studio-cli` is Bambu Studio's own engine with its P2S presets, run without a window. It gives the print
time and filament for a part, compares plate layouts, and writes the files the user opens in Bambu Studio.

## Every time

```bash
P=/opt/bambustudio/resources/profiles/BBL
MACHINE="$P/machine_full/Bambu Lab P2S 0.4 nozzle.json"
PROCESS="$P/process_full/0.20mm Standard @BBL P2S.json"
PLA="$P/filament_full/Bambu PLA Basic @BBL P2S.json"
```

- **Always give `--outputdir`.** Without it the program drops a `result.json` into whatever folder you are in,
  even for `--help`. Use a folder inside the design's folder, or `<repo_root>/tmp/design-to-print/` before the
  design has one.
- **Always give the plate**, `--curr-bed-type "Textured PEI Plate"` or whatever the filament record says. The
  program's default plate is one the P2S does not support.
- **Judge success by the exit status and `error_string` in `result.json`.** A line saying `Invalid T command`
  appears on successful runs too and means nothing.
- Other materials and layer heights are files in the same folders: `ls "$P/filament_full" | grep P2S`.

## One part in one color

```bash
bambu-studio-cli "--load-settings=$MACHINE;$PROCESS" "--load-filaments=$PLA" "--curr-bed-type=Textured PEI Plate" --arrange=1 --slice=0 --outputdir=<folder> --export-3mf=sliced.gcode.3mf <model file>
jq '{error: .error_string, plates: [.sliced_plates[] | {minutes: (.total_predication / 60 | round), grams: ([.filaments[].total_used_g] | add | . * 10 | round / 10), waste_grams: ([.filaments[] | .total_used_g - .main_used_g] | add | . * 10 | round / 10), filament_changes: .filament_change_times, warning: .warning_message}]}' <folder>/result.json
```

`minutes` includes the printer's start-up, so it is the number Bambu Studio shows as the total. `waste_grams` is
what gets purged at color changes and built into the prime tower.

Add `--scale 0.8` to try another size, with `--ensure-on-bed`, or the scaled part sinks into the plate.

## Several parts, several colors

Give one filament per color, then say which filament each model file uses, in the order the files are listed:

```bash
bambu-studio-cli "--load-settings=$MACHINE;$PROCESS" "--load-filaments=$PLA;$PLA" "--load-filament-ids=1,2" "--filament-colour=#FF6A13;#0A2989" "--curr-bed-type=Textured PEI Plate" --arrange=1 --slice=0 --outputdir=<folder> --export-3mf=sliced.gcode.3mf <first file> <second file> # spellchecker:disable-line
```

- The colors given for the filaments have to differ from each other. With two filaments of the same material and
  the same color, the program merges them and then fails (exit status 156, "grouping result does not cover
  filament") or crashes.
- To print the parts one after the other, add `"--print-sequence=by object"` and `--enable-prime-tower=0`. The
  arranger then spaces the parts for the print head by itself.
- Slice the same parts both ways before recommending one. The jq line above shows the time, the waste and the
  number of filament changes side by side.

A part with more than one color inside it needs an assemble list, a small JSON file that stacks model files into
one object and gives each its filament. It worked in an earlier trial with this slicer version:

```json
{"plates": [{"plate_name": "badge", "need_arrange": true, "objects": [
  {"path": "/full/path/base.stl", "count": 1, "filaments": [1], "assemble_index": [1], "pos_x": [0], "pos_y": [0], "pos_z": [0]},
  {"path": "/full/path/letters.stl", "count": 1, "filaments": [2], "assemble_index": [1], "pos_x": [0], "pos_y": [0], "pos_z": [0]}]}]}
```

Pass it with `--load-assemble-list <file>` in place of the model files. Parts keep their positions relative to each
other.

## A downloaded project

A project file from a model site carries its own settings and colors, so it is sliced without presets:

```bash
bambu-studio-cli --slice=0 --arrange=1 --outputdir=<folder> --export-3mf=sliced.gcode.3mf <project file>
```

That slices it for the printer it was prepared for. Most were prepared for another one; this switches the project
to the P2S and its matching presets while keeping the designer's own changes and colors:

```bash
bambu-studio-cli "--curr-bed-type=Textured PEI Plate" "--load-settings=$MACHINE" --uptodate --switch-process --estimate-mode --slice=0 --arrange=1 --outputdir=<folder> --export-3mf=sliced.gcode.3mf <project file>
```

`grep -m1 printer_model <folder>/plate_1.gcode` shows which printer a slice was made for. Check it every time: a
project made for another printer slices without any complaint, for that other printer.

A project with several plates gives one entry per plate in `result.json`, each with its own time and filament.
Each plate is its own print job.

Some files look like projects and are not complete ones: files written by other tools often lack
`Metadata/project_settings.config` (`unzip -l <file>` shows what a file holds). The slicer ends on such a file
without any message, with or without presets. Have the user open it in Bambu Studio and save it again with
**File**, **Save Project As**, then work from the saved copy.

## The plate picture

A sliced file holds a picture of the plate in the real filament colors:

```bash
unzip -p <folder>/sliced.gcode.3mf Metadata/plate_1.png > <picture.png>
```

Use it to show a layout, and to show a multi-color design in its colors.

## Files for Bambu Studio

The file a user opens is a project, written by the same command without `--slice`:

```bash
bambu-studio-cli "--load-settings=$MACHINE;$PROCESS" "--load-filaments=$PLA;$PLA" "--load-filament-ids=1,2" "--filament-colour=#FF6A13;#0A2989" "--curr-bed-type=Textured PEI Plate" "--print-sequence=by object" --enable-prime-tower=0 --arrange=1 --outputdir=<the design's print folder> --export-3mf=<job number>-<job name>.3mf <first file> <second file> # spellchecker:disable-line
```

It holds the printer, the plate, the filaments and their colors, which part uses which filament, and where each
part sits. Then slice that very file to get the numbers the user's slice should match:

```bash
bambu-studio-cli --slice=0 --outputdir=<a check folder> --export-3mf=check.gcode.3mf <the design's print folder>/<job number>-<job name>.3mf
```

What arrives in Bambu Studio on Windows has been tested with these files:

- The printer, the plate, the filaments with their colors, which part uses which filament, and the positions all
  arrive.
- A process setting given as an option, such as the print sequence or the prime tower, does not. It is written
  into the project, but Bambu Studio keeps a changed setting only when the project also lists it as changed from
  the preset, and it drops the others without any message. A project written by the command above therefore opens
  as *By layer* with the prime tower on.
- A file sliced here is no shortcut: it opens as an ordinary project that still has to be sliced.

Until job files are written with that list, expect such settings to be missing on the user's side. The printing
file has the user slice and compare with your numbers before anything prints, and says what to click when a setting
did not arrive.
