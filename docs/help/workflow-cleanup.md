# Clean up entity data

**Goal:** fix typos, wrong types and bad facts without losing the trail. **You need:** the entity open on its page.

## Steps
1. Open the entity and choose **Edit this entity**. Change the name, description or type, then **Save changes**. A person's old name is kept as an alias.
2. In a fact table use **edit** to correct the value, note or date, or **delete** to remove it. Use **Add a fact by hand** for something a source missed.
3. If two entities are the same, do not rename one to match: select both on the Entities list and use **Join**.
4. To delete an entity, use **Delete…**. If anything still points at it, the dialog lists what, and **Delete** stays off until you tick **Force delete**:
   - Deleted with it: its connections (automatic ones too), findings, claims, photos and board bands, and the comments on them.
   - Kept, but no longer naming it: tasks and records requests, board notes, and facts on other entities.
   - Rules on the entity, its connections or its findings are turned off.
5. Open **Edit history** to see every change with its before and after values.

## Check your work
- A corrected or deleted fact will not return when its source is loaded again.
- After a forced delete, a copy of every deleted row is in the edit log in the case database. It cannot be put back from the page; photo files stay in the case folder.
- An entity made from a source file (a pay table, for example) comes back if that file is loaded again. Correct the row in the file too.
- Hand-added facts are labelled *manual*, so they can be told from source records.
- Social accounts: change the platform or handle in **Edit this entity**, not in the fact table, so the name stays in step.
