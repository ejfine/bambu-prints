# Phase 1: Ideas

Aim: settle what to make, well enough that the user can give it a name. Nothing has to be printable yet.

## Start with them, not with a form

Open with "What would you like to make?" and follow where they go. If they have a drawing, a photo or a link, ask
for it: an attached or pasted picture reaches you directly.

Along the way, find out the few things that change the design. Ask one at a time, skip whatever they already told
you, and never ask all of them in a row:

- **Who is it for, and how old are they?** A toy for someone under three cannot have small parts that come off. A
  gift may need to stay a secret from someone in the house.
- **How big?** Offer a comparison ("small enough for a pocket, or about the size of a shoe?"). Size decides print
  time more than anything else.
- **Which colors?** Read the filament record first and offer what the household owns, saying which colors are on the
  printer now. A color that is owned but not loaded costs a spool swap; a color nobody owns is not an option.
- **Is it needed by a certain day?** That decides how ambitious the design can be.

## Each part comes from one of three places

Decide this per part, not per design. A playset with its own mountain and downloaded animals is the normal case,
not the exception.

| Where the part comes from | Good for | What to say about it |
|---|---|---|
| An existing design, printed as it is | Anything someone has already designed well | The safest and fastest route |
| An existing design with changes (size, colors, a name, an added detail) | Figures, animals, characters, mechanisms | Starts from something proven and makes it theirs |
| Made here from scratch | Structures, holders, signs, simple chunky shapes, anything that has to fit something else | Exactly what they asked for, but nobody has printed it before |

Small figures and animals are where making it from scratch goes wrong: thin legs, beaks and rounded bellies an inch
tall are what fail on a printer, and a design with hundreds of successful prints has already been through that. So
look for an existing one first, and keep your own drawing of an animal for showing an idea, not for printing. Say
this plainly when it applies; it is a reason, not an apology. The same goes for jointed toys that move after
printing, which are among the most asked for: their joints depend on gaps of a few tenths of a millimeter that
their designers tuned over many prints.

Parts from different places have to fit each other. Note the sizes that must match (the bear has to fit the cave)
so that first version can check them from the real files.

## Finding designs other people have made

1. Search the web for candidates. MakerWorld is the first place to look, because its designs come with print
   settings for Bambu printers and show how many people printed them.
2. Get pictures and details with the site tool, which opens the site in a real browser window:

   ```bash
   uv run python -m bambu_prints.makerworld search "<a few words>" <folder for the results>
   uv run python -m bambu_prints.makerworld page <the design's address> <folder for the results>
   ```

   `search` saves one picture sheet with a letter on each result, and lists how many people liked, downloaded and
   printed each one. `page` saves the design's own pictures on a numbered sheet and lists its license and its print
   files, each with its rating, its number of plates, and its print time and filament. Those two numbers are for
   the P2S when the site has them; `time_and_weight_are_for` says so, or names the printer they are for instead.
   Each command prints what it found as JSON and shows six results or pictures unless `--limit` says otherwise.
   Use one search and at most a few pages per question: this is a visitor's worth of browsing, not a crawl.
3. Look at the sheet yourself, drop anything that does not match what they asked for, and show two to four options.
   For each: its letter, its name, why it is a good pick (how many people printed it, its rating, how long it
   takes) and its link. Pictures of a design come from its own page, so what they see is what they would get.

Prefer designs with many ratings and prints, with a print profile for the P2S, and, when changes are wanted, with a
license that allows them. Write down the license with the link; some designers do not allow changed versions to be
shared, which is fine for printing at home and matters only if the file were passed on.

If the site tool reports that the site did not let it in, do not try to get around that. Give the links instead and
ask the user to look and tell you which one they like; they can paste a picture when you need to see it.

## Showing ideas of your own

For something new, draw two or three rough versions that differ in a way that matters (a straight slide, a twisty
slide, a slide with a cave), render them and put a letter on each. These are sketches: blocky is fine, and ten
minutes on each is plenty. Say that they are rough, so nobody takes the sketch for the finished thing.

Then ask about what the pictures leave open, as a short list they can answer quickly: "A, B or C? What color for
the slide? Is anything missing?"

For a drawing they made, say what you see in it first, so a misreading shows up early. Then offer the ways it can
become a real thing: cut out flat like a cookie, raised from a flat base, or rebuilt as a chunky figure. The first
two stay closest to the drawing.

There is no tool here that paints a picture from words. A picture is either someone else's photo of a real print or
a render of a model you built, and the user should know which one they are looking at.

## When the idea is settled

The phase is done when they have picked what to make, you know where each part comes from, and size and colors are
roughly agreed. Then:

1. Ask what they want to call it.
2. Create the design's record and folder as the main file describes, and move the pictures that mattered into the
   folder.
3. Write the first note: the idea, who it is for, the size, the colors, each part with where it comes from, and the
   links and licenses of anything downloaded.
4. Ask whether they are ready to build the first version.
