# Writing a help page or workflow

Help pages are plain Markdown files shown in the app's **Help** page. The page you are reading is one. Nothing is built or compiled: edit a
file, reload the page.

## Add a page
1. Copy [`_template.md`](_template.md) to `docs/help/<id>.md` (lowercase, hyphens).
2. Add an entry to [`index.json`](index.json): `id` (the same as the file name), `title`, `path`, `group` (an existing group such as *Workflows* or *Reference*, or a new one), and a one-line `summary`.
3. Run `python3 -m unittest tests.test_help`. It fails if an entry points at a missing file or a `.md` file in this folder is not listed.

The README is always the first page. Any `.md` file in the repository can be listed in `index.json`; links between listed pages work, links to anything else show as plain text.

## What a workflow page should do
A workflow is a short, ordered recipe for one job an investigator actually does. Keep it to what the toolkit does today:
- **Start with the goal and what you need** (one or two lines).
- **Number the steps.** Name the page and the button (for example: *Connectors, Save config, Run now*).
- **Say what to check** at the end, and what *not* to conclude (for example: a name match is not an identity).
- **Use only synthetic examples.** No real names, case numbers or addresses from a private investigation.

## Supported Markdown
Headings, paragraphs, bold, italic, `code`, links, images from `docs/screenshots/`, bullet and numbered lists (nested by indent), tables, block quotes, rules and fenced code. Raw HTML is ignored. A `mermaid` code block shows as collapsible diagram source (it draws as a picture on GitHub).
