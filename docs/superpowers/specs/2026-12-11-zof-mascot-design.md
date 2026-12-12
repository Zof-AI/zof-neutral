# Zof mascot in the Neutral web app

## Intent

Developers dislike cute UI that moves without meaning. The mascot stays restrained in the
product: it looks where you are working and blinks, nothing else.

## The choice

- **A, "the mark comes alive"**: Zof's two-bar mark with two eyes on the top bar. Used on the
  empty new-session screen, onboarding and auth cards, the import band and the desktop handoff.
- **A3 scanner**: later, as Zof's chat avatar (UI Task 2). Not in this change.
- **Lens character**: off-product only (site, decks).

## Geometry (viewBox 0 0 180 180)

- Top bar `18,35 162,35 162,82 55,82`; bottom bar `18,97 125,97 162,145 18,145`; `currentColor`
  (foreground token by default).
- Eye whites at (96,58) and (134,58), r=14, background token. Pupils at the same centres, r=7,
  `currentColor`. Pupils travel at most 6 units.

## Behaviour

- `ZofEyes`: pupils follow the pointer, and the text caret while typing in a field. The tracking
  is `useEyeTracking`, shared with Otto and parameterised by eye centres, max offset and pupil
  selector.
- Blink every 4 s (closed for 140 ms). No waving, hops or other motion.
- `ZofMarkIcon`: the static mark for decorative spots and the "working" indicator, which keeps
  the existing CSS blink.

## Reduced motion

Under `prefers-reduced-motion` there is no blink and the pupils stay centred, as Otto's did.

## What keeps Otto

`PoweredByZofNeutral` keeps Otto because it credits Zof Neutral, the upstream product. `OttoIcon`,
`OttoEyes` and the starfish asset stay for it; the favicon and apple-touch icon are unchanged.
