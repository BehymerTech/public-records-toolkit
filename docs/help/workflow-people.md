# Keep people straight

**Goal:** know which records are about the same person, without guessing. **You need:** people loaded from records.

## Steps
1. Open **Entities** and search a name. Same-name people stay separate until something firm says otherwise: a state ID, or a birth date.
2. Open a person. **Facts** are grouped by field, each with its evidence. A job title, role, employer or affiliation shows the span it was held (for example 2023-03 – 2026-05, or 2018-01 – present) when the evidence gives the dates. A title still held ends *present* and carries a **current** badge, and current titles are listed first, then the rest newest first. A date seen on one document only reads *as of* that date: it shows the title was held then, not that it ended; **edit** on a fact lets you set or correct the start and the end. A birth date (or year) is kept because it separates people with the same name.
3. If two entries are the same person (for example a spelling variant or a changed surname), use the join tool: pick the one to keep. Everything moves to it, and the other names are saved as **aliases**, so loading the old spelling again lands on the right person.
4. Joins are logged. **Merge history** lists them and each can be undone.
5. Add a **comment** on the person for anything you checked and why.

## Others at the same address
A person's or business's Facts tab lists **Others at the same address**: every other record in the case with an address at the same street address (a relative, a business registered at the home, a property whose tax bill is mailed there), and the people a voter or court record lists at that address (`co_resident` facts). Addresses are matched on house number, street and ZIP, written any way; units are not compared, so an apartment building gathers its tenants and the page says so. Record a home address as a `home_address` fact with its source.

A shared address is a lead, not a relationship. Home addresses stay in the case: a case rule (ask first, on the `home_address` field) leaves them out of every share unless you record the approval. See [case rules](workflow-caserules.md).

![Others at the same address on the synthetic sample case](../screenshots/same-address-light.png)

## Check your work
- Never join on a name alone. Write down what made you sure (a shared ID, an address, a document that names both).
- Two people with the same name and different birth years are two people.

## Related
- [From evidence to findings to claims](workflow-findings.md)
