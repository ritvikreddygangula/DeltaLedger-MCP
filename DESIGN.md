# DESIGN.md — materiality-engine showcase site

## Brief
- **Subject:** materiality-engine, a project by Ritvik Reddy Gangula. It reads two consecutive SEC 10-K filings, finds the changes that matter, has one model classify them and a second one audit them, and proves every quoted sentence is word-for-word in the filing. It also offers cited search over the filings via MCP.
- **Audience:** engineers and hiring managers reviewing a new-grad SWE/AI portfolio, in 30–90 seconds, often on a laptop beside a resume, sometimes on a phone.
- **Job:** in 3 seconds, "this person built a real AI system that checks its own work". In 60 seconds, try it live, and see the engineering (evals, costs, verification) behind it.
- **Assets:** none supplied. All content is the project's own real data: findings, filings, eval numbers, sample answers. Nothing is invented.
- **Constraints:** a static site on Vercel (root `frontend/`, no build step), backed by the Render API (free tier, cold start up to about 60 s). Must keep the live features: the findings explorer, Ask the filings (`sample_answers.json`), Check a quote (`/api/verify`), and the MCP connect instructions.
- **Stack:** static HTML + CSS + one vanilla JS file, with GSAP 3.12.5 (ScrollTrigger) and Lenis 1.1.13 pinned from jsDelivr. *Why:* the project already deploys as plain static files with no build, and Astro or Next would add a build pipeline and Vercel settings changes for a single-page showcase. Cross-document View Transitions give real page transitions without a router.

## Concepts (scores: Originality / Fit / Feasibility / Portability, lower portability is better)

| | A. **Redline** (material) | B. Materiality threshold (formal) | C. EDGAR wire (place/process) |
|---|---|---|---|
| Idea | The site is a blackline: the comparison document lawyers make between two drafts of a filing. Struck text in red, inserted text in blue, notes in the margin, a stamp when a quote is proven | Everything sits on a scale: findings drop onto a balance and tip it past the "material" line | The site is a live SEC filing feed ticking past like a wire service |
| Anchor | The product literally diffs two 10-Ks, and blacklining is how securities lawyers actually review them | "Materiality" is the legal test the tool applies | EDGAR is the real data source |
| Signature | Scrolling redlines a real J&J sentence: old figures strike out, new ones insert, then the "found word-for-word" stamp lands | A balance tips with scroll | Ticker tape of accession numbers |
| Screenshot | The half-redlined sentence with a red strike through "$12.1 billion" and "$27.8 billion" inserted in blue | A scale | A terminal |
| O/F/Fe/P | 4 / 5 / 4 / 2 | 3 / 4 / 3 / 3 | 2 / 3 / 4 / 4 |

**Pick A, Redline.** It is the product's own output, the most specific, and it survives to the footer (a struck wordmark), the inner page (each design decision as a margin note) and the 404 ("struck from the record"). Taken from C, for detail only: real accession numbers as citations.

## Concept card
```
Idea:        Every change in a 10-K, redlined, and every quote proven word for word.
Metaphor:    A lawyer's blackline comparison of two filings: strike, insert, margin note, stamp.
Signature:   Sticky hero. Scroll strikes the 2024 figures of real finding #256 (J&J net debt
             $12.1B → $27.8B) and inserts the 2025 ones, then a "found word-for-word" stamp lands
             with the citation. (Recipe: sticky stage + scroll-scrubbed timeline, motion.md.)
Emotion:     Precision with a pulse: a document being checked in front of you.
Motion verb: strike and insert. Things leave by a red line drawn through them and arrive by
             clipping in from the left like inserted text.
Screenshot:  The J&J sentence half-redlined, the red strike through "$12.1 billion", blue
             "$27.8 billion" inserted, the margin note on the right.
```

## System
- **Palette** (one committed light theme: filings are black on white paper)
  - ground `#ffffff` (paper)
  - ink `#121316`
  - muted `#5a5e66` (AA on white: 6.4:1)
  - line `#e5e5e2` (ruled hairlines)
  - strike `#d0222f` (redline deletion; also the focus ring)
  - insert `#1d4ed8` (redline insertion, links)
  - proof `#0b7a52` (verified stamp, used only for proof)
  - curtain `#121316` (the numbers band and the page transition)
- **Type**
  - Display/UI: **Geist** 500/600/700 (Google Fonts), a precise grotesk that matches a legal-tech tool.
  - Document voice: **Source Serif 4** 400/600 (Google Fonts) for filing text, quotes and the hero sentence, because EDGAR documents are set in a serif.
  - Mono: **Geist Mono**, only for real identifiers (accession numbers, finding ids, tool names, commands). Never decorative.
  - Scale (clamp): display 44–112 px, -0.035em, leading 0.95. H2 32–56 px, -0.025em. Document 20–34 px serif, leading 1.35. Body 17 px / 1.55. Meta 13 px.
- **Grid:** 12 columns, gutter clamp(16px, 2vw, 28px), max 1320 px. Text aligns to column 1, figures to column 7. A left margin rail (the "line numbers" of a blackline) holds section numbers on desktop.
- **Shape:** radius 2 px everywhere (paper), except the stamp, which is round.
- **Motion:** one ease `cubic-bezier(.65,0,.35,1)` (expo-ish in/out); small 0.35 s, medium 0.6 s, large 0.9 s; stagger 40 ms. Reveal = strike-in: a red hairline draws across, then the content clips in from the left and the line fades. Hover on primary targets = an insertion underline draws in blue from the left, and the arrow shifts right by 4 px. Buttons flood blue from the left.
- **Idle:** the insertion caret in the hero blinks and drifts toward the next change (driven by the same clock as the scrub). After the stamp lands it breathes very slightly (scale 1 → 1.015), only while on screen; off under reduced motion.

## Composition plan
```
[nav]  § materiality engine ............................... How it works  Live  Prove it  Connect  GitHub ↗

HERO (sticky, 230svh)
| 01 | Every change in a 10-K,          |                                     |
|    | redlined. Every quote, proven.   |  ┌ Johnson & Johnson · 10-K · Item 7 ┐ |
|    | short lede + 2 CTAs              |  │ As of December ~~29, 2024~~ 28,  │ |
|    |                                  |  │ 2025, the net debt position was  │ |
|    | scroll cue: "scroll to redline"  |  │ ~~$12.1~~ $27.8 billion …        │ |
|    |                                  |  └ margin note: AI reasoning ───────┘ |
|    |                                  |            (✓ stamp lands)           |

PIPELINE (full-width ruled timeline, strike line travels with scroll)
| 02 | Fetch → Align → Diff → Classify → Verify → Publish   each with a one-line real detail

LIVE INDEX (index list)
| 03 | AAPL  Apple ........ 16 findings · 4 high  →   (click opens redline cards inline)

PROVE IT (split workbench)
| 04 | Ask the filings (chips + cited answer)   |   Check a quote (form + result)

NUMBERS (ink field band, oversized numerals, 3×2)
| 05 | 94% precision · 94% recall · 236 findings · 169 verbatim · 50% hit@5 · $0 per visit

CONNECT (code left, tool list right)
| 06 | claude mcp add …   |  5 tools

FOOTER: giant "materiality engine" wordmark with the "§" struck and re-inserted; links; disclaimer
```
- **Inner page** `how-it-works.html`: the case study. Problem, architecture figure (HTML stations), eight design decisions as margin-noted paragraphs, eval tables, cost model.
- **404:** "This page was struck from the record." The requested path is shown struck, with "/" inserted after it.

## Genericness test (what changed)
- The default would be a dark "AI product" page with a gradient hero and three feature cards. Changed to a white paper document whose hero is the product's real output, animated.
- The default would have a mono eyebrow above every heading. Changed so section numbers sit in the margin rail like blackline line numbers, and mono is used only for real identifiers.
- The default would be fake dashboard screenshots. Changed so every figure is live API data or real committed data (finding #256, the eval reports).

## Decisions
- No loader: the hero text is the LCP and the sentence is HTML. The cold-starting API only affects the live index, which shows an honest "waking the free server" state.
- No WebGL: the concept is typographic. The motion budget goes to the redline scrub.
- Single light theme by choice (a filing is paper).

## QA record (pass 3, production files served locally)
- 0 audit FAILs. The remaining 20 WARNs are about the font format: the audit fetches Google Fonts with a non-browser agent and gets ttf, while Chrome gets woff2 (checked directly). The fonts are about 874 KB across 3 families; trimming weights is the next WPO win.
- 0 axe violations, skip link first, every focus stop visible, no overflow, 60 fps desktop and on the throttled phone, mobile LCP about 0.5 s.
- CLS 0.001 on home and 0.008 on the case page. The 404 measured 0.08 in the shoot, but 0.000 in a separate throttled fresh-browser run; left as an open note.
- Idle: the home hero breathes (pending insertions pulse, the caret blinks over the next edit, the landed stamp settles). The case page and the 404 are deliberately still at rest; their hovers and strike-in reveals carry the life.
- Score is a self-score (no separate critic agent was run in this session).
