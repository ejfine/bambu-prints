# Phase 5: Printing

Aim: every job printed and confirmed good. The user does each step in Bambu Studio and at the printer; you tell them
what to click, check their slice against yours before anything prints, and keep the plan up to date.

Take the jobs in the plan's order, one at a time.

## 1. Before each job

Look up the time where the printer is and compare it with the latest start time in the timing record. When a job
can no longer start today, say so and say when it can start tomorrow. If things ran late, rework the order instead
of squeezing a job in.

Make sure the design's `print` folder holds exactly one file for this job, the current one, with the pictures of its
plate beside it, and that anything older has moved to `old`.

## 2. Open and slice

Give these as numbered steps, with the names exactly as below:

1. In Bambu Studio: **File**, then **Open Project**. Go to
   `C:\Users\Public\Documents\bambu-prints\projects\<short-name>\print`, pick the job's file and choose **Open as
   project**. If it asks about saving the project that was open, they can say no.
2. A quick look: the printer says **Bambu Lab P2S 0.4 nozzle**, the plate type matches the filament record, and
   the project's filaments are the colors of this job, in the order you tell them.
3. Click **Slice plate**.
4. Compare what it shows with the numbers you give them from your own slice: "It should say about 2 hours 50
   minutes and 38 g."
5. Send you a screenshot of the whole window either way.

Telling them the expected numbers lets them see for themselves whether it is right. The screenshot is for you: it
saves them typing, and it shows things they would not think to mention.

What Bambu Studio may show when the file opens:

- **A star in the window's title**, the mark of a changed project. A download that was switched to the P2S shows it
  right after opening, which is expected.
- **A warning triangle about non-manifold or open edges, with an offer to repair.** Some downloads carry such edges:
  a jointed one with 62 open edges sliced correctly as it was. They leave the repair alone unless slicing fails.
- **Sync Printer Information**, a question whether to adapt the file's settings to the connected printer. It comes up
  for a file made for another printer, which a file in the `print` folder should not be, so check that they opened the
  right one. If they did, they click **Cancel** and pick the P2S by hand, which is known to work. **Adapt Settings**
  has not been tried.

## 3. Compare before anything prints

Your own slice of the same file is the reference. From their screenshot, check:

| What | How close it has to be |
|---|---|
| Total time | Within 5 minutes or 5%, whichever is more |
| Filament in grams, in total and per color | Within 1 g or 5%, whichever is more |
| Number of filament changes | The same |
| Print sequence, parts on the plate, colors | The same |

A download that was switched to the P2S and has many filament changes can show several percent more grams than your
slice, because Bambu Studio works out the purge between filaments again by itself; one with 18 changes showed 22.63 g
instead of 21.22 g. That is fine as long as the time and the number of filament changes match. Tell the user to expect
it when you give them the numbers.

They print only when all of it matches, or when you understand the difference and it does not matter. The mismatches
that have happened, and what fixes each:

- **Hours longer, with hundreds of filament changes, on a job planned *By object*.** Bambu Studio is printing it
  layer by layer. A job file written by `bambu_prints.job_file` keeps the setting, but one written with the slicer's
  own command loses it on the way, and the setting can also have been changed after the file was opened. In the
  process settings, open the **Others** tab, set **Print sequence** to **By object** and untick **Enable** under
  **Prime tower**. Slice again.
- **The opposite: a job planned *By layer* shows *By object*.** The last job's setting was left behind, and the
  head could hit a tall part. Same place: **Print sequence** back to **By layer**, and **Prime tower** enabled if
  the job has more than one color. Slice again.
- **Everything in one color.** The project had only one filament when the file opened. **File**, **New Project**,
  sync the filaments from the printer with the button beside the project's filament list, check that every color
  of the job is listed, then open the job's file again.
- **A different printer or plate.** They pick the P2S and the right plate, then slice again.

Bambu Studio drops a setting it does not recognize as changed without showing any message, which is why every job
gets this comparison and none is trusted unseen.

On a *By object* job, Bambu Studio may show a notice suggesting **Auto Arrange**. The file is already arranged with
the room the print head needs and in the order the slicer chose, so they leave it alone. If they did click it, ask
for a screenshot and check the layout and order again before printing.

## 4. Start it

1. The bed is clear and clean: no scraps, no thin line left at the front from the last job, the right plate on.
2. Click **Print plate**. A send window opens and nothing starts yet.
3. In that window each color of the job points to an AMS slot. Tell them which color goes to which slot from the
   filament record; a wrong one is fixed by clicking it and picking the right slot.
4. Leave the other options as they are and click **Send**.
5. Watch the first layer. Every part should lie flat and stuck down. Stopping now costs minutes; stopping later
   costs the whole job.

Tell them the clock time it will finish, and write a note that the job started.

## 5. When it finishes

- The print lets go once the plate has cooled: a few minutes, until the bed reads about 35 °C. Then lift the plate
  out and flex it gently. A part that has to be forced is not cool yet.
- A jointed toy comes off stiff. Once it is fully cool, bend each joint gently once to free it; a little crackle
  the first time is normal.
- Clear everything off: brims, the prime tower, loose wisps and the line at the front.
- Ask for a photo and look at it for anything stringy, warped, missing or the wrong color.
- When they say it came out right, close that job's record. The next job can start once the bed-clearing minutes
  from the timing record have passed.

## When a print goes wrong

Ask for a photo before guessing, then change one thing and say why. Repeating the same job unchanged rarely works.

| What they see | Usual cause | What to change |
|---|---|---|
| A part came loose, or a tangle of plastic | Poor grip on the plate | Wash the plate with dish soap and water and dry it; add a brim; check that the part lies on its flattest face |
| A drooping or missing overhang | Needs support, or a better way up | Turn the part, or add supports under that spot only |
| Parts do not fit together | The gap is wrong | Change the gap size and reprint only the affected part; this goes back through finishing touches |
| Wrong color somewhere | A color pointed to the wrong slot | Fix it in the send window next time; reprint if it matters to them |
| Thin features snapped coming off the plate | Too thin, or removed while warm | Let it cool fully; thicken the feature if it happens again |

Update the plan and the job's record with what changed.

## After the last job

- Put it together with them. If something does not fit, that part goes back to finishing touches.
- Before it goes to a younger child, every joint and thin feature gets a firm tug and twist. A model cannot show
  how strong a printed part is; the part in the hand can.
- Ask how it turned out, and write down what worked (a gap that fit, a brim that held) so the next design starts
  from it.
- Close the design's record once they confirm that everything is printed.
