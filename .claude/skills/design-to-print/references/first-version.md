# Phase 2: First version

Aim: every part exists as a file that could be printed, and the user likes how it looks. Printable, not polished:
names, joints and print settings each have their own phase, and work on them now is wasted if the shape changes.

## Parts that come from a download

Model sites do not hand files to this session, so the user downloads and you take it from there.

1. Check that they are at the Windows PC. From a phone they cannot save a file where you can reach it; if that is
   where they are, write down that the download is still to do and carry on with the other parts.
2. Tell them exactly what to click: on the design's page, pick the print file you agreed on, click the small arrow
   beside **Open in Bambu Studio**, choose the 3MF download, and save it in
   `C:\Users\Public\Documents\bambu-prints\downloads`. If the browser put it in its own Downloads folder, they move
   it across.
3. Find it: `ls -lt /workspaces/windows-file-mount/downloads`. A name ending in `.crdownload` or `.part` is still
   arriving. When a name ends in ` (1)`, the browser saved the same thing twice; compare the two and use one.
4. Treat it as a stranger's file: check that it is a sound archive with `unzip -tq <file>` and never run anything
   from inside it. Copy it, unchanged, into the design's `models/downloaded` folder, and beside it write a short
   note with the page's address, the designer and the license.
5. Look at what you got: `uv run python -m bambu_prints.check_model <file>` for sizes and pieces, then a picture.
   Compare with what the page promised. A file can hold several plates or versions, and the one they wanted may be
   one of many: the check says which plate each part is on, and the preview draws a single plate with `--plate`.
   Read the check with the design in mind. A jointed toy is meant to be several pieces with small gaps
   between them, and many are stored as one solid body plus cutter shapes that Bambu Studio cuts away when
   slicing, so the plain shape in the file is not what gets printed; the check reports the pieces and gaps after
   those cuts.
6. Slice it: `uv run python -m bambu_prints.job_file project <file>`. For a download, a slice without errors is what
   shows it will print. The result names the printer the file was prepared for. Most were prepared for some other
   Bambu printer, which is fine: slice it again with `--switch-to-p2s` and quote those numbers. The slicing file
   covers the rest, including a file that is refused as not a complete project.

## Parts made here

Write one script per part in the design's `source` folder, with every size named at the top in millimeters, so a
change after a test print is one number. The modeling file has a worked example and the traps.

- A size that has to fit something real is never guessed. Ask the user to measure it, say exactly where from and
  where to, and repeat the number back in millimeters and inches before using it.
- A size that has to fit a downloaded part is measured from that part's file.
- Where two parts slide or plug together, make the gap between them a named size too. Its value gets settled in
  finishing touches, with a small test print if the fit matters.
- A part longer than 256 mm in any direction does not fit the printer and has to be split. Split it where a joint
  will be least visible and least stressed, and leave the choice of joint to finishing touches.

## Check every part before showing it

- `uv run python -m bambu_prints.check_model <file>`: each part should be a closed solid in one piece that
  fits the printer. Two pieces where you meant one usually means something floats a hair above what it should touch,
  and no picture will show you that.
- A picture from four sides, looked at by you: `uv run python -m bambu_prints.render_preview <file> <picture>`.
- A quick slice for print time and filament, with the color the part will have:
  `uv run python -m bambu_prints.job_file parts --part <file> '#FF6A13'`. It also proves the part can be sliced at
  all.
- Where parts meet, check the real numbers against each other: the opening against what goes through it, the peg
  against its hole.

## Show it and listen

Send the picture with the size in millimeters and inches, something to compare it to, the print time and the grams
of filament. For several parts, show them together the way they will sit when assembled, and say which part is
which color. The preview draws one file, in the user's own colors when you give them with `--colors`, and the slicer's
plate picture (see the slicing file) shows several parts laid out together, each in its color.

When the time is longer than they expected, say what would shorten it. Size is the big lever: at 80% of its size
a part needs only about 60% of the filament, and a long print shortens by nearly as much. Slice the smaller version
and quote its real numbers instead of estimating.

Then change what they ask for and show it again. Keep to shape and size here. When they bring up a name to engrave
or how the parts should lock together, write it down and tell them it is the next step.

## Done when

Every part is a file that passes the checks and slices without an error, and the user likes its look and size.
Write a note with each part's file, size, print time and grams, and ask whether they are ready for finishing
touches.
