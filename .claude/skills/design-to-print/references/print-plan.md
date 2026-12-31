# Phase 4: Print plan

Aim: decide which parts print together, in what order and when. A good plan, in this order of importance: the
prints succeed, the user makes few trips to the printer, the whole thing takes little time, and little filament is
wasted.

## Before planning

- Read the filament record and confirm with the user what is in the printer now. Write back any change.
- List the final parts with their colors and how many of each.
- Add up the grams each color needs once you have sliced, and ask whether any of those spools is nearly empty. A
  spool that runs out at night stops the job until morning.

## Compare plans by slicing them

Do not choose a layout by reasoning alone. Lay out each candidate, slice it as the slicing file describes, and
compare the print time, the filament including waste, and the number of filament changes. One measurement shows how
far apart two plans can be: two small parts in two different colors on one plate took about 5 hours and over 100 g
printed layer by layer, and 53 minutes and 22 g printed one after the other.

The choices that make the difference:

**Which parts share a plate.** Every extra job costs the printer's start-up (about 7 minutes), the time to clear
the bed (in the timing record), and someone being there. Parts that fit together on one plate usually belong
together.

**All together, or one after the other.** Bambu Studio calls this *Print sequence*: *By layer* builds every part on
the plate one layer at a time, and *By object* finishes one part before starting the next.

- Parts in different colors, each part a single color: *By object*. The color changes once between parts instead
  of on every layer, which is where the hours and the wasted filament come from.
- *By object* has a price. The print head needs room, so the slicer keeps about 7 cm free around each part and
  fewer fit on a plate. Tall parts are restricted, because the head or its rail can hit a part that is already
  finished; the P2S preset allows 32.5 mm under the rail and 141.5 mm under the lid. The slicer checks all of this
  and reports a conflict, so let its result decide and never assume a layout is safe.
- *By object* cannot use a prime tower, so turn the tower off for such a job.
- When a part fails in a *By object* job, the parts before it are already finished. In a *By layer* job everything
  on the plate is lost together.
- Parts all in one color: *By layer*. It packs tighter, and *By object* gains nothing.
- A part with several colors inside it needs *By layer* with the prime tower. Each change costs about 2 minutes and
  some purged filament, so see whether fewer changes would do: fewer colors, colors that change with height
  instead of side by side, or the part split into single-color pieces that plug together.

**Which way up each part prints.** Flat face down, no supports wherever that is possible, layers running along
thin features instead of across them, and engraved text where it prints cleanly. Add supports only when no
orientation avoids them, and a brim under small feet that could come loose.

**The order within a *By object* job.** Bambu Studio prints in the order of its object list, so give the list
order. The printer's camera looks in from the front left corner. Start at the back right and work toward the front
left, with tall or wide parts at the back right, so finished parts stand behind the one being printed and the user
can still watch it. The camera is the tie-breaker only: head clearance, strength, sticking to the plate and
supports come first. When they force a blocked view, tell the user.

**Test pieces first.** A test piece for a joint is its own short job at the start, because what it shows may
change the real parts.

## Fit the jobs into the day

Read the timing record, look up the time where the printer is, and ask when they will be near the printer.

- A job can start only when someone is there and the bed is clear. After a job ends, allow the bed-clearing
  minutes from the record before the next one can start.
- No job starts after the latest start time in the record. A job may run through the night, though, so the longest
  job goes last in the day and has to be started before that time.
- Opening the file, slicing and checking in Bambu Studio takes about ten minutes before each start. Plan the
  overnight job to start at least fifteen minutes before the latest start time, so a problem can still be fixed.
- Among the shorter jobs, the one the child most wants comes first, so there is something to hold early on.
- When nothing can start today any more, say so and say when the first job can start tomorrow.

For a job with many color changes, say how many grams of waste it will drop and ask them to empty the waste bin
before it starts. A bin that overflows can stop a long job.

## Present the plan

Show a short table in everyday words, with the slicer's plate picture for each job:

| Job | What is on it | Colors | Takes | Start | Done |
|---|---|---|---|---|---|
| 1 | Test piece for the lid | Blue | 14 min | Now | 3:10 pm |
| 2 | Animals | Black, white | 2 h 50 min | After job 1 | About 6:20 pm |
| 3 | Base | Blue | 6 h 10 min | By 6:45 pm | Overnight |

Say what they will need to do between jobs, and ask whether the plan works for them.

## Done when

They agree to the plan. Then record each job as the main file describes, with its parts, colors, expected time,
grams, filament changes and print order, write each job's file into the design's `print` folder as the slicing file
describes, and move on to printing.
