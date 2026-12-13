# Sentinel design plan

Sentinel uses the **Pulse design system** (`src/design-system/`). Read this file and the Pulse files before changing
the look. This replaces the earlier "security printing" direction (Archivo, intaglio green, rubber stamps).

## Where things live

| File | What it is |
| --- | --- |
| `src/design-system/tokens.css` | Pulse as shipped: colour tokens for both themes, type scale, radii, easing, base layer, utilities (`.eyebrow`, `.tabular`, `.glass`, `.grain`, `.spotlight`, `.text-living`, `.hairline-grid`, `.mask-*`) |
| `src/design-system/tailwind.css` | Pulse's Tailwind v4 bridge (`bg-surface`, `text-muted`, `text-h2`, the `dark:` variant on `data-theme`) |
| `src/design-system/theme.ts` | Typed port of Pulse `theme.js`: `readThemePref`, `setThemePref` (circular View-Transition reveal from the click), `onThemeChange` |
| `index.html` | Pulse anti-flash snippet, sets `data-theme` before first paint |
| `src/index.css` | Wires Pulse in: Geist / Geist Mono / Instrument Serif, and the shadcn names the coss components use, pointed at Pulse tokens |

Do not edit the Pulse files to change Sentinel. Override in `src/index.css`.

## How coss maps onto Pulse

The coss components keep their shadcn token names; `src/index.css` points them at Pulse:

- `background` → `--bg`, `card` → `--surface`, `popover` → `--elevated`, `input` → `--input-border`, `ring` → `--focus`
- `primary` → `--text` on `--bg` (Pulse's "primary" button inverts per theme)
- `destructive` / `success` / `warning` / `info` → Pulse status colours
- `muted-foreground` → Pulse `--muted`. Pulse owns `--muted` as a **text** colour, so the coss `bg-muted` fills were
  changed to `bg-bg-sunken`.
- Buttons follow the Pulse recipe: pill, 200ms ease-out, press scale 0.98. Variants: `default` (primary), `accent`
  (Pulse fill + glow, one per screen for the main action), `outline` (Pulse secondary), `ghost`, `destructive`.
- Badges and status marks are pills on the `-soft` fill with an icon.

## Rules for Sentinel screens

1. **Dark first.** Default theme is dark; light is its own art-directed theme. The sign-in brand panel is always a
   dark island (`data-theme="dark"`).
2. **One accent.** Pulse chartreuse marks the selected row, active nav, reason numbers, progress fills and the one
   main action per screen (Sign in, Approve change, Build new candidate). Never for long text; accent text uses
   `--pulse-text`.
3. **Status is never colour alone.** Decisions use `StatusMark` (icon + label). Weak pass rates add a warning icon.
   Risk at 80+ is shown as a number in `--negative`, next to the mark.
4. **Type.** Geist for interface, `font-display` for headlines and hero numbers with one serif italic word where it
   helps (`<em>`). Geist Mono for IDs, hashes, ranks, scores and `.eyebrow` section labels. `.tabular` on every column
   of numbers.
5. **Surfaces.** Lists sit on `bg-bg-sunken`; the open record is one `--surface` card with `--shadow-md` and
   `--radius-lg`. A soft glow sits behind each record's header.
6. **The mark.** The rosette (`Seal`) is kept as Sentinel's mark, drawn in `--pulse-line` (or `--negative` at 80+).
   It breathes only on sign-in.
7. **Motion.** `rise` when a decision lands, the theme reveal, and the `breathe` dot on the prototype chip. All
   flattened by `prefers-reduced-motion`.
8. **Charts.** `--series-1..3`, 2px lines, about 10% area wash, crosshair, one tooltip, and a "Show as table" view.
9. **Plain words.** "Mark false positive", not "Submit"; errors say what to do.
