# UI conventions

What every page of the web UI uses, so they look and behave alike. The styles are in `ui/static/style.css`. Reuse these classes; if something is missing, add it there and describe it here in the same commit, instead of styling one page.

## The header
- Every item is one of two shapes: a **section link** (an 18 pixel icon and a word) or an **icon button** (`.hicon`, a 20 pixel icon). Both are 40 pixels high, in one weight and one colour. The page you are on is shown by its background and underline, never by bolder text, so nothing shifts.
- Left: the sections. Right: search, then find, notifications, help, settings and the account button, which holds the name, the theme and *Sign out*. A new item is an icon button on the right, or a section in `sections.json`.
- On a tablet every section shows its word without the icon; on a phone the sections, help, settings and account move into the menu. Never show some words and hide others.

## Titles
| Level | Markup | Size | Use |
|---|---|---|---|
| Page | the first `h2` in the page | 22 px | One per page. A page that is a tab is titled by its tab, automatically (*Tables*, not *Documents*). |
| Topic | `h2` | 17 px (16 in a card) | A part of the page. |
| Sub-topic | `h3` | 15 px | Inside a topic. |

Nothing under a title is bigger than it, and a topic does not repeat the page's title.

## Buttons
| Kind | Markup | Use |
|---|---|---|
| Main | `button.primary` | The one thing the form or card is for, when there is nothing to weigh against it: *Run now*, *Add finding*, *Search*. One per row. |
| Other | `button.secondary` | Everything else: Preview, Edit, Test, a Delete in a list (it asks first). |
| Goes ahead | `button.go` (green) | The yes in a decision: Save beside Cancel, Accept, Apply, Keep, Join. |
| Backs out | `button.stop` (amber) | The way out that changes nothing: Cancel, Keep editing. |
| Refuses or removes | `button.no` (red) | Reject, Dismiss, Not duplicates, and the Delete that really deletes. |
| Link that acts as a button | `a.button` (add `primary` for the main one) | Downloads and going to another page. |
| Small, inside text or a table row | `button.link` | "edit", "remove", "manage". |

- All but `link` share one box: 38 pixels high, the same padding, border and corners. Only colour and weight differ. Never set a button's height, padding or font on a page.
- Say what the button does with a verb: *Save*, *Run now*, *Save and apply*. Not *OK* or *Submit*. A button that opens a confirmation ends with "…".
- Give every button `type: "button"` unless it submits a form.
- Disable a button while its request runs, and enable it again if the request fails.

## Adding things
Anything that adds a record, a row, a person or a file carries the circled plus (+), so it can be found at a glance. The three pieces are in `ui/static/add.js`; never build an Add button by hand.

| Piece | Use |
|---|---|
| `addPanel("Add a finding or tip", form)` | The fold-out that holds a form for adding. It looks like a button; the plus turns into a cross while it is open. It sits above the list it adds to. |
| `addBtn("Add finding", "primary")` | The button that does the adding. `primary` in its own form, `secondary` (the default) beside fields, `link` inside a table row or text. |
| `entityPicker(api, { label, types, initial, create, onChange })` | Choosing a person, business, address or account. `create: true` also offers **Add a new entity**, for when the case does not hold it yet. |

- The words are always "Add" and what: *Add a rule* on the fold-out, *Add rule* on the button. Not *New*, *Create*, *Record* or a bare *+*.
- After adding, the form empties, the list shows the new item, and a message says it was added.
- Editing uses a button that says **Edit**, and **Save** and **Cancel** in the form. An empty value that can be set shows **Add**; one that is set shows **change**.

## Rows of buttons
- Buttons that belong together go in `h("div", { class: "btnrow" }, save, preview, cancel)`. The row spaces them, keeps them level, gives them the same least width and wraps on a phone. Do not put `" "` between them.
- Order: the main action (or the green one) first, then the others, then **Cancel** or the red one last.
- Controls mixed with fields (a select, a checkbox, a search box) go in `div.bulkbar`.

## Decisions and dialogs
The colours are a traffic light, like the confidence labels, and always mean the same: **green** goes ahead, **amber** backs out with nothing changed, **red** refuses or removes. They come from the theme (`--ok`, `--warn`, `--err`), so they suit all of them.

- Ask with `ask()` from `ui/static/ask.js`, never the browser's `confirm()`, `prompt()` or `alert()`, and never a button that changes its words to "Really delete?".
  - `await ask("Delete this tag?", { text: "It is removed from 4 entities.", ok: "Delete", tone: "no" })` gives true or false.
  - `await ask("Save this view", { ok: "Save", input: { label: "Name", required: true } })` gives the text, or null when cancelled. Use `type: "password"` for a password.
  - `await ask("Delete this entity?", { check: { label: "Force delete", hint: "Also deletes 2 findings." }, ok: "Delete", tone: "no" })` keeps the button off until the box is ticked. Use it only when the action reaches further than the question says, and let the hint list what goes and what stays.
- The title is the question. The text says what will be lost or kept. The button repeats the verb (*Delete*, *Restart*), never *Yes* or *OK*.
- Something that removes starts on **Cancel**, so Return cannot delete by accident. Esc always cancels.
- A decision always shows its colour with a word; colour alone never carries the meaning.

## Forms
- `label` above its field, tied with `for`. A checkbox sits inside its label: `h("label", { for: "x", class: "check" }, box, " Serve over HTTPS")`.
- Explanations go under the field in `p.small`.
- Long text uses `growable(textarea)`, and `richPaste` when it is Markdown. The text a person typed is never lost because a save failed.

## Messages
- Results appear beside what caused them, in `h("p", { class: "msg", role: "status" })`: add `ok` when it worked, `err` when it did not. Say what happened and what to do next.
- `p.notice` is for something the reader must know before acting.
- Deleting, and anything that cannot be undone, asks first and says what will be lost.

## Words
- The person who runs a case is **the investigator**, in the pages, the help, code comments, notes and what the AI pass writes. "Founder" is only for someone who founded an organization.

## Layout
- Filters go in `div.filters`; on a phone they fold behind one *Filters* button. Fields that are the page's work, not a filter, use `div.filters.nofold` or `div.optlist` (a list of tick boxes), so they stay in sight.
- Tiles that belong together are `div.tiles.even`: equal widths, in a grid.
- A record page has the trail (*Records › Entities*) above its title and no second "back" link.
- A page starts with `h2`; each topic is a `div.card`, with `gap` when it follows another.
- Colours come only from the theme tokens (`var(--accent)` and so on), never literal values: `tests/test_themes.py` checks their contrast.

## Phones
- Below 820 pixels wide, buttons are at least 44 pixels high and rows wrap. Fields use 16 pixel text, or an iPhone zooms in on them.
- Check a new page at 390 pixels wide as well as on a desktop.
- The find button in the header (`ui/static/find.js`) searches the text in `#page`, as words or as a pattern (regular expression). An installed app on a phone or tablet has no other find, so there it also answers Ctrl+F. Show text as text, not as a picture or in a frame, so it can be found.

## Findings
- Show a finding's status with `statusBadge(status)` from `pages/findings.js`, never a badge of your own: the seven statuses, their meaning and their colours are defined there once. A tip has a dashed outline, so what is only said never looks like what is shown.
- A page that lists records opens with one or two sentences saying what they are.

## Evidence citations and recordings
- Text that may name evidence goes through `evLinks(text)` (plain text) or `md(text)` (Markdown), so "EV-0001" and "EV-0001 at 1:05:12" become links everywhere. Never build those links by hand; for a known time use `momentHref()` from `moments.js`.
- A timed transcript is drawn by `transcript()` in `moments.js`: the time is the button, the words are text, and the current line is marked by a bar and a background, not colour alone.
