# Sentinel design plan

Made with Anthropic's frontend-design skill (`.claude/skills/frontend-design`). Read before changing the look.

## Subject

AML compliance inside a bank. The people are analysts working an alert queue, officers deciding on regulatory
changes, auditors checking evidence, and data scientists governing models. Its real-world materials are
security-printed paper (cheques, banknotes, certificates), bank statements, case dossiers, redlined
regulations, rubber stamps and a hash chain. The look comes from those, not from a SaaS dashboard kit.

## Tokens

Colour, light (dark in brackets):

| Name | Hex | Role |
| --- | --- | --- |
| Security paper | `#EEF2EE` (`#0E1A1B`) | page; a cool green-grey, the tint of cheque stock, not cream |
| Ink | `#16252B` (`#DCE6E1`) | text and rules; blue-black printing ink, not neutral #111 |
| Intaglio | `#1E5B53` (`#6FB3A7`) | primary actions, selection, approved states; banknote engraving green |
| Guilloche | `#B6C6BF` (`#2C4040`) | structure: ledger rules, tracks, the seal's fine lines |
| Seal | `#A8232E` (`#E26872`) | breach, escalation, high likelihood, removal; used sparingly |
| Bond | `#F8FAF7` (`#132224`) | raised surfaces: the case file, inputs |

Type: Archivo variable, one family, set two ways.
- Headings: Archivo at width 125 (expanded), weight 600, slightly tight tracking, like the engraved lettering on a
  certificate. Sizes 28 / 20 / 15.
- Body and data: Archivo at width 100, weight 400/500, tabular figures for every number and ID. 14px base,
  1.5 line height. No monospace: IDs and hashes are set in the same face with tabular figures.
- No all-caps labels and no eyebrows. Section names are sentence-case expanded headings.

## Layout

```
┌───────────┬──────────────────────┬────────────────────────────────────────────┐
│ Sentinel  │ Queue (ledger)       │ Case file                                  │
│           │ 3  B. Chowdhury   ▮▮ │  ⟡ seal   Freya Weber          [stamp]     │
│ Queue  22 │ 4  F. Weber       ▮▮ │  (likelihood as guilloche rosette)         │
│ …         │ 5  K. Costa       ▮  │  Why it is here  1. … 2. … 3. …            │
│           │ ruled rows, no cards │  Statement   Date | Description | In | Out │
│ you       │                      │  Decision bar: note + Escalate / TP / FP   │
└───────────┴──────────────────────┴────────────────────────────────────────────┘
```

- Left aligned throughout. A narrow text navigation rail, a ruled ledger list, and one raised "bond" sheet for
  the open record. Lists are ruled rows, never stacks of cards.
- Rank and reason order are real sequences, so they get numbers. Nothing else does.
- Transactions read as a bank statement with separate In and Out columns.
- Proposals read as a redline: removed text struck through in Seal, added text underlined in Intaglio; the
  source quote is set as an exhibit.
- The audit chain is drawn as the last entries linked by their hashes, not just a badge.

## Principles

1. One memorable element: the guilloche seal. A rosette drawn from the case's likelihood (denser and redder as
   it rises) sits on the case file, and is the brand mark on sign-in. Nothing else is decorated.
2. One orchestrated motion, answering an action: deciding an item presses a stamp onto the case file
   ("True positive", "Escalated"). No entrance animations, no hover lifts. Respects reduced motion.
3. Status speaks in Seal and Intaglio only; everything else is Ink on Paper.
4. Radii follow hierarchy: sheets 10px, controls 6px, ledger rows none.
5. Plain words: "Mark false positive", not "Submit"; errors say what to do.

## Review against the brief

A first pass came out as "deep green sidebar, cards with soft shadows, mono IDs, Inter": the generic fintech
dashboard. Changed:
- Cards to ruled ledger rows and a single raised sheet, because analysts scan rows and the open case is one
  document.
- Monospace IDs to tabular Archivo, because mono for small data labels is a template tell.
- Inter to Archivo set expanded for headings, so the type carries the security-print character.
- Generic stat tiles on the auditor screen to a register with the hash chain shown, because the auditor's
  question is "can I trust this", not "what's the KPI".
- Middle-dot meta strings ("Network pattern · 23 Nov") to separate, labelled fields.
