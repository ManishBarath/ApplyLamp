# Dashboard design

**Idea:** the agent works while you are away, so the dashboard is a place you come back to. Home is a lake. Every application is one
lantern in the sky, a reply makes it burn brighter, a rejection puts it out, and each finished task flies up from its card.

## Rules

- One thing at a time. What needs you is a deck of cards, quickest first. The whole list is one button away.
- Decoration must be data. The lanterns are the real applications, and pointing at one names it.
- Show the reason next to every decision, and the way to overrule it. Ask first only when something is sent or cannot be undone.
- Words come before scenery: lanterns and reflections fade wherever text sits, and other pages open on a solid sheet.
- Lantern orange means the main action, the current place or a score. Green and red mark stages only, with words.
- One typeface, Mona Sans, with wide headings. It is served from `ui/dist` (OFL, see `ui/licenses`).
- Day and night are two full palettes, chosen by the hour until you press the button.

## Movement

The scene moves slowly. A finished card flies up (550ms), a page rises (spring, 600ms), panels slide (450ms) and buttons press in.
Reduced motion shows a still picture. A slow machine gets fewer pixels, not fewer frames. Nothing is drawn while the tab is hidden.

## Code

React, Motion, Radix Dialog, cmdk and Sonner, built by Vite. `ui/src/scene.js` is plain WebGL 2, and the dashboard works without it.
`tests/test_dashboard.py` drives the main tasks in Chrome and checks every page on a 375px phone.
`scripts/demo.py --serve` opens the dashboard with fictional data.
