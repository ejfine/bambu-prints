# Slicing: print time, filament, plate layouts and files for Bambu Studio

`bambu_prints.job_file` lays parts out on the plate, says how long they print and how much filament they take, and
writes the file the user opens in Bambu Studio. It runs Bambu Studio's own engine without a window, so its numbers
are the ones to hold the user's slice against. What it cannot do yet has a section of its own further down.

## Parts that are not a job yet

Give each part with the color of its filament. Repeat `--part` for every part, and for every copy of one:

```bash
uv run python -m bambu_prints.job_file parts --part <first file> '#FF6A13' --part <second file> '#0A2989'
```

- **Quote the color.** Without the quotes the shell takes everything from the number sign on for a comment and drops
  it. A color is always a number sign and six hexadecimal digits; a word like `orange` is refused.
- **Parts of one color share a filament**, so give them exactly the same color. The printer holds four spools, and
  the tool does not stop you at a fifth color.
- **`--by-object` prints the parts one after the other**, with the prime tower off and room for the print head around
  each part. Without it they are built up together, layer by layer. When the parts differ in color, slice them both
  ways before recommending one.
- **By object, the slicer picks the order itself**, whatever order you give the parts in. In every trial it printed
  the lowest part first.
- **`--plate "<name>"`** is for when the filament record names another build plate than the Textured PEI Plate.
- **A part is a 3MF or an STL, and becomes one object.** A project given as a part loses its colors and settings, and
  everything in it is melted into that one object. Slice a download as a project instead, as described below.
- **A part that fits on no plate is refused** with a message that names it. By object needs more room, so a large part
  may still fit layer by layer or as a job of its own.
- Every filament is Bambu PLA Basic, printed in layers of 0.20 mm.

## What it prints

One entry for every plate. Each plate is a print job of its own: someone has to clear the bed and start the next.

| Field | What it tells you |
|---|---|
| `plate` | The number of the plate |
| `printer` | The printer it was sliced for, which for a download may be another one |
| `print_sequence` | `by layer` or `by object` |
| `minutes` | The whole print, start-up included: the total that Bambu Studio shows |
| `filament_changes` | How often the printer changes filament |
| `grams` | All the filament it takes, waste included |
| `waste_grams` | What is purged at color changes or built into the prime tower. Supports are not counted here |
| `filaments` | The grams of each color, with its number in the project's filament list |
| `warning` | What the slicer warns of; usually empty |
| `picture` | With `--write`, where the picture of the plate is; empty when none could be drawn |

When something is wrong, the tool stops with a message that says what, and writes nothing. If the message quotes the
slicer, ignore a line in it that says `Invalid T command`: that one appears on successful runs too.

## The job file and the plate picture

Add `--write` to save the job as a file for Bambu Studio:

```bash
uv run python -m bambu_prints.job_file parts --part <first file> '#FF6A13' --part <second file> '#0A2989' --by-object --write <the design's print folder>/<job number>-<job name>.3mf
```

The file holds the printer, the build plate, the filaments and their colors, which part uses which filament, and
where each part sits. The numbers printed are those of that very file, so they are what the user's slice should
match.

Beside it goes a picture of each plate in the real filament colors, named `<job number>-<job name>-plate-1.png`. Use
it to show a layout, and to show several parts in their colors. For a picture before there is a print plan, write the
job to `<repo_root>/tmp/design-to-print/` instead of the `print` folder.

- **Nothing is ever replaced.** While an earlier file or picture of that name is there, the tool refuses and lists
  them. Move them into the design's `old` folder and run it again. When `old` already has one of that name, add a
  number to the name, so that nothing is lost there either.
- **Keep to one plate in a file.** When the parts come out on two plates, write each plate's parts as a job file of
  their own. The user then always opens one file and prints one plate.

## A downloaded project

A project file from a model site carries its own settings and colors, so it is sliced as it is:

```bash
uv run python -m bambu_prints.job_file project <project file>
```

`printer` in the result is the printer it was prepared for, and the numbers are for that printer. Look at it every
time: a project made for another printer slices without any complaint. When it is not the P2S, slice it again with the
switch:

```bash
uv run python -m bambu_prints.job_file project <project file> --switch-to-p2s
```

That uses the P2S's own presets and keeps the colors and the settings the designer changed. `--plate "<name>"` works
here too, but only together with the switch. Leave the switch off for a project that is already for the P2S, because
the slicer refuses it there.

**A file that is refused as not a complete project** looks like one but was written by some other tool, without the
settings the slicer needs. Tell the user: open it in Bambu Studio, choose **File**, **Save Project As**, and save it
in the downloads folder under a new name. If Bambu Studio asks on opening whether to adapt the settings to the
connected printer, they click **Cancel**, because the switch above does that. Then work from the saved copy. A plain
model without colors or settings, such as a part made here, gives the same message; it is no project, so slice it with
`parts`.

The tool only gives the numbers of a project. To make a job file of one:

- **Already for the P2S**: copy the file into the `print` folder under the job's name.
- **For another printer**: write the switched project with the command in the next section.

## What the tool cannot do yet

For these, have the slicer write the project with its own command, and give the result to the tool for the numbers:

```bash
P=/opt/bambustudio/resources/profiles/BBL
MACHINE="$P/machine_full/Bambu Lab P2S 0.4 nozzle.json"
PROCESS="$P/process_full/0.20mm Standard @BBL P2S.json"
PLA="$P/filament_full/Bambu PLA Basic @BBL P2S.json"
bambu-studio-cli "--load-settings=$MACHINE;$PROCESS" "--load-filaments=$PLA" "--filament-colour=#FF6A13" "--curr-bed-type=Textured PEI Plate" --arrange=1 <the options below> --outputdir=<folder> --export-3mf=<name>.3mf <model file> # spellchecker:disable-line
uv run python -m bambu_prints.job_file project <folder>/<name>.3mf
unzip -p <folder>/<name>.3mf Metadata/plate_1.png > <picture.png>
```

| What you need | What to put in the command |
|---|---|
| Another size | `--scale 0.8 --ensure-on-bed`. Without the second, the scaled part sinks into the plate |
| Supports | `--enable-support=1` |
| A brim | `--brim-type=outer_only --brim-width=5` |
| One after the other, together with any of these | `"--print-sequence=by object" --enable-prime-tower=0` |
| Another layer height | Another file for `PROCESS`: `ls "$P/process_full" \| grep P2S` |
| Another material | Another file in place of `$PLA`: `ls "$P/filament_full" \| grep P2S` |

In those lists, leave out the names that end in another nozzle size; the printer has the 0.4 mm one.

For a downloaded project, leave out the presets, filaments and colors, because it brings its own. One made for another
printer is switched in the same step, and can take the options above as well:

```bash
bambu-studio-cli "--load-settings=$MACHINE" --uptodate --switch-process --estimate-mode "--curr-bed-type=Textured PEI Plate" --outputdir=<folder> --export-3mf=<name>.3mf <project file>
```

What goes wrong with these commands:

- **A process setting given this way does not reach the user.** Supports, a brim, the print sequence and the prime
  tower are written into the file, but not listed as changed from the preset, and Bambu Studio on the desktop then
  drops them without any message. Your numbers include them and the user's slice will not. So have the user set them
  by hand before slicing: **Enable support** in the **Support** tab, and the rest in the **Others** tab (**Brim
  type**, **Brim width**, **Print sequence**, and **Enable** under **Prime tower**). The tool's own `--by-object`
  does not have this problem, because the tool lists the settings it changes.
- **Always give `--outputdir`, with a folder that exists.** Without it the program drops a `result.json` into
  whatever folder you are in, even for `--help`; into a folder that does not exist it cannot write the project.
- **Always give the build plate.** The program's default is one the P2S does not support.
- **Judge success by the exit status and by `error_string` in `<folder>/result.json`**, which is `Success.` when all
  went well, and not by the lines the program prints.
- **A part that fits on no plate is left out without a word.** Look for every part in the picture.
- **Nothing stops you from replacing an older file.** Move that one into `old` first.

### Several colors

Parts in different colors need one filament per color, and the filament each file uses, in the order of the files:

```bash
bambu-studio-cli "--load-settings=$MACHINE;$PROCESS" "--load-filaments=$PLA;$PLA" "--load-filament-ids=1,2" "--filament-colour=#FF6A13;#0A2989" "--curr-bed-type=Textured PEI Plate" --arrange=1 <the options above> --outputdir=<folder> --export-3mf=<name>.3mf <first file> <second file> # spellchecker:disable-line
```

- The colors have to differ from each other. The program merges two filaments of the same material and color, and then
  fails or crashes.
- Give the parts as STL files. The slicer refuses filament numbers when the first file is a 3MF. `Mesher` writes an
  STL when the name it is given ends in `.stl`.

A part with more than one color inside it needs an assemble list, a small JSON file that stacks STL files into one
object and gives each its filament:

```json
{"plates": [{"plate_name": "badge", "need_arrange": true, "objects": [
  {"path": "/full/path/base.stl", "count": 1, "filaments": [1], "assemble_index": [1], "pos_x": [0], "pos_y": [0], "pos_z": [0]},
  {"path": "/full/path/letters.stl", "count": 1, "filaments": [2], "assemble_index": [1], "pos_x": [0], "pos_y": [0], "pos_z": [0]}]}]}
```

Pass it with `--load-assemble-list <file>` in place of the model files and `--load-filament-ids`. The pieces keep
their positions relative to each other.

## What arrives in Bambu Studio

Tested by opening files from this slicer in Bambu Studio on Windows:

- The printer, the build plate, the filaments with their colors, which part uses which filament, and the positions all
  arrive.
- A changed process setting arrives only when the project also lists it as changed from the preset. A project that
  listed *By object* and the prime tower that way kept both; one that did not opened as *By layer* with the tower on.
  The tool lists them in the form that worked.
- A job file that the tool wrote with `--by-object`, two parts with one filament change, kept both settings and came
  out with the time, changes and grams that the tool had said.
- A download made for another printer and switched to the P2S opened ready to slice, with the P2S, its process and both
  filaments. So do the switch here instead of leaving it to the user.
- Bambu Studio works out the purge volumes between filaments again by itself, as its window **Purging volumes for
  filament change** says, unless that is turned off in its preferences. The tool slices with the volumes in the file.
  So a switched download with many filament changes takes more grams there than the tool says, in the same time. Whether
  a job file written from parts does too when it has many changes is not known yet.
- A file that is already sliced is no shortcut: it opens as an ordinary project that still has to be sliced.

The user still compares their slice with your numbers before anything prints. The printing file says how close the two
have to be, and what to click when something differs.
