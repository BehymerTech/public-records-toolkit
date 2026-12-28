# Start a case and collect your first records

**Goal:** go from an empty folder to numbered evidence, people and facts, each tied to its source. **You need:** the toolkit running ([Overview](../../README.md)).

## Steps
1. Create an empty folder for the case outside this repository (case data never belongs in it). Copy `examples/sample-case` first if you want to practise.
2. Run `python3 -m datastore.ingest <case folder>`, then start the app with `python3 -m ui.server --case <case folder>`.
3. On the **Dashboard**, press **Write it** under **Case synopsis** and say what the case is about, who its primary targets are and where it stops. The AI pass reads it with every batch of tasks, to decide what to look for; it never treats it as evidence, so facts still need a source. Keep it short and current.
4. Open **Connectors**. Pick a connector that matches your target (for example BoardDocs or Diligent Community for a school board), fill in the public site and dates, give the config a name, **Save config**.
5. Press **Run now**. A new evidence item (EV-NNNN) appears under **Evidence** with the original files, a hash of each, and the text.
6. Open **Entities** and **Board notes** to see what the run loaded. Every fact links back to its evidence item.
7. Put your own material in: reports (`config/documents.yaml`) and CSV spreadsheets (`config/tables.yaml`) in **Documents**, and notes as **Comments** on any record.

## Check your work
- Each fact you rely on cites an EV id. If it does not, find or capture the source first.
- A person created from a name only is a name, not an identity. See [Keep people straight](workflow-people.md).

## Related
- [Watch a public body on a schedule](workflow-monitor.md)
- [Coverage: what exists, what is open](../coverage.md)
