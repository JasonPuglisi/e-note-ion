# Display Design System

Layout, color and wording for everything on the board: bundled integrations,
shared templates and personal content. The JSON format, schedule and priorities
are in [README.md](README.md).

Design for the **Note** (3 rows × 15 columns) first. The **Flagship** (6 rows ×
22 columns) is supported too, but every template has to work on the Note.

## Spirit

e-note-ion is a display with emotion: playful, warm, and a little bit musical. It
lives in people's kitchens, desks and walls. It should feel like a good friend
giving you a heads-up, not a system status page.

The board is small and the flaps are physical, so clarity wins over cleverness.
Aim for terse *and* warm.

**Every character should earn its place.** When in doubt, cut, but keep the
feeling.

## Character set

**Letters:** A–Z (uppercase only)

**Digits:** 0–9

**Punctuation:** `! @ # $ ( ) - + & = ; : ' " % , . / ?`

**Special:**

- `❤` or `°` (code 62): the same flap, which is a red heart on the Note and a
  degree sign on the Flagship. Either works in a format string.
- Color squares: `[R]` `[O]` `[Y]` `[G]` `[B]` `[V]` `[W]` `[K]`. See
  [Color](#color).

Accents, curly quotes and long dashes are converted to plain ones. Anything else,
such as a middle dot, arrow or emoji, is removed. See
[Text handling](README.md#text-handling).

## Layout

### Rows

```
Row 1        → header: what this is
Rows 2–3     → data (Note)
Rows 2–6     → data (Flagship)
```

- **Note:** one header and two data rows. If you want a third, trim the content
  instead.
- **Flagship:** up to five data rows. Use them for useful detail, and leave the
  rest blank. Blank space is better than filler.

### Header

- Start with a color square for the source or brand, then a short label.
- Keep it to one row. Never let it wrap.
- Name the mode or source, not both: `[V] NOW PLAYING`, not
  `[V] TRAKT NOW PLAYING`.
- Leave out the square when the source is obvious, such as a clock. Keep the
  header.

### Alignment

Left-align everything. Repeated spaces collapse and spaces at the ends are
removed, so you can't line up columns or pad rows with them.

If numbers need to line up, an integration can zero-pad them, as
[BART](contrib/bart.md) does with minutes.

## Color

A color square fills one tile. Give each one a meaning, and never use one as
decoration.

| Tag | Color | Meaning |
|-----|-------|---------|
| `[G]` | Green | Positive, active, on time, go |
| `[R]` | Red | Alert, error, cancelled, urgent |
| `[O]` | Orange | Caution, approaching, mild concern |
| `[Y]` | Yellow | Warning, delayed, secondary alert |
| `[B]` | Blue | Informational, calm status |
| `[V]` | Violet | Expressive, creative, entertainment |
| `[W]` | White | Neutral, de-emphasized, structural |
| `[K]` | Black | Avoid as a signal: it disappears on a black board. Fine as the background of a picture. |

- **There's no default header color.** Use the one that fits the brand or data. If
  none does, leave out the square.
- **When the color is the data,** such as a transit line or a status, it can break
  from this table. Document the mapping in the integration's `.md`.
- **One square per row** is almost always enough. Each takes a column: two leave
  13 for text on a Note.

## Wording

The board is ALL CAPS. Its voice is punchy, direct, and a little theatrical.

- **Playful, not precious.** Wordplay, rhythm and a sense of occasion are welcome,
  as long as the meaning is clear.
- **Warm, not clinical.** Write what a person might say: `NOW PLAYING`, not
  `PLAYBACK STATUS: ACTIVE`.
- **Terse, not cold.** Cut every word that isn't needed, but keep the personality.
  `GOOD MORNING` has zero wasted space.
- **A little musical.** When a show title, a time or a transition offers a light
  musical touch, take it. Don't force it.

### Abbreviations

Abbreviate when the meaning survives:

| Instead of | Use |
|---|---|
| `SEASON 1 EPISODE 3` | `S1E3` |
| `MONDAY` | `MON` (when space is tight) |
| `TOMORROW` | `TMR` (when space is tight) |
| `MINUTES` | `MIN` |

Drop a word rather than mangle it: `DPRT` for `DEPARTS` saves three characters and
isn't clear.

Drop `THE`, `A` or `AN` from the start of a title when it doesn't fit: `THE BEAR`
→ `BEAR`.

### Times, numbers and units

- **Times:** 24-hour and zero-padded, with no AM or PM: `08:30`, `14:30`, `00:00`.
- **Other numbers:** numerals with no leading zeroes: `3 TRAINS`, `S1E3`.
- **Units:** leave them out when they're obvious. Distances are `1.2MI` or
  `1.2KM`.
- **Temperatures:** `72F` or `72C` on the Note, where `°` shows as a heart. `72°`
  works on the Flagship.

### Punctuation

- No periods at the end.
- Use `/` between two pieces of data on a row: `S1E3 / MON 14:30`.
- Avoid commas and long dashes. Use `/` or `-`.

### Truncation

Choose what happens to text that's too long.
[Wrapping and truncation](README.md#wrapping-and-truncation) explains each mode.

| Mode | Use it for |
|---|---|
| `ellipsis` | Live text, such as show or station names. The usual choice for an integration. |
| `wrap_ellipsis` | Live text that should fill several rows, such as a message |
| `word` | Text you wrote by hand |
| `hard` | Output that already fits |

## Quick checklist

Before shipping a template or integration:

- [ ] Designed for the Note (3×15) first?
- [ ] Header row with a short label, and a color square if one fits the brand?
- [ ] Every color square means something?
- [ ] Warm and direct, not clinical or trying too hard?
- [ ] Leading `A`, `AN` or `THE` dropped from titles that don't fit?
- [ ] Times are 24-hour and zero-padded (`08:30`)?
- [ ] Other numbers have no leading zeroes (`S1E3`, not `S01E03`)?
- [ ] Only characters the board has?
- [ ] `truncation` is `ellipsis` or `wrap_ellipsis` for live text?
- [ ] Priority and timeout fit how urgent it is?
- [ ] The `.md` guide documents any color that comes from the data?
