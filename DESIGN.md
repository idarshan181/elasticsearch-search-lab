---
name: Elasticsearch Search Lab
description: A white specimen sheet under a construction grid, where text is rebuilt as tokens made of grid cells.
colors:
  ink: "#111111"
  ink-secondary: "#3d4452"
  mute: "#566070"
  crouwel-blue: "#0057ff"
  blue-ink: "#0046cc"
  blue-wash: "#e8efff"
  grid-hairline: "#e6ebf2"
  surface: "#f5f7fa"
  paper: "#ffffff"
  signal-red: "#c8102e"
  red-wash: "#fdecef"
  state-green: "#1a7f45"
  green-wash: "#e5f4ea"
  amber-ink: "#6b4a00"
  amber-wash: "#fff4d6"
  amber-rule: "#c99a00"
typography:
  display:
    fontFamily: "Chakra Petch, Archivo, system-ui, sans-serif"
    fontSize: "28px"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: "0em"
  headline:
    fontFamily: "Chakra Petch, Archivo, system-ui, sans-serif"
    fontSize: "44px"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0em"
  number:
    fontFamily: "Chakra Petch, Archivo, system-ui, sans-serif"
    fontSize: "32px"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "0em"
  title:
    fontFamily: "Chakra Petch, Archivo, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 700
    lineHeight: 1.3
    letterSpacing: "0em"
  body:
    fontFamily: "Archivo, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.55
    fontFeature: "tnum"
  label:
    fontFamily: "Chakra Petch, Archivo, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 700
    lineHeight: 1.3
    letterSpacing: "0em"
  control:
    fontFamily: "Chakra Petch, Archivo, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0em"
  mono:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
rounded:
  none: "0px"
spacing:
  xs: "8px"
  sm: "12px"
  md: "16px"
  lg: "24px"
  xl: "48px"
  cell: "24px"
components:
  button:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    typography: "{typography.control}"
    rounded: "{rounded.none}"
    padding: "12px 20px"
    height: "40px"
  button-hover:
    backgroundColor: "{colors.surface}"
  button-primary:
    backgroundColor: "{colors.crouwel-blue}"
    textColor: "{colors.paper}"
    typography: "{typography.control}"
    rounded: "{rounded.none}"
    padding: "12px 20px"
    height: "40px"
  button-primary-hover:
    backgroundColor: "{colors.blue-ink}"
  button-danger:
    backgroundColor: "{colors.signal-red}"
    textColor: "{colors.paper}"
    rounded: "{rounded.none}"
    padding: "12px 20px"
  button-danger-outline:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.signal-red}"
    rounded: "{rounded.none}"
    padding: "12px 20px"
  button-danger-outline-hover:
    backgroundColor: "{colors.red-wash}"
  tab:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.blue-ink}"
    typography: "{typography.title}"
    rounded: "{rounded.none}"
    padding: "12px 24px"
    height: "44px"
  tab-hover:
    backgroundColor: "{colors.blue-wash}"
  tab-selected:
    backgroundColor: "{colors.crouwel-blue}"
    textColor: "{colors.paper}"
  input:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: "8px 12px"
    height: "40px"
  card:
    backgroundColor: "{colors.paper}"
    rounded: "{rounded.none}"
    padding: "24px"
  segment-pressed:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    typography: "{typography.control}"
    padding: "10px 16px"
  match-plane:
    backgroundColor: "{colors.crouwel-blue}"
    textColor: "{colors.paper}"
    typography: "{typography.headline}"
    padding: "16px 24px"
  id-cell-hit:
    backgroundColor: "{colors.crouwel-blue}"
    textColor: "{colors.paper}"
    size: "32px"
---

# Design System: Elasticsearch Search Lab

## Overview

**Creative North Star: "The Grid Specimen"**

The page is a type specimen sheet for a search engine. A white ground carries a faint construction grid of 24 px cells, and every panel, rule and glyph sits on it. The signature act is literal: an analysed phrase is rebuilt as letters made of grid cells (a 5 by 7 cell alphabet), its posting lists sit as ruled id cells beneath each token, and the shared ids land on a solid blue plane. The world descends from Wim Crouwel's grid work: chamfered display type, square corners, thin rules, one structural blue.

Density is that of an instrument, not a dashboard. Panels butt against each other and share 1 px rules instead of floating apart on a grey ground; numbers are big, set in the display face, and tabular. Blue does two jobs only: it draws the structure (header rule, panel rules, section titles, the selected tab) and it marks the thing that just happened (a flashed value, a hit id, the matching plane). Everything else is ink on paper.

It rejects the floating-card admin dashboard: grey ground, rounded cards, soft shadows, a decorative accent.

**Key Characteristics:**
- White paper under a visible 24 px construction grid, at every width.
- Square corners everywhere; panels ruled in 1 px blue or ink, never shadowed.
- Chakra Petch for headings, labels and every key number, always at zero tracking; Archivo for running text; mono only for JSON, ids in code and the log.
- Crouwel blue is structure and "just happened"; red is only errors and deletes; green, amber and blue state colours are the brief's.
- Motion travels along the grid axis, ease-out, 220 to 600 ms, and leaves nothing running when it is done.

## Colors

One structural blue on ink and paper, plus a small set of state colours that each carry exactly one meaning.

### Primary
- **Crouwel Blue** (crouwel-blue): the structural colour. Header bottom rule (2 px), card rules, tab borders, the selected tab, primary buttons, focus outlines, hit id cells, answering shards, the matching plane, text selection, and the Chart.js series. 5.6:1 on white, so it also carries text.
- **Deep Crouwel Blue** (blue-ink): blue as text (section titles, tab labels, tooltip triggers, in-query postings, newest log line) and the primary-button hover.
- **Blue Wash** (blue-wash): the quiet blue ground for tab hover, in-query posting rows, replica shard rows, and the "just changed" flash.

### Secondary (state colours from the brief)
- **Signal Red** (signal-red) and **Red Wash** (red-wash): errors, the delete confirm strip, the danger buttons, red cluster health, error status badge. Nothing else.
- **State Green** (state-green) and **Green Wash** (green-wash): green cluster health, completed status badge, the progress-bar fill, primary shard rows.
- **Amber Ink** (amber-ink), **Amber Wash** (amber-wash) and **Amber Rule** (amber-rule): yellow cluster health, paused status badge, and the note callout.

### Neutral
- **Ink** (ink): body text, input and button rules, the ruled cell tables (tiles, postings, stats, shard rows), filled glyph cells, doc-id squares, the pressed search-mode segment.
- **Secondary Ink** (ink-secondary): sub-section titles (h3), field labels, token captions, stats lines, empty-plane text.
- **Mute** (mute): subtitles, tile and stat labels, result ids, log lines, chart ticks.
- **Grid Hairline** (grid-hairline): the construction grid, result-row dividers, code-block border, chart gridlines.
- **Surface** (surface): button and row hover, code blocks, empty progress track, disabled buttons.
- **Paper** (paper): the ground, cards, inputs, buttons at rest.

### Named Rules
**The Structure-Or-Event Rule.** Crouwel blue appears only as structure (rules, titles, the selected tab, primary actions) or as the mark of the thing that just happened. It never decorates.

**The Red Means Loss Rule.** Signal red is reserved for errors and destructive actions (Reset index, Confirm delete). A red that does not mean "failed" or "this deletes" is a bug.

**The Brief's Colours Rule.** Green, amber and blue on health, the status badge and shard rows are the brief's state semantics (green primaries, blue replicas, green progress). Keep them; do not restyle them into the accent system.

## Typography

**Display Font:** Chakra Petch 400/700 (with Archivo, system-ui)
**Body Font:** Archivo variable 100 to 900 (with system-ui, Segoe UI, Roboto)
**Label/Mono Font:** ui-monospace stack, for JSON, code and the activity log only

Both families are vendored as woff2 in `viz/fonts/` under the OFL; nothing loads from another origin.

**Character:** Chakra Petch's chamfered, grid-cut letterforms read as built from the same cells as the token glyphs; Archivo is a plain grotesk that keeps the prose readable. Body text runs tabular numerals throughout so live counters do not jitter.

### Hierarchy
- **Display** (700, 28px, 1.1): the page title only, followed by its one blue diagonal mark. 22px under 600px.
- **Headline** (700, 44px, 1): the matching doc ids on the blue plane. 36px under 600px.
- **Number** (700, 32px, 1.15 to 1.2): tile values, cluster stat values and other key numbers. Key numbers are never below 28px.
- **Title** (700, 15px, 1.3, uppercase): section titles (h2) in deep blue; sub-section titles (h3) in secondary ink; tab labels; the match-plane label.
- **Body** (400, 15px, 1.55): running text, field values, results. Notes and tooltips at 14px/1.45.
- **Label** (700, 14px, uppercase): field labels, tile and stat labels.
- **Control** (700, 15px, 1, mixed case): buttons, status badge, search-mode segments, id cells, shard rows, score and page labels.

### Named Rules
**The Caps Are For Structure Rule.** Tabs, section titles and field labels are uppercase. Buttons, badges and chips stay in mixed case, because the click-flow test reads their innerText; do not uppercase them with text-transform.

**The Zero Tracking Rule.** Chakra Petch is set at letter-spacing 0 in every role, uppercase included; its chamfered forms already carry the width.

**The Fourteen Floor Rule.** No text below 14px, anywhere, including chart ticks and the log.

## Layout

A centred 1200px page (`--page`) with 24px gutters that grow with the viewport; everything aligns to the 24px cell. Spacing steps are 8, 12, 16, 24 and 48px; panels are separated by 24px and padded 24px (16px under 600px).

The Index tab is one ruled sheet of two columns (8fr and 4fr), the inverted-index panel leading on the left with throughput beneath it, indexing control and live settings on the right: panels butt together with -1px margins so neighbours share one 1px rule, and the inverted-index panel is transparent so the page grid shows through it. Under 600px the sheet collapses to one column in reading order: Inverted index, Indexing control, Throughput, Live settings, still sharing rules. Other tabs stack cards in a 24px-gap grid, with a two-column split where a pair belongs together.

Cell tables (tiles, stats, postings) draw only their outer top/left rule and each cell's right/bottom rule, so every seam is a single 1px line.

Breakpoints: at 1100px the Index sheet becomes one column and tiles go to six across; at 900px pairs stack and tiles go to three across; under 600px the panels are one column (short fields stay two across), tabs fill the width, and every control grows to 44px.

Token glyphs are sized by pitch (one cell plus its 1px seam), never by a free value. The pitch is the largest step at which the longest token fits one row: 12, 8 or 4px, and 8, 6 or 4px under 600px. Every pitch divides the 24px grid. One pitch serves the whole phrase, so no token looks heavier than another; tokens that do not fit side by side wrap. A letter advances 6 pitches (5 cells and 1 of space), tokens sit 48px apart, and each token column is a multiple of 24px tall. The block has no ground or grid of its own: `alignTokens()` in `app.js` shifts it onto the page grid, so every cell seam falls on a page grid line. At 1280px "prestige pan" is set at 12px, one token per row.

## Elevation & Depth

The system is flat. Depth comes from rules and fills: a 1px blue or ink rule outlines a panel, a solid blue fill marks the event, a wash marks state. Cards, tabs, buttons and inputs have no shadow.

### Shadow Vocabulary
- **Tooltip lift** (`box-shadow: 0 8px 24px rgba(0, 40, 120, .12)`): the info tooltip only, since it floats over content. Nothing else casts a shadow.

### Named Rules
**The Ruled Not Raised Rule.** A panel is separated by a 1px rule, never by a shadow or a grey gap. If two panels touch, they share the rule.

## Shapes

Every corner is square (0px). The repeated forms are the grid square and the diagonal. The square appears as the construction-grid cell, the 24px ink doc-id square, the 32px id cells in posting lists, and the 5 by 7 cell glyphs with 1px seams. The diagonal is the one directional mark, drawn as a `linear-gradient(to bottom right …)` stroke in an `::after` box, in two places only: a 3px blue stroke after the header wordmark (24px, 18px on phones) and a 2px currentColor stroke after the label of every primary button (14px). Dashed rules mean "empty or absent": the empty match plane, unassigned shard rows, and the suggestion chips.

## Components

### Buttons
Flat, square, ruled, set in the display face.
- **Shape:** square corners (0px), 1px rule, min height 40px (44px under 600px).
- **Default:** paper ground, ink rule and text; hover goes to surface.
- **Primary:** Crouwel blue ground and rule, white text, with a 14px diagonal stroke after the label; hover deepens to blue-ink.
- **Danger:** signal red ground, white text, for the confirm step only. **Danger outline:** red text and rule on paper, red-wash hover, for Reset index; it sits apart from the run controls (pushed right).
- **Disabled:** surface ground, light rule, grey text, not-allowed cursor. **Busy:** 70% opacity.
- **Focus:** 2px blue outline, 2px offset, on every focusable element.
- **Transition:** background, colour and rule over 300ms with the house ease.

### Tabs
A joined strip of square cells sharing 1px blue rules. Uppercase display labels in deep blue on paper; hover blue-wash; selected is solid blue with white text. Under 600px the four tabs split the width equally.

### Search mode segments and chips
- **Segments:** ink-ruled display-face buttons; the pressed one fills ink with white text.
- **Chips:** suggestion queries in Archivo 500 with a dashed secondary-ink rule; surface on hover.

### Cards / Containers
- **Corner Style:** square (0px).
- **Background:** paper; the inverted-index panel is transparent so the construction grid shows through.
- **Shadow Strategy:** none (see Elevation & Depth).
- **Border:** 1px Crouwel blue.
- **Internal Padding:** 24px (16px under 600px).

### Inputs / Fields
- **Style:** 1px ink rule, square, paper ground, 8px 12px padding, min height 40px, blue caret.
- **Hover:** rule turns blue. **Focus:** 2px blue outline.
- **Label:** uppercase display label stacked 6px above the field.
- **Error:** an inline error block below, red text on red wash with a red rule, announced as an alert.

### Status badge and health pill
Display-face labels with a 1px rule. Badge states: running and preparing in solid blue; completed green on green wash; paused amber on amber wash; error red on red wash; idle ink on paper. The health pill shows the cluster colour as a lowercase word on the matching wash.

### Tiles and stat grids
Ruled ink cell tables: uppercase mute label over a 32px display number. Three across by default, two across inside the 4-column indexing control.

### Progress bar
A 16px surface track whose edge is an ink outline, not a border, so the green fill reaches the full width at 100%. Width animates over 400ms.

### Inverted index (signature)
The phrase's tokens are drawn as 5 by 7 cell letters in ink on the page grid (see Layout for pitch); each filled cell scales in from 20% over 220ms, staggered 28ms per letter and 6ms per row. Under each token, its posting list is a row of joined 32px id cells; ids that are in the match turn solid blue. Below, the match plane: a full-width solid blue band with an uppercase label and the matching ids at 44px, wiping in left to right (450ms, after a 250ms pause). With no match yet, the plane is paper with a dashed rule. The term-to-ids table follows as ruled cells, query terms highlighted in blue wash.

### Shard rows
Display-face rows in a ruled stack: answering shards solid blue; primary shards green on green wash; replicas deep blue on blue wash; unassigned dashed on paper.

### Charts
Chart.js with a single blue series (2px line, square joins, no points; area fill at about 13% blue), grid-hairline gridlines, mute ticks at 14px in Chakra Petch, no legend. Animates 400ms except the live throughput chart, which updates without animation. Rating buckets are labelled by what they hold ("1.0–1.9" … "4.0–4.9", "5.0 only"). Time axes are in tenths of a second with a unit title. Each chart is followed by a visually hidden table with the same numbers.

### Info control
A 24px square trigger (on phones a 44px tap area that takes only the icon's space in the heading) holding an inline 16px SVG: a 1.5px square outline with an "i" built from two filled rects, in deep blue, ink on hover. It opens a paper tooltip ruled in blue, 280px wide, Archivo 14px. No icon fonts, no glyph characters.

### Results
Rows ruled with grid hairlines: product name in Archivo 600, id in mute display face, then brand · category · price · "rating N" in mute text, and the score in the display face on the right. Under 600px a row is three lines: name, details, then id and score.

### Motion
Ease is `cubic-bezier(.16, 1, .3, 1)` (fast out, long settle). New rows enter by sliding 8px down into place (350ms). A changed value flashes blue-ink on blue wash (600ms). Entrance animations that stagger use `animation-fill-mode: backwards` and nothing loops, so finished animations leave `document.getAnimations()` empty. Under reduced motion every transition and animation is off and the flash becomes a static blue-wash marker.

## Do's and Don'ts

### Do:
- **Do** keep the 24px construction grid visible behind every panel, and let the signature panel sit on it transparently.
- **Do** separate panels with 1px rules and let touching panels share one rule.
- **Do** use Crouwel blue only for structure and for the thing that just happened; use a solid blue fill for the event, a blue wash for state.
- **Do** set every key number in Chakra Petch 700 at 28px or larger, with tabular numerals.
- **Do** size token cells by a pitch that divides the 24px grid (12, 8 or 4px on desktop; 8, 6 or 4px on phones), one pitch per phrase.
- **Do** keep button, badge and chip labels in mixed case (the click-flow test reads innerText); uppercase only tabs, section titles and field labels.
- **Do** draw a progress track's edge with an outline so the fill spans 100%.
- **Do** use `animation-fill-mode: backwards` for staggered entrances and keep motion between 220 and 600ms on the house ease, with a reduced-motion end state.
- **Do** keep red for errors and destructive actions, and set destructive actions apart from the run controls.

### Don't:
- **Don't** round a corner. Every edge in this system is square.
- **Don't** shadow a card, button, tab or input; the tooltip is the only lifted element.
- **Don't** put panels on a grey ground or float them apart as cards.
- **Don't** use red for anything other than an error or a delete.
- **Don't** recolour the brief's green progress bar, green primaries or blue replicas.
- **Don't** set text below 14px.
- **Don't** add letter-spacing to Chakra Petch.
- **Don't** fetch fonts or scripts from another origin; the faces and Chart.js are vendored.
