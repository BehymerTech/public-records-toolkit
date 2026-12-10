# Sources and methods

How the records in a case were gathered, matched and weighed, and how to write that down for yours. Keep this honest: anyone who reads your findings will ask how you know.

The table at the bottom of this page is live. It counts what this case actually holds, so it is never out of date.

## What the toolkit records for every source
- **Where it came from.** Every evidence item has a source location, the date it was collected, and a tier (below). A connector run writes the evidence folder itself, with a SHA-256 of each file, so the original can be re-checked later.
- **What it says.** Facts are rows in the datastore, each citing the evidence item it came from. A fact with no source is a note, not a fact.
- **How it was tied to a person.** Each fact carries how it was matched (a state or other official ID, an exact name, an alias, a hand match).

## Tiers
Use the tier to say how much weight a source can bear, and keep it on the record:
- **T1** an official record from the body that holds it (a filed document, a court docket, an agency database).
- **T2** an official but secondary source (a directory, a published agenda, a news report of a record).
- **T3** self-reported or unofficial (a profile, a social account, a tip). Supports a lead; never settles a fact alone.

Where sources disagree, the official record wins, and the disagreement is written down rather than smoothed over.

## How people are matched (and not)
- A person is matched to an official record only when the evidence supports it: an ID printed in an official document, the body's own reporting, a middle name or initial, a birth date or year.
- Two people with the same name stay two entities until something shows they are one. Nothing is merged on a name guess. Birth dates are kept because they are what separates same-name people.
- When a match cannot be confirmed it is labelled probable or left unresolved, and nothing adverse is attributed to the person.
- Self-reported sources (a profile, a bio) can support an identity but never make one on their own.

## Ground rules to copy
- Do not bypass a CAPTCHA or an access control; a person runs any search that needs one.
- Keep out of anything shared: names of minors and victims, home addresses, phone numbers, passwords.
- An allegation without a conviction or an official finding is a lead, not a fact.
- Questions that only the body can answer go through a public records request, tracked on the Actions page.

## Write your own methods page
Add a Markdown file to your case at `docs/help/sources-and-methods.md` and list it in `docs/help/index.json` in the case folder with an id that starts with `case-` (for example `case-methods`). It then appears in Help under *This case*. Suggested headings: who or what the case is about, each source and what it is used for, how identity is matched, what counts as a finding, ground rules, and what you have not been able to check.

## This case, right now
<!-- the live table is added below by the Help page -->
