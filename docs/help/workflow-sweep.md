# Check a whole staff list against licensing records

**Goal:** for everyone on a list (a district's staff directory, the coaches on a board agenda, the nurses in a department), know who each person is in the state's educator records, what they currently hold, and whether the record shows public discipline, a credential under formal action, a school year worked with no valid credential, or no credential for their job. **You need:** the list as a CSV, or a saved staff-directory page that holds a table.

## Steps
1. Open **Workflows > Sweeps** and expand **New sweep**. Give it a short name and a title. To keep only some job titles, fill in *Only job titles matching* (for example `NURSE|THERAPIST`) and, if needed, *Except job titles matching* (for example `SUBSTITUTE`). Creating the sweep opens a Triage task, `SWEEP-<name>`, that tracks it.
2. On the sweep's page, choose **Add roster…** and pick the file. The first row must name the columns: *Last* and *First* (or one *Name* column, written `Last, First` or `First Last`), and optionally *Title* and *Location*. Other columns are kept with each person. Adding the same file again adds no one twice.
3. Choose **Run the check**. For each person it works out the state ID in this order, and records why:
   - a person already in the case with exactly that name and one state ID;
   - a state ID printed next to the name in the case's own evidence (board agendas often print it), used only when the state's record gives that ID to someone with the same surname, because agencies print wrong IDs;
   - the state's name search, when exactly one educator has that name.
   Several educators with the name: the person is marked **several possible** and the candidates are listed. No one: **no record**. It then files the profiles as evidence (only records the case does not already hold) and reads each person's record. Identifying takes about a second a person; looking up records about four seconds a person.
4. Read the results. Filter by *Identity*, *Record shows* and *Review*. Click a name to see why the person was identified, what their record shows, and their history.
5. Settle what the check could not: for **several possible**, pick the right candidate (**this one**), or type a state ID and say how you know (**Use this ID**). Mark someone **no record** or **leave out**. Your choice is kept; the check never changes it.
6. Record a review on each flagged person: *open*, *cleared*, *concern* or *historical*, with a note saying what you checked.
7. To watch the list, set **Re-check** to *weekly* or *monthly*. When a later check changes someone's flag, a sub-task opens under `SWEEP-<name>` in Triage listing who changed. The first check opens nothing: the sweep page is where the first results are read.

## Name variants and job-title rules
- **Name variants** (on the Sweeps page): lists misspell and reorder names. Add `Quillon-Ashdown, Quentin` → `Ashdown-Quillon, Quentin` and a roster row written the first way is added under the second, with the roster's spelling kept beside it.
- **Credential a job title needs:** pairs of patterns, for example job titles matching `SCHOOL NURSE` need a current credential matching `School Nurse|Nurse Registration`. A starting set for Ohio titles is filled in; change it to fit your state and district.

## Earlier results
**Import earlier results…** loads a sweep done some other way (a CSV with *name*, *title*, *location*, *match*, *state_id*, *review_status*, *review_note* columns). Matches with a state ID are kept; wording this page does not use is kept in the review note.

## Check your work
- A flag says what the public record shows. It is not a finding: read the record (the person's page links to the evidence) before writing anything.
- A name match is a lead until you have checked it: same-name educators exist, and the check only uses a match when it is the only one.
- **Export CSV** gives the current table for a spreadsheet; the database stays the source.

## Related
- [Keep people straight](workflow-people.md)
- [Watch a public body on a schedule](workflow-monitor.md)
