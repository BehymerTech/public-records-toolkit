# Set up the AI pass, and test your model

**Goal:** know exactly what the AI is told, change it to suit the case, and be sure the model you use can do the job. **You need:** an administrator account, and a model that can be run as a command on the server.

The AI pass takes queued Triage tasks, sends them to a model with one long prompt, and stores the write-up and suggested changes for you to review. It has no other way to change the case.

## Read or change what it is told
1. Open **Collect > AI pass**. **Instructions** is the part you may change: how to work a task, how to treat names, how to write it up.
2. Press **Edit**, change the text and **Save**. The next pass uses it. **Earlier versions** keeps every version, and **Use the standard text** goes back.
3. If a toolkit update improves the standard text, the page says so and shows the new one. Your text stays in use until you change it.

What this case is about belongs in the **Case synopsis** on the Dashboard, not here. The format for suggested changes and for the reply is under **Always added by the toolkit**; it is fixed because the toolkit reads the reply by it. **The whole prompt, as it is sent** shows everything together, ready to copy into another tool.

## Use your own model
The standard command is `claude -p` with read-only tools. To use another, put one line in the case's `config/ai.yaml`:
```yaml
command: /usr/local/bin/my-model --some-option
```
The command must:
- read the prompt on standard input and print the reply on standard output, with exit code 0;
- answer with the JSON object the prompt asks for (a code fence around it is fine);
- accept a long prompt: a document's text and a record's facts are part of it.

A model served over a local address needs a small script that passes the prompt on and prints the answer. Being able to run commands is optional: the prompt offers read-only search commands for the case, and a model that cannot run them works from what each task carries.

The environment variable `PRT_AI_COMMAND`, where set, comes before the file. Prefer the file: the scheduled pass and the site then use the same model. The command cannot be changed from the site, because it is a program that runs on the server. Keep keys out of it: put them in a file only the server's account can read.

**Before you use a model run by someone else:** the prompt holds case text. Words withheld by a case rule are blanked, but names, facts and documents are sent.

## Test it
Press **Test the model**. It sends one invented document through the same command and reads the answer the way the AI pass does. While you are editing, it tests the text in the box, saved or not.

| Step | If it fails |
|---|---|
| The command runs | The program is missing, stopped with an error, or took over five minutes. The message shows what it said |
| The reply is the JSON object asked for | The model added other text or stopped early. Use a larger model, or its JSON mode |
| It answers the task it was given | It did not keep the task's id |
| The write-up is there and uses the document | It answered without reading the document, often because the prompt was cut short: raise the context size |
| It proposes a change with an exact quote | Only a note. Write-ups will work, but the model does not copy quotes exactly, so its suggested changes would be discarded |

On the server, `python3 tools/ai_sweep.py test <case>` does the same, and `python3 tools/ai_sweep.py prompt <case>` prints the prompt.

## Check your work
- Every step says **Works**. Then queue one real task in Triage and read the result before relying on it.
- Replies the toolkit could not use are kept in the case folder under `runs/ai-sweep-failed/`.

## Related
- [Start a case and collect your first records](workflow-first-case.md)
- [Get notifications](workflow-notifications.md)
