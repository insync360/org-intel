# Showcase UI design

The web app built in M9 must match these screens. Live, clickable design (owner's canvas, page "Version 2"):
https://claude.ai/artifact/V3Ut4Pn5wem3zX2usfAxmh

| Screen | Picture | Source (layout, exact styles, copy) |
|---|---|---|
| Ask | `screens/ask.png` | `source/V2Ask.dc.html` |
| Knowledge | `screens/knowledge.png` | `source/V2Knowledge.dc.html` |
| Proof | `screens/proof.png` | `source/V2Proof.dc.html` |
| How it works | `screens/how-it-works.png` | `source/V2How.dc.html` |

The `.dc.html` files are design-canvas files: read them for structure, inline styles and copy. They are not app code. Rebuild them as React components.

## Tokens
| Token | Value | Use |
|---|---|---|
| page | `#000000` | background |
| surface | `#0D0D0D` | cards, tables, inputs |
| text | `#FFFFFF` | primary text, white buttons |
| text-muted | `#A3A3A3` | secondary text |
| rule | `#2E2E2E` | hairlines inside tables |
| lime | `#C6FF3D` | structure lines, outlines, active tab, citations, primary button (black text), route taken |
| lime-glow | `0 0 10px rgba(198,255,61,0.35)` | frame and route lines only |
| red | `#FF5C5C` | declined answers, superseded documents only |
| magenta | `#E05BE8` | fallback search only |
| graph edges | `#4DA3FF` defects · `#F2B33D` uses · `#D04ED6` supplied by · `#3DDC84` under contract | knowledge graph only |

Type: IBM Plex Sans (300 headings, 400 body, 500/600 emphasis), IBM Plex Mono for document numbers and SQL only. Sentence case everywhere. No emoji.

Layout: one outer frame (1.5px lime, soft glow) with the A–F zone strip, a header bar with tabs, square corners throughout.

## Interactions that must work
- **Ask:** role switch (Quality engineer = internal, Procurement manager = confidential) changes the answer live; New chat clears the conversation and its memory; follow-ups show "Read with the conversation as: …"; each answer has Show route / Route shown; the route panel is drawn from the live trace events; "Show the query" reveals the SQL.
- **Route panel:** one continuous path with smooth S-curves (vertical tangents at every stop), lime for the route taken, grey hairline for routes not needed, red stop + magenta fallback + red end when declined. Calm: no animation.
- **Knowledge:** Document register / Knowledge graph tabs; register filters; upload shows the 7-stage intake line live; graph has Network and Path views, fibre-style curved edges coloured by relation, entity types differ by shape as well as colour, clicking an entity focuses its path.
- **Proof:** all numbers come from the latest eval run via the API, never hard-coded.
