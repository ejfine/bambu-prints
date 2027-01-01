# Phase 3: Finishing touches

Aim: make it theirs, make the parts hold together, and make sure it survives being played with. Three things get
decided here, and each ends in a choice by the user: personal details, joints, and sturdiness.

After any change, show a new picture with the new print time and filament.

## Personal details

People rarely think to ask for these, and they are what makes a print a keepsake. So look for places yourself and
bring specific ideas, before the files are final. This applies to a downloaded design as much as to your own.

- Look at every side: the underside, the back, and the faces that end up hidden when parts are assembled. The
  hidden ones suit a secret message, like a note under a part that lifts off.
- Offer two or three ideas, each naming the surface and the exact words or drawing: "your name under the base", "a
  splash where the slide meets the water". Ideas that have gone down well: a name, a silly phrase, a message for
  the person it is a gift for, a title for the toy, a small drawing, a sound effect where the action happens.
- Ask before using a joke or a reference to a book or a show. It only lands if the child knows it.
- They pick, change or decline. If they decline, add nothing and do not bring it up again for this design. If the
  design has no good surface, say so in a sentence instead of forcing an idea.

How to make it print well:

- Engrave into the surface, in the part's own color. That adds no color changes, and only a little time for
  tracing the letters. Do not raise text from a face that lies on the plate or has to stay flat.
- Keep it on one solid section, shallow, and clear of joints, thin walls, parts that carry load and faces that have
  to fit another part. On a jointed toy, letters that cross a joint can weaken it or fuse it.
- Depth: about 0.8 mm for words and drawings meant to be seen, 0.6 mm for something hidden.
- Letter height: bold letters at least 5 to 6 mm tall for a name that should be readable. Letters around 3 mm come
  out faint, which suits a secret and nothing else.
- Font: a plain bold one (DejaVu Sans Bold) or a rounded one (Nunito ExtraBold). At 5 mm the strokes of both are
  thick enough to print, so the choice is one of looks: show the words in each and let the user pick. Use the plain
  one when they have no preference.
- Check the picture from the side the words are read from. Text placed on an underside is easy to get mirrored, and
  text can land in a hollow where it cuts nothing useful, while every number still looks fine.

The modeling file shows engraving for a part made here and for a downloaded one. Names stay in the design's folder
and the tracker.

A jointed download is the exception. When the check shows `negative_parts` above 0, its joints are cut by shapes
that only Bambu Studio's project file carries, and engraving the way the modeling file shows would drop them and
fuse the toy into one block. For such a toy, offer what does work today: its colors, its size within what the gaps
allow, or a name tag printed beside it.

## How the parts hold together

Skip this for a design in one piece.

The first way of joining parts that works is rarely the best, and changing it after printing means printing both
parts again. So before the design is final, compare at least two ways for each joint and give the user the choice,
with your recommendation. For each way, say which movements it stops (sliding sideways, twisting, lifting apart),
how the parts come apart again, where it is weakest and how it prints. Printing it as one piece belongs in the
comparison whenever that is realistic.

| Way of joining | Stops | Does not stop | How it prints, and what to watch |
|---|---|---|---|
| Dovetail (a wedge-shaped rail in a matching slot) | Pulling apart sideways | Lifting out along the slot | Upright, without supports. Needs a clear path to slide in, so it cannot join two faces that simply meet. |
| Pegs and holes | Shifting and twisting, with two or more pegs | Lifting apart | Short, fat pegs pointing straight up. Or print the pegs separately lying on their sides, which is stronger and lets a broken one be replaced. |
| Pocket or outline (one part sits in a shallow recess in the other) | Sliding, a little | Lifting apart; tipping out when shallow | The simplest. About 3 mm deep holds; 1.2 mm turned out too shallow. Needs a base thick enough for the recess. |
| Snap clips | Lifting apart as well | Wear: PLA is stiff, and clips can break with repeated use | Thin, so print them lying flat, and expect to tune them. |
| Glue | Everything | Coming apart ever again | Nothing special. Right when the parts never need to separate. |
| One piece | Everything | — | May need supports or more colors in one job; compare the print time. |

Ways can be combined, such as a pocket with two pegs. Do not use magnets in anything a child handles: a magnet that
works loose is dangerous if swallowed.

Think about how it gets carried. If a child will pick the toy up by one part, the joint has to stop lifting apart
or the rest stays on the table.

For the gap between mating faces, start from 0.1 to 0.2 mm on each side for a snug fit and 0.3 to 0.4 mm for one
that slides easily. These are starting points, not tested values, so keep the gap as a named size and, when the fit
matters, print a small test piece of just the joint first; it takes minutes and saves reprinting the real parts.
Check the gap along the whole joint in the model, not at one spot: a joint can measure right at the top and be
millimeters loose further down.

## Sturdy, and fine for whoever will hold it

Go through these for every design and fix what you find, then tell the user what you changed and anything they
should know. This is a check of the object, so keep it matter-of-fact.

- **Small parts**: anything that could come off, or is printed loose, and would fit in a small child's mouth. Ask
  who else is around the toy besides the person it is for. Make such parts bigger, attach them, or say clearly that
  the toy is not for the youngest ones.
- **Thin bits**: legs, antennas, clips and thin walls snap along the print's layers. Thicken them, shorten them, or
  turn the part so the layers run along the thin feature instead of across it.
- **Edges and points**: round them. A sharp corner on hard plastic hurts, and rounded edges also print cleaner.
- **Tipping**: a tall part on a small foot falls over in play. Widen the base or lower the weight.
- **Moving parts**: joints need enough gap to move after printing, and nowhere a finger gets pinched hard.
- **Heat**: PLA softens in a hot car or on a sunny windowsill. If that is where it will live, say so and ask an
  adult about another material.

A shape can pass every check here and still be weak once printed. Say that the real test is the printed part: a
firm tug and twist on every joint and thin feature before it goes to a younger child.

## Done when

Personal details are chosen or declined, every joint has a chosen way of holding, and the sturdiness check has no
open points. Write a note with each choice and the final files, and ask whether they are ready to plan the
printing.
