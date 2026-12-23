---
name: diagram-design
description: Load at the start of any task whose deliverable is a diagram or a page that draws one, in HTML, SVG or Mermaid, like a network, zone, flow or architecture diagram. Gives the house visual conventions for edges, shared lines, labels, regions, chips, badges and icons, the layout method, an optional gallery of layout alternatives for the user to choose from, and the render checks that keep boxes apart at every window width.
compatibility: 'Designed for Claude Code. Recommended model: Opus.'
argument-hint: '[path/to/page.html]'
---

# Diagram design

These rules come from the user's reviews of earlier diagrams. Apply all of them to a new diagram, and check each one before you report the diagram as done.

## Content

- Keep the diagram sparse. Exact values (ports, addresses, SSIDs, versions) go in a table beside it, and the diagram links each box to its row by name. When the user says a diagram is busy, move details to the table first.
- Draw what is allowed. State once, in the legend, that anything without an edge is blocked. Draw a blocked flow only in a diagram that must show blocks, like Mermaid notes: red, with the word "blocked" in its label for readers who cannot tell colors apart.
- An edge joins exactly what its rule joins: a rule for a whole group ends on the group's box, an exception for one member ends on that member's box.
- Rules that are independent stand apart, each on its own edge. Stacked in one column, they read as a sequence of steps.
- Draw each mark where its thing physically happens. When the layout has no room for it, rearrange the layout rather than move the mark.
- For a network, take biology's communication pathways as the model, to draw it and to explain it: a zone is a cell with its membrane, a tunnel a channel through it, a filter a receptor that drops what does not fit, traffic a signal along its pathway. The analogy picks the drawing; the measured path decides what is drawn.

## Edges

- Each edge runs from a small circle at its source to an arrowhead at its target. Center the circle on the source box's border. The arrowhead's tip touches the target box's border.
- Color each edge by its verdict: green for allowed, grey and dashed for planned or off (dotted in Mermaid), red for blocked where blocks show. Never end an edge in a cross.
- An arrowhead touches the straight part of a border, never a rounded corner. Keep it at least the corner radius plus half the arrowhead's height from the box's top and bottom, or the arrow looks like it floats.
- When an edge crosses one border to reach a box inside it, leave at least 8 pixels between the arrowhead's base and the crossed border.
- Arrows that belong together sit level: an arrow out of a region lines up with the arrow into it from the other side.
- A line from outside a container enters its target level, by the side that faces it, when that side is free: a drop onto the target's top costs the container its height. The container's own way out then sits above that line.
- Members of a container that reach each other on any port take two-way arrows, an arrowhead at each end and no circle. Neighbours link in the gap between them, at mid-height. A pair further apart takes a track over the row, its ports beside the lines already on that side. A member whose only links stay inside the container sits between the others, so its links cross no line.

## Shared lines and tracks

- The rules that leave one source toward the same group share one line that curves off to each target, on the side its traffic comes from. Mark no branch with a dot: dots are for moving traffic. Round every turn of a line. Draw the line in pieces between branches: a piece that carries planned rules only is dashed, and the stretch beside a branch's curve carries only the rules that run on past it.
- Hover a source: its whole shared line stays lit. Hover a target: only its own path stays lit, up to its curve and no further, in the style of its rule, so a planned rule's path is dashed up to its source. A redraw keeps the hover state.
- Hover a container, like a zone, or its section elsewhere in the diagram, anywhere between that section's lines: the container and the section take a ring in its color, and the rules of all its members and its own way out stay lit. A container with no rule toward the lit members fades, and so do the other containers' sections. A hovered member takes a ring too.
- A line's hover area is as wide as its arrowhead, along its whole length. A faded chip or line keeps a solid backing, so no border or line shows through it. A faded circle fades its color, not its opacity, so it stays a solid dot: a nearly clear circle reads as a gap in its box's border. When its box keeps its full color, like a lit member or a device that never fades, a faded circle hides. Its faded line then runs on to the border. A pale dot on a lit border reads as a cut in it.
- On hover, dots run along each lit line in its traffic's direction, each with a trail that fades behind it, so a paused screenshot shows the direction. A dot comes out from under its line's circle, goes under the chips and in under the arrowhead. At each filter's chip, a dot bursts now and then, in the color of a block: traffic the filter drops. Move the dots by script, frame by frame: headless Chromium draws SMIL dots inside a masked group at their first frame, so no check can see them.
- A line that a container wraps, like traffic inside a tunnel, passes under the container's walls. A line that crosses a boundary on its own, like a tailnet channel into a zone, is solid inside and cuts through each border it crosses.
- A table that lists the diagram's members or containers follows its highlights both ways: hover a row or a cell, and the diagram lights its member or container; hover the diagram, and the rows of the lit members take their tint while the others fade.
- Route edges orthogonally, in a channel between groups. Give each shared line a track: first minimize the verticals that cross another line, then the number of tracks.
- Order the members of a row the same way: try each order, up to 5 members, and keep the one whose lines cross least, then the one with the fewest tracks. A tie keeps the order of the source file.
- Two lines whose spans do not overlap, with at least 10 pixels between them, share one track, so their horizontal parts align. Size the channel from its track count.
- Spread the ports along a box side, ordered by where the other end of each line is.

## Labels

- Put each label beside its branch, near the arrowhead first, then along the branch, then along the shared line. A rule with a line of its own may also take a spot by its circle.
- When no spot is clean, a label breaks onto two lines, at its first colon or comma or at the space nearest its middle, or steps 12 or 24 pixels further out to clear a line beside its branch. Score a second line or a step below one crossing, so a clean spot always beats a crossing one.
- Score candidate spots, and take the one that touches the fewest lines, boxes and borders. A label never sits on a region's border, with a margin of 7 pixels.
- Give label text a halo in the page's background color (`paint-order: stroke`), so a line under it does not cut through the glyphs.

## Shapes and regions

- A box is something the reader owns or manages. Something outside, like the internet, is not a box: draw a borderless tint that starts clear at the border of the box the arrows leave, deepens toward the page's edge, and fades at both ends. The arrows end inside it, three quarters of the way across, and their captions span its whole width.
- A container, like a zone, holds its members as small boxes: a name line, then a detail line.
- A tunnel inside a link is a double-bordered tube inside the link's box. The edge that leaves the tunnel for its far end is a double line in the tube's color, since its traffic stays encrypted until there.
- A planned member gets a dashed grey border and subtle oblique stripes behind it, in the diagram and in the table row that lists it: a `repeating-linear-gradient` at 135 degrees, 5-pixel bands, the planned color at 14% over the background. The legend shows a striped swatch.
- Sections of one device that it keeps apart, like a gateway's zones, are split by solid lines in its border's color, from one border to the other, with no margin: they read as walls. A dotted line would read as a split that traffic crosses, and dashed lines mean planned.

## Text, chips, badges and icons

- A chip (pill) holds a token that recurs across rows or cards, like a network name or a verdict category. Free text stays plain, one note per line, without color.
- A filter that traffic passes on its way is a chip on the line: an icon and a word, in the color of whoever filters, on the page's background, so the line stops at its border and the break reads as the filtering. Chips sit in the order the traffic meets them, and each links to its filter's section. The card that describes a filter carries the same icon, in the same color, so one kind of filter at two levels reads as one, like DNS filtering at the gateway and at the VPN provider.
- A container's name, like a zone, takes a square-cornered tag tinted like its box, and a member's name keeps a round pill. A click on either shows its box in the diagram.
- A bulleted list inside a box has its bullets on the left edge of the box's heading: draw the bullets with `::before`, with `list-style: none` and no list padding.
- A command in a Mermaid label of a Sphinx page goes in `<code class='literal'>`, the class of inline code, since a Mermaid label takes no backticks. Join the words of a command with `#nbsp;`, so its chip never wraps.
- A badge that numbers an open item is a circle, not a pill: in a grid cell, set `justify-self: start` so the cell does not stretch it. Use `font-variant-numeric: tabular-nums`, so the digit sits in the middle.
- Icons carry facts: an SSID, a port, PoE, a tunnel, a WAN, a DNS block. A clock marks a date to renew by, like a key or a certificate that expires. An hourglass marks a time limit, like a voucher's length. Every icon has an entry in the legend. Draw a country's flag as an inline SVG with an `aria-label`, never as an emoji.
- Define every color as a token on `:root`, with a dark set, and check both themes.

## Links

- A name elsewhere on the page that also has a box in the diagram, like a network's pill in a card, scrolls to that box on a click and lights it, until the next click or Escape. A hover there would light things out of sight.
- A name of a managed object, like an SSID, a network or a VPN client, links to its settings page in the device's UI, in a new tab, with a dotted underline. Read the routes from the UI's own scripts before you link: never guess a URL. Link to the list page when the edit panel opens through query parameters you cannot test.
- A link that leaves the page ends with an arrow-out-of-a-box icon, drawn by `a[href^="http"]::after` as a mask in `currentColor`. The link keeps its words and its icon on one line (`white-space: nowrap`), so the icon never wraps alone.
- A numbered badge is a link to its open item. The item takes a tint while it is the `:target`, and has a `scroll-margin` that brings it to mid-screen. A chip in the diagram links to the card or the table that explains its filter, which comes to mid-screen the same way, outlined while it is the `:target`.

## Layout

- Lay out by rows or lanes: one container per row, its members placed by script. Put a member over the mean of the members it has rules with, and put members with no rule at the row's end.
- Boxes never overlap, at any window width. Choose the layout by measurement, never by a fixed breakpoint:
  1. Side by side, when every row leaves at least 20 pixels between its boxes.
  2. Else narrowed: each box breaks its detail line after its first colon or comma.
  3. Else stacked: one column, and each channel lists its rules in words.
- Ship the page in the stacked layout, and let the script switch it: without the script, the reader still gets every rule in words.
- Draw once, in the same task as the script loads, then again on `resize` and `document.fonts.ready`. A headless browser can skip `requestAnimationFrame`, so never make the first draw wait for it.
- On a Sphinx page with `mermaid_d3_zoom`, `sphinxcontrib-mermaid` fits every Mermaid SVG into a box 500 pixels high, so a tall layout shrinks its text: lay the diagram out wide and short. When Mermaid's 200-pixel default wraps a label, raise `flowchart.wrappingWidth` in the diagram's frontmatter.

## Optional phase: a gallery of layouts

Run this phase when the user asks for options, or calls a diagram busy. Offer it before the first draft when the content has many crossing flows. The user picks a layout by its number, and only then do you build the page with the rest of this skill.

1. Scope it. Draw only the part under redesign, and leave out a part the user called fine. Every variant draws the same content, at the same scale.
2. Build at least 20 variants, from the families below, as one local HTML page in the scratchpad. Use inline SVG, one card per variant. Each card shows:
   - a number (`V01` …) and a short name;
   - a tag for its family, and one for each constraint the real page needs, like "keeps one row per group";
   - a "Nodes:" line naming the placement method, and an "Edges:" line naming the routing method.
3. Make the cards live: hover a member to light its edges, as on the final page.
4. Open the page in an installed browser, never a hosted service. Ask for the number of the layout, with a recommendation and its reason in one line.

| Family          | Variants                                                                                                                                                                                           |
| :-------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Rows            | One row per group, members placed over their partners. Edges as tracks in the gap between rows, as curves, as one shared line per source (a confluent drawing), or as the rules written in the gap |
| List            | One row per member, edges as arcs beside the list; BioFabric, with members as lines and edges as vertical segments                                                                                 |
| Layered         | Graphviz `dot`, top to bottom with splines, or with orthogonal edges; ELK layered with ports; `dot` left to right                                                                                  |
| Linear          | Lifelines, one row per rule, like a sequence diagram; members on one axis, with arcs above for one direction and below for the other                                                               |
| Tabular         | Adjacency matrix: a filled cell is a rule, an empty one a block                                                                                                                                    |
| Bipartite       | Sources in a left column, targets in a right one                                                                                                                                                   |
| Small multiples | One panel per busy member, rules in from the left and out to the right                                                                                                                             |
| Force           | Graphviz `fdp` with groups as boxes; `neato` stress, with each group as a hull                                                                                                                     |
| Packing         | Graphviz `osage`; a `patchwork` treemap with arrows on top                                                                                                                                         |
| Radial          | A ring with group arcs; edges bundled through group centers; `twopi` around a hub; rings by trust; a hive plot; a chord diagram                                                                    |

What each method needs:

- Graphviz: render with `-Tjson`, and read the cluster `bb`, the node `pos`, the edge `pos` spline points and the label `lp` and `xlp`. Flip y, since Graphviz counts from the bottom. Write edges with `dir=none` so they end at the box borders, and draw the arrowheads yourself. Reverse an edge that points up, for the ranking, and fix the group order with invisible edges and `rank=same`. `concentrate=true` merges nothing on such graphs, so build shared lines by hand. A group too wide for one rank splits into two, through invisible edges.
- `neato`: hold each group together with invisible edges between all its members (`len=0.5`, `weight=12`), give the real edges `len=1.5`, then draw a hull around each group.
- ELK: run `elkjs` under Node (install it with a cooldown) and set `elk.hierarchyHandling` to `INCLUDE_CHILDREN`. A child's position is relative to its parent, so add the parent's.
- Text width, outside a browser: measure with Pillow and the system font at the browser's optical size. Use `ImageFont.truetype("/System/Library/Fonts/SFNS.ttf", size * 8)`, then `set_variation_by_axes([100, max(17, size), 400, weight])`, and divide the length by 8. That matches Chromium within about 2%. Without the optical size, SF Pro measures at its default size of 28, and text overflows its boxes.

The gallery is working material: leave it in the scratchpad, and keep only the chosen layout.

## Checks

Run `scripts/render_probe.py` on the page before you report it:

```bash
uv run --script scripts/render_probe.py {page.html} --boxes '.node' --out {scratch dir}
```

Run it with the sandbox off: Helium does not start inside the Bash sandbox. It renders the page in headless Helium, a Chromium build, at widths from 1200 to 1920 pixels, in light and dark themes, saves a screenshot of each, and prints the width of the layout, the layout mode, any pair of overlapping boxes, and any horizontal overflow. Then read the screenshots at the user's likely widths (1440, 1512, 1728) and in dark mode, and hover one member to check what lights up. The probe runs in a layout 8 pixels narrower than the window, and the screenshot shows the full width (Helium `0.23.4.1`). A narrow check runs no lower than 392 pixels: headless Helium lays a narrower window out at 392, so read the printed width before you report it.

A diagram low on a long page falls below the probe's screenshots, and a headless `--screenshot` ignores scrolling. Capture a copy of the page whose CSS hides the other sections, like `section#page > :not(#the-section) { display: none }`.

Open the page in an installed browser (`open -a Safari {page.html}`). Never publish it to a hosted service when the user keeps its canonical copy elsewhere.

To export a page as a PDF, print it with headless Helium at the width it was drawn for: `--print-to-pdf` with `--no-pdf-header-footer`, or the header prints the file's path, and an `@page` sized to that width with `print-color-adjust: exact`. Make the page tall enough for the diagram, and measure again when the diagram grows. Keep soft masks out of what prints, since PDF viewers draw them unevenly:

- Replace a CSS `mask-image` with plain gradients: Chromium exports a mask as a nested form that PDF viewers draw in tiles, with holes.
- Draw a line that passes under a shape in pieces, with a gap at the shape, never under an SVG `mask`: Quick Look's preview (macOS `27.2.1`) drops a masked line whole.
- Draw a fade on a line as stacked strokes of one opacity each, never as an SVG gradient with `stop-opacity`, which the same preview draws wrong. Stroke `k`, from 0 to `n - 1`, starts `k/n` of the way along with opacity `1/(n - k)`, so the stack ramps evenly.

`qlmanage -t` and a Core Graphics render drew both of those lines correctly, so neither proves a PDF. Search the PDF's bytes for `/SMask` to count the soft masks left, and ask the user to check the PDF in Quick Look.
