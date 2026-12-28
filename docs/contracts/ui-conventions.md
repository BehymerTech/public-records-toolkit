# UI conventions

What every page of the web UI uses, so they look and behave alike. The styles are in `ui/static/style.css`. Reuse these classes; if something is missing, add it there and describe it here in the same commit, instead of styling one page.

## Buttons
| Kind | Markup | Use |
|---|---|---|
| Main | `button.primary` | The one thing the form or card is for. One per row. |
| Other | `button.secondary` | Everything else: Preview, Cancel, Edit, Delete. |
| Link that acts as a button | `a.button` (add `primary` for the main one) | Downloads and going to another page. |
| Small, inside text or a table row | `button.link` | "edit", "remove", "manage". |

- All but `link` share one box: 38 pixels high, the same padding, border and corners. Only colour and weight differ. Never set a button's height, padding or font on a page.
- Say what the button does with a verb: *Save*, *Run now*, *Save and apply*. Not *OK* or *Submit*. A button that opens a confirmation ends with "…".
- Give every button `type: "button"` unless it submits a form.
- Disable a button while its request runs, and enable it again if the request fails.

## Rows of buttons
- Buttons that belong together go in `h("div", { class: "btnrow" }, save, preview, cancel)`. The row spaces them, keeps them level, gives them the same least width and wraps on a phone. Do not put `" "` between them.
- Order: the main action first, then the others, then **Cancel** or **Delete** last.
- Controls mixed with fields (a select, a checkbox, a search box) go in `div.bulkbar`.

## Forms
- `label` above its field, tied with `for`. A checkbox sits inside its label: `h("label", { for: "x", class: "check" }, box, " Serve over HTTPS")`.
- Explanations go under the field in `p.small`.
- Long text uses `growable(textarea)`, and `richPaste` when it is Markdown. The text a person typed is never lost because a save failed.

## Messages
- Results appear beside what caused them, in `h("p", { class: "msg", role: "status" })`: add `ok` when it worked, `err` when it did not. Say what happened and what to do next.
- `p.notice` is for something the reader must know before acting.
- Deleting, and anything that cannot be undone, asks first and says what will be lost.

## Layout
- A page starts with `h2`; each topic is a `div.card`, with `gap` when it follows another.
- Colours come only from the theme tokens (`var(--accent)` and so on), never literal values: `tests/test_themes.py` checks their contrast.

## Phones
- Below 820 pixels wide, buttons are at least 44 pixels high and rows wrap. Fields use 16 pixel text, or an iPhone zooms in on them.
- Check a new page at 390 pixels wide as well as on a desktop.
