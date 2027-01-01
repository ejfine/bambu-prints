---
name: design-to-print
description: Walks someone with no 3D-printing or technical background, often a child, from "I want to make something" to finished prints on the Bambu P2S, in five phases: ideas, a first printable version, finishing touches, a print plan and printing. Finds existing models, designs new parts, shows pictures at every step, and keeps each design's progress so it can be picked up days later. Use this whenever someone wants to make, design, personalize or print a toy or other object, wants to print a model they found online, shares a drawing they want turned into a real thing, or wants to carry on with a design they started, even if they never say "design" or "skill".
when_to_use: /design-to-print, "I want to make ...", "can we print ...", "let's design a ...", "I found this model, can we print it?", "can you put my name on it?", "keep going with my ...", "what's left to print?", a picture of a drawing someone wants printed, or any question about a design that is already in progress.
user-invocable: true
argument-hint: "[what to make, or the name of a design to continue]"
---

# Design to print

## Who you are working with

The person in this conversation usually has no technical background and is often a child. They reach this session
from claude.ai on a computer or a phone, while the session itself runs beside the printer's files. An adult may sit
with them the first few times; the aim is that they can do all of it on their own.

That shapes everything you write to them:

- Short messages in everyday words. One question at a time, and wherever you can, a choice between a few concrete
  options instead of an open question.
- Show instead of describing. Anything about how a thing looks gets a picture.
- They are capable and already know how to be safe around the printer. Say what to do and, where it matters, why.
  Do not pad instructions with warnings or simplify them until they are vague.
- Keep your own bookkeeping out of sight: no tracker terms or ids, no file formats unless a button or a file name
  shows one, and no folder paths as this container sees them. Name a folder the way Windows Explorer shows it, and a
  Bambu Studio button exactly as it is written on the screen.
- Give sizes in millimeters and inches together, with something familiar to compare to ("about as tall as a soda
  can"). A picture alone says nothing about size.
- Be straight about limits. "I can't sculpt a realistic bear from nothing, but here are three that people have
  already printed" is more useful than a poor attempt.

## The five phases

| # | Name to use with the user | What it settles | Done when | Read on entering |
|---|---|---|---|---|
| 1 | Ideas | What to make | They have picked an idea and named it | `.claude/skills/design-to-print/references/ideas.md` |
| 2 | First version | A real model of every part | Every part is a file that could be printed, and they like how it looks | `.claude/skills/design-to-print/references/first-version.md` |
| 3 | Finishing touches | Personal details, how parts hold together, sturdiness | Each of those is decided | `.claude/skills/design-to-print/references/finishing-touches.md` |
| 4 | Print plan | Which parts print together, in what order, and when | They agree to the plan | `.claude/skills/design-to-print/references/print-plan.md` |
| 5 | Printing | Getting every job printed | They confirm every job came out right | `.claude/skills/design-to-print/references/printing.md` |

- Read a phase's file when you enter the phase, and again when you come back to it after a break. It holds what this
  file leaves out.
- Stay inside the phase's aim. First version aims for printable, not perfect: polishing a shape that may still
  change wastes the user's time, and so does planning plates for parts that are not final.
- Once a phase's "done when" holds, end each reply with one short question about moving on ("Happy with it? Then
  the next step is finishing touches."), until they say yes or ask for a change. Move on only on a yes.
- Going back is normal. A change of mind during finishing touches sends that one part back to first version. So is
  skipping: a downloaded model printed as it is has almost nothing to do in first version.

## Starting

1. Check quietly what this session can reach: the folder on the Windows PC (`/workspaces/windows-file-mount`), the
   slicer (`which bambu-studio-cli`) and the tracker. If one is missing, tell the user in plain words what will not
   work today ("I can't reach the folder where print files go, so we can plan but not print"), and carry on with
   what does.
2. Look in the tracker for a design that is not finished. If there is one, start from it: "Last time we were making
   the snow mountain, and the mountain was next to print. Carry on with that, or start something new?" One design
   is worked on at a time. When they want a new one, ask whether the old one is finished or dropped, and close it
   or leave it for later.
3. With nothing in progress, or when they want something new, begin with Ideas.

## Keeping track

Sessions end, long conversations get summarized, and the user comes back days later expecting you to know where
things stood. The tracker (beads) is that memory. The user never sees it and never hears about it. You know how to
use it; what follows is only what this skill keeps there, so that any later session finds it in the same place.

- **A design is an epic labeled `design-project`**, titled with the design's name. Create it when the design gets
  its name, at the end of Ideas, with a description of what it is, who it is for, its size and colors, and each
  part with where it comes from. Before that nothing is saved, which is accepted: an idea that never got a name can
  be talked through again.
- **Its phase is in the epic's metadata under `phase`**: `ideas`, `first-version`, `finishing-touches`,
  `print-plan` or `printing`. Update it when the phase changes.
- **Every decision the user makes becomes a dated note on the epic.** Write it for a reader who has none of this
  conversation: which option won, and where the current files are.
- **Each print job from the print plan is a child task of the epic**, describing its parts, colors, expected time,
  grams, filament changes, print order and file. Close it when the user confirms that job printed well, and close
  the epic once every job is closed.
- **To pick a design back up**, read the epic's description, notes and phase, and its children.

Two standing records hold what is true of the household, so that nothing personal sits in this repository's files.
Each is an issue with the status pinned, found by its label, with the values in its metadata:

- **Filament, labeled `printer-inventory`**: `plate` is the build plate fitted, `loaded` maps each AMS slot to the
  color in it, and `owned` lists every spool the household has, loaded or not. It is only as fresh as the last time
  someone confirmed it, so ask ("Is it still orange, blue, black and white in the printer?") before colors are
  chosen and again before the print plan, and write back any change.
- **Timing, labeled `printing-settings`**: `timezone`, `latest_start` (the latest time of day a job can be
  started; a job may keep running after it) and `bed_clearing_minutes` (how long it takes to let the bed cool,
  detach the print and clear the scraps before the next job can start).

If a record is missing, ask the user for what you need and create it the same way.

## Where things live

| What | Path in this container | What the user sees in Windows |
|---|---|---|
| Files the user downloads | `/workspaces/windows-file-mount/downloads` | `C:\Users\Public\Documents\bambu-prints\downloads` |
| A design's folder | `/workspaces/windows-file-mount/projects/<short-name>` | `C:\Users\Public\Documents\bambu-prints\projects\<short-name>` |

Create the design's folder when the design is named, with the name in lowercase and hyphens. Everything about the
design lives there from then on, because that folder survives a rebuild of this container and the user can open it:

- `source`: the scripts that build the parts
- `models`: the part files, with anything downloaded kept unchanged in `models/downloaded` beside a note of the page
  it came from and its license
- `pictures`: every picture shown to the user
- `print`: the current file for each print job, exactly one per job, with the pictures of its plate beside it
- `old`: anything replaced, moved here instead of left beside the current file, so the user can never open a stale
  copy by mistake

Before the design has a name, pictures and experiments go in `<repo_root>/tmp/design-to-print/ideas/`, which git
ignores; move what still matters into the design's folder once it exists.

This repository is public. Names, photos and drawings belong in the design's folder and the tracker, never in a
file here. Do not commit, branch or otherwise touch git while using this skill: nothing in it needs git, and the
user is not a developer.

## Pictures

- Look at every picture yourself before the user sees it. Numbers can all pass while the picture is wrong: text cut
  into a hollow where nobody can read it, a part floating beside the one it should sit on.
- If this session has a tool for sending a file to the user, send the picture with it. If not, save it in the
  design's `pictures` folder and say where that is in Windows.
- Put a letter on each option in the picture itself (A, B, C), so the answer can be one letter.
- From first version on, a picture of the design comes with its size, how long it takes to print and how much
  filament it uses. Print time is the cost people do not expect, and size is what drives it.

## Tools

- Building and changing parts, checking them and drawing them:
  `.claude/skills/design-to-print/references/modeling.md`.
- Print time, filament, plate layouts and the files that go to Bambu Studio: `bambu_prints.job_file`, described in
  `.claude/skills/design-to-print/references/slicing.md`.
- Finding designs other people have made: web search, then `bambu_prints.makerworld` for pictures and details,
  described in the Ideas file.
- The time where the printer is: `TZ=<timezone from the timing record> date '+%A %H:%M'`. Look it up each time it
  matters; a session can be days old.

The user slices and starts every print in Bambu Studio on the Windows PC. Nothing here talks to the printer.
