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

## Colour, type and theme

Orb's source colour is teal `#0D8070`. `design/theme.py` generates all light and
dark Material 3 roles from it, without colour overrides from another project.
The output is in `overlay/util/src/commonMain/kotlin/theme/Theme.kt`.

Use materialyoucolor 3.0.4 and run `python3 design/theme.py --write` to update the
roles. `python3 tools/test_theme.py` checks every role and on-role text pair,
including surface containers, fixed colours, black mode and onboarding. Text
contrast must be at least 4.5 to 1. The icon is independent of the theme.

## Tools

`tools/vd2svg.py` converts an Android adaptive icon (VectorDrawable foreground plus a
background colour) to SVG for previews.
