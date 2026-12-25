# Design

Orb's look follows GrapheneOS's own apps (Camera, Auditor, PDF Viewer, App Store, Info), so
it sits naturally on a GrapheneOS phone. It borrows their style, not their identity: no
GrapheneOS logo, hexagon or wordmark, and Orb is not affiliated with GrapheneOS.

## Launcher icon

- The mark is a watch in teal (`#3dd9c1`) on a near-black tile
  (`#07090c`). A ring is broken at 12 and 6 o'clock, with two strap lugs and a crown.
- The geometry and the colours are those of the Orb brand. The tile makes the icon a sibling
  of Orb's other product icons.
- Android's themed icons use a separate monochrome drawable with the same glyph, since the
  system tints that layer a single colour.
- The store icon is the rounded tile with a `#43515b` rim and transparent corners.

![Icon in a round mask, a squircle mask, and as a themed icon](icon-preview.png)

`make_icon.py` generates every icon asset from one geometry: the launcher foreground and
background, the status-bar icon and the 512x512 store icon (plus `orb-icon.svg` and the
preview above). Edit the script, not the generated files, and run
`python3 design/make_icon.py`. `icon_candidates.py` and `render.sh` produced the directions
considered for the first icon (`candidates.png`), a black sphere that this mark replaces.

## Colour, type and theme (reference)

GrapheneOS publishes a short branding note
([GrapheneOS/branding-extra](https://github.com/GrapheneOS/branding-extra)):

- Generally based on Material Design 3.
- Source colour `#0053a3`, with a Material 3 theme generated from it.
- Roboto where possible, Noto as fallback; Bold preferred over Regular for headings.

The in-app theme uses these: `design/theme.py` generates the Material 3 colour roles from
`#0053a3`, and its output is used in the overlay's `Theme.kt`.

## Tools

`tools/vd2svg.py` converts an Android adaptive icon (VectorDrawable foreground plus a
background colour) to SVG for previews.
