# Rickie 3D stills

The owner approved these 3D Rickie images on 2026-12-19 to replace the hand-drawn 2D SVGs.
This file sits in `static/`, so the app serves it publicly. Keep it free of personal details.
Canonical Rickie has **no bandana**. The bandana pictures in the reference folder are never used.

- **Source:** the approved reference folder (the default path is in `scripts/make_rickie3d_cutouts.py`)
  - `RICKIE_REFERENCE_by_Chip.webp` gives `main` and `face`.
  - `model-sheet-v2.1.png` gives the turnaround views and the six expressions.
  - "Rickie the Raccoon Gives a Thumbs-Up.png" is the same picture as the reference, so it is not cut a second time.
- **Made by:** `python3 scripts/make_rickie3d_cutouts.py`. It uses Pillow and numpy only and downloads nothing. It flood-fills the white or light-blue background to transparent, gives the edges a soft alpha, removes the background colour from those edges, and strips the floor shadow.
- **Sizes:** each still comes in `_lg` (512 px tall) and `_sm` (256 px tall). The model-sheet crops are smaller than 512 px and are never upscaled. Their `_lg` is their native size: about 340 px for the turnaround views and about 215 px for the expression busts. The expression busts use 128 px for `_sm`.
- **Bust edges:** the six expression busts and `face` come from tiles or crops that cut through the body, so their bottom edge is flat. In the round avatars, `object-fit: cover` and `object-position: 50% 100%` put that edge at the bottom of the circle. The `face` crop also cuts the raised arm on its right side, and the circle hides that cut too.

## Stills

| File stem | What it is |
|---|---|
| `rickie_main` | Full body: thumbs-up with the other arm open (main pose) |
| `rickie_face` | Head and shoulders of the main pose |
| `rickie_front` | Turnaround, front view (both arms open) |
| `rickie_side` | Turnaround, side view facing right |
| `rickie_side_left` | Turnaround, side view facing left (not used yet) |
| `rickie_back` | Turnaround, back view (not used yet) |
| `rickie_happy` | Expression bust: happy |
| `rickie_curious` | Expression bust: curious |
| `rickie_surprised` | Expression bust: surprised |
| `rickie_thinking` | Expression bust: thinking |
| `rickie_oops` | Expression bust: oops (not used yet) |
| `rickie_proud` | Expression bust: proud (eyes closed, content) |

## 2D to 3D mapping

| Old 2D asset | Where it was used | 3D still now |
|---|---|---|
| `rickie.svg` (neutral) | Dashboard avatars (today, journey, reaction, auth screen), coach, Memory Book, teasers, roamer neutral | `rickie_face_sm` for avatars. `rickie_main_sm` for the roamer |
| `rickie_walk_a.svg`, `rickie_walk_b.svg` | Roamer walk cycle (two frames) | `rickie_side_sm` for both frames, plus a CSS step bob (`data-pose="walk_*"`, turned off under `prefers-reduced-motion`). The roamer flips it with `scaleX(-1)` when he walks left |
| `rickie_hop.svg` | Roamer hop, kids "welcome back" | `rickie_main_sm` |
| `rickie_cheer.svg` | Roamer cheer, kids "move" | `rickie_main_sm` (thumbs-up) |
| `rickie_happy.svg` | Roamer happy beat, expression `happy`, kids hello, photo filters | `rickie_happy_lg` |
| `rickie_curious.svg` | Roamer watch and curious beats, expression `curious`, Photobomb filter | `rickie_curious_lg`. Top-corner photo overlays use `rickie_main_lg` instead, so no flat bust edge shows mid-photo |
| `rickie_proud.svg` | Roamer proud beat, expressions `proud` and `celebrating`, kids done, photo filters | `rickie_proud_lg` |
| `rickie_peek.svg` | Roamer peeking over an edge | `rickie_curious_lg` (a bust reads well peeking up) |
| `rickie_sit.svg` | Roamer sit, settled, suspended | `rickie_front_sm` |
| `rickie_stretch.svg` | Roamer stretch | `rickie_front_sm` (arms open) |
| `rickie_rest.svg` | Roamer doze | `rickie_proud_lg` (eyes closed) |
| `rickie_yawn.svg` | Roamer yawn | `rickie_surprised_lg` (open mouth) |
| `rickie_acorn.svg` | Roamer acorn find | `rickie_thinking_lg` |
| (placeholder) | Expression `thinking` | `rickie_thinking_lg`. It used to fall back to `rickie.svg` |

## Reverting

The 2D SVGs and `scripts/make_rickie_poses.py` are still in the repo. To go back to them, point the references in these files at the SVGs again:

- `static/rickie-roam.js` (POSES)
- `static/app.js` (RICKIE_EXPRESSION_SVG)
- `static/kids.js` (POSES)
- `static/index.html`
- `static/kids.html`
- `app.py` (photo filter overlays)

## Animation layers

`rickie_anim_body`, `rickie_anim_upper` and `rickie_anim_fore` are the `main` pose cut into three same-size layers (471 x 512): the body, the upper arm, and the forearm with the open hand. `static/rickie-anim.js` stacks them and moves them with CSS transforms for the wave and the celebration, and draws the eyelids in SVG for the blink. They are made by `python3 scripts/make_rickie_anim_layers.py`, which prints the pivots and eye positions that `RIG` in `rickie-anim.js` copies. The demo page is `static/rickie-anim-demo.html`.
