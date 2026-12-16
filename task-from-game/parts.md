# Mode 2: parts

Use this after mode 1 gave a task that is fair and hard enough.

A good part shows up in two places. Look in both, and prefer what is in both:

- **Where Astra lost points** in mode 1, and what the maker said when they played its game.
- **Where the maker had trouble:** things they said were still wrong after the AI said they were fixed, or that broke
  again later. Look in the Codex sessions for this game's folder (`%USERPROFILE%\.codex\sessions`) and the git history,
  and ask: "What took the most goes to get right?" Don't count rounds where they only changed their mind.

**One feature added to a game is usually too easy.** Changes of a few hundred lines scored 0.80 to 1.00. A part has to
run through several systems at once, such as movement, physics, animation and the computer players.

Turn down menus and text, more of the same content, setup trouble, and anything that is obvious from the code or can be
solved without running the game.

Show the maker **at most three**, best first. For each, one sentence on what a player sees, one on why it is hard with
the evidence, and one on how you would check it. They choose. If none is good, say so and go to mode 3: one weak task is
worse than none. Parts that share a cause are one task.

## What is different from mode 1

Each part gets its own task folder with a fresh `package/`. The finished game stays locked: copy it to
`solution/project/` and start at stage 2. Plays and checks from mode 1 can be copied where they fit.

- **The starting project** is the finished game with the part properly taken out, still building and running, with no
  leftovers of it in the code, the settings or the history. It keeps the start options, status file and input file.
- **The instructions** say what is already there, what is missing, and that the rest has to keep working. The game's own
  art is supplied; only what the part needs is made.
- **Every point is for the part.** What already worked in the starting project earns nothing. Breaking it is a deduction.
- **The proof:** the starting project with one harmless file added still has to score 0. Run the other builds too, changing
  only the part: its words without its workings, a near miss, its looks only, its play only. Leave out the box test if the part adds
  no models.
