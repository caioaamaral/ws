---
name: presentation
description: Make or change a slide deck of a group of workspaces under ~/ws (`~/projects/<group>/presentations`). Use whenever the user asks for a presentation, deck, slides or a talk about a package or topic, wants a slide or a slide figure added or changed, wants a deck republished or exported, or a handoff mentions a deck, even if they only say "make slides about X". Takes an effort level, `low`, `medium` (default) or `high`, for how much work the deck should look like it took.
---

# Make a slide deck

Every deck lives outside the workspaces, in `~/projects/<group>/presentations/<deck>/` (`<group>` is the
workspace's group, `ws config workspace.group`), next to the group's other
presentations, and looks like the first one, `sonar-visualization/README.md`. Paths below are relative to that
`presentations/` folder. Read these before writing anything:

- `README.md`: the folder layout of a deck, the index of the presentations and the steps to start one.
- `GUIDE.md`: palette, fonts, slide anatomy, recurring layouts, HTML
  skeleton, narrative rules, figure style, diagrams, tooling. Open the example slide it names for each layout: `slides/<id>.html` of the published deck, read with `Artifact` `read`.
- `_template/figure_template.py`: the matplotlib style, standalone.

## Effort

The deck should look like the work of the person presenting it, not like generated text. The effort level (the
skill's argument, or what the user says: "quick slides", "for the board") sets how much work it should show. Ask when
neither says; default to `medium`.

| | `low` | `medium` | `high` |
| --- | --- | --- | --- |
| Looks like | an hour or two, for the team | a few hours, made today | a polished talk for a wider audience |
| Section names | short, cinema style: "The library", "The plan" | same | same, or a full phrase |
| Slide titles | topics: "Uploads", "Limits" | mostly topics, a short claim where it helps | a claim per slide, as the guide's "Slide anatomy" says |
| Body text | a few words per line, plain | short plain sentences | full sentences, every term defined |
| Figures | reuse existing ones and screenshots | reuse plus a few new ones | a figure per idea, same data across slides |
| Small texts (captions, lines under code) | only when the figure or code does not say it | same | a line per point |
| Colors | steady: accent for labels and card titles, white for bold words, one pair for the two sides of a comparison | same | a color per concept, kept across slides (cyan beam, pink bin) |

The presenter may not be a native English speaker: at every level, use short sentences, common words and simple
structures, no idioms, and correct grammar.

At `low` and `medium`, write like someone who knows the topic and is in a hurry, and avoid the marks of generated text:

- two clauses joined by a semicolon or a colon in a title ("Three layers; only X does Y");
- "X, not Y" contrasts and "X, done" or "already" endings;
- triads of perfectly parallel phrases, every bullet opening with a bold keyword, em dashes;
- subtitles that list everything a section covers ("What it draws, how it is layered, how it is used...").

When revising a deck for effort, keep the text that already reads like a person wrote it; change only what reads
over-polished. List the candidates (slide, before, after) and let the user approve or deny each one before applying
it. Clever, information-dense lines ("miss one and it leaks, run it too late and it crashes") are a sign: a person
making slides in a few hours lets the figure speak. Never remove a line if the slide would then look empty (its
content ending above about two thirds of the height): keep it, or offer a shorter version.

## Steps

1. **Brief first.** Write or read `<deck>/README.md`: audience, the question the deck answers, the
   answer it argues, the outline (sections, one line per slide), figures to reuse and to make, open points. Settle
   the open points and the outline with the user before building: length (about one slide per minute, dividers
   included), audience, what may be shown.
2. **Figures.** Copy the template to `scripts/<deck>_figures.py`, write PNGs into `figures/`. Mermaid diagrams: the
   `.mmd` in `scripts/`, rendered on `#1e1e1e` with `mmdc ... --backgroundColor "#1e1e1e"`
   (the guide's "Diagrams"). Look at every PNG with the Read tool before using it.
   A vault figure is copied into `figures/` (the vault stands on its own); figures of other decks or packages are
   linked, never copied.
3. **Slides.** Build a claude.ai Slides artifact: `Artifact` with `action: "quickstart"`, `intent: "slides"`, then
   create it from the Slides type and follow the instructions its result gives. Slides are `<section>`s with inline
   styles copied from the guide's skeleton; speaker notes in `<aside>`; every `<img>` has a precise `alt` (the blob
   ids do not say which PNG they are).
4. **Published links.** As soon as the artifact exists, put its claude.ai link (`https://claude.ai/artifact/<id>`) in
   two places: a `Published:` line at the top of the deck's README and the deck's row in `README.md`.
   Every later session finds the deck through that link (`Artifact` `read` with it, before any republish).
   The artifact is the source of the slides; they are not copied into the folder. When the user exports it to
   PowerPoint and uploads it (SharePoint), add that link next to the published one.
5. **README.** Turn the brief into the deck's README, in the shape of the sonar deck's: sections table, published link,
   layout, figures per slide, how to regenerate the figures. Ask the user before consolidating the README of a deck
   still under review.
7. Run `linter:markdown` on the READMEs and `linter:mermaid` on any `.mmd`.

## Rules that are easy to miss

- One idea per slide; about 55 words of visible text, the rest goes in `<aside>`. Titles follow the effort level.
- Speaker notes are a prompt, not a script: "TALK ABOUT" with 2 to 4 short numbered points in speaking
  order, an empty line, then "REMEMBER" with the numbers and facts to have at hand, about 40 words in all. No paragraphs: long notes make the
  presenter nervous. The Slides page reads notes as plain text: a plain newline becomes a space, but `<br>` is
  kept as a line break (`<br><br>` gives an empty line), so separate the lines with `<br>`. Explanations and sources go in the deck's README
  or the documents it links. Keep the notes in one script (`scripts/notes.py`) that writes them into the slides.
- Green works, pink fails, orange is a caveat: on text, figures and eyebrow labels alike.
- Honest limits next to every recommendation.
- Keep a plugin's internal design out of a deck meant for a wider audience.
- Slides and speaker notes never mention other decks, "the deck" or how presentations are kept: the audience does not
  know them. Cite the decision or the document's content instead.
- No contradictions across slides: a claim made early (tests, rates, scope) must match the limits slide.
- No code, names or numbers from projects outside the workspace, and no proprietary names (memory
  no-proprietary-references).
- Screenshots: never grab the desktop unless the user says it is safe. Use existing PNGs (package `doc/`,
  `plans/<package>/doc/`) or render offscreen.
