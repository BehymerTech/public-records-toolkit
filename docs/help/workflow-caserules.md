# Set handling rules for sensitive records

**Goal:** write down, once, how particular records may be handled (a voter-file extract that never leaves the case, a court record that may be sealed, a lead that is only a rumor, a minor's name) and have the toolkit hold to it every time something is shared. **You need:** nothing beyond the case.

## The rules
- **Internal only**: the record never leaves the case. A share or packet that holds it is refused until it is taken out.
- **Reference only** (evidence items): the item may be cited but its files never leave. A share lists it, with its title, source, date and fingerprints, so the recipient can get the record from its source, and keeps the original in the case. Use it for a public record whose copy here holds something private (a capture that shows the signed-in account's chats, a document with a personal number).
- **Counsel first**: the record leaves only after you type who cleared it and when (for example "counsel cleared it on 2026-12-20"). The sign-off is logged on the rule and printed in the share's summary under *Cleared before sharing*.
- **Ask first**: the same, for records the decision-maker wants to be asked about first.
- **Rumor**: the record may leave, but it is labelled `[RUMOR: …]` wherever it appears.
- **Withhold words**: the words (a minor's name, say) become `[withheld]` in every summary that leaves the case, and an original file whose text holds them is held back.
- **Withhold a kind of fact**: facts of that field (for example `birth_date`) are left out of every share.
- **Ask first or counsel first on a kind of fact** (for example `home_address`): those facts stay in the case and are left out of every share, but the share preview offers each one with a box for the approval. When it is relevant (an address needed for service of process, say), type who approved it and why: those facts go, and the approval is logged on the rule and printed in the summary. The share is never refused for it.

A rule is about one record: a person or organization (it covers their facts), an evidence item, a connection, a finding or a data table; or about words, or a kind of fact. A rule on a connection shows on the pages of both people it joins.

## Steps
1. Open the record (a person, an evidence item) and use **add a case rule** under its title; or open **Release > Case rules** and use **Add a rule**, where connections, terms and fact fields can be chosen too.
2. Give a short label ("possibly sealed", "voter-file extract") and say why and who decided. The label shows on the record's page.
3. When you build a share, the preview lists anything a rule stops or that needs a sign-off. Type the sign-off beside each one and build the preview again.
4. To find a rule, type in **Find** at the top of the Case rules page: a name, an EV id, words from the label or the reason, or who made it. Every word must match. Narrow by kind with **Rule**, and tick **show rules that are turned off** to search those too.
5. To change a rule, choose **edit** beside it. You can change its kind (for example from internal only to reference only on an evidence item; the list offers only the kinds that fit), its label and reason, and for a rule on words or a kind of fact, the words or the field. **Save** checks it the same way as adding a rule, and the change goes in its History. A rule stays on the same record: to put it on another one, turn it off and add a new rule.
6. To lift a rule, **turn off** it on the Case rules page. Its history (made, changed, turned off, every sign-off) stays.

## Check your work
- The rules are part of the case, not the toolkit: nothing about your case is written into the program.
- A withheld word is matched as a whole word, case ignored. A name spelled another way needs its own rule.
- Withholding a word cannot edit a PDF: that is why an original holding it stays behind. Share an extract you made by hand if it must go.
- The AI pass is given every active rule with each task, and never sees a withheld word: it reads `[withheld]` instead. Whatever the AI writes, it cannot record anything new about a person recorded as deceased, or store a withheld word.

## Related
- [Share findings with someone](workflow-share.md)
