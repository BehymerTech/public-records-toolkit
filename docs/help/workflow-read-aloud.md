# Read text aloud

**Goal:** listen to a record's description and AI narrative, an evidence summary, an AI write-up in Triage, a comment, a change the AI pass proposes or a help page instead of reading it. **You need:** read-aloud set up once on this machine (below). The voice is made on this machine, on the processor (no graphics card needed): no text is sent anywhere.

## Set it up (once)
Open **Collect > Connectors**, choose **Set up read-aloud on this machine** and press **Run once**. It installs the Kokoro voice engine in its own folder (about 60 MB) and fetches the voice model: *standard* (about 325 MB, the most natural) or *small* (about 92 MB). At the end it speaks one test sentence to prove it works. Running it again only checks the setup.

## Listen
1. Press the speaker button beside the text: under **Description** and **AI narrative** on a person, business or account; beside **Summary** on an evidence item; above **What the AI wrote** on a Triage task; beside each comment (it reads the comment, then any text read from its image); beside each change in **Changes by the AI pass** (what it would record, its confidence and the words in the evidence it rests on), with one more button beside the heading that reads every waiting change in turn; at the top of a help page.
2. A bar appears at the bottom of the page. The first words play within a couple of seconds (pointing at the button starts making them, so they are often ready by the time you press it); the rest is made while you listen, each part ready before the one playing ends.
3. In the bar: **pause** and resume, **skip** to the next part, **stop**, the **voice** (US and UK, female and male, and *Ship's computer* A, B and C: original science-fiction voices blended from the model's own voices, with an intercom sound and a short chirp before they speak) and the **speed**. Changing the voice or speed starts again from the part being read. Your choice is kept in this browser.
4. Press the speaker button again, or open another page, to stop.

## Check your work
- The text is read as written, with small changes so it sounds right: Markdown marks are dropped, a link is read by its words, *EV-0514* is read "evidence 514", dates like 2026-12-18 as "December 18, 2026", and amounts as dollars and cents. Names can be mispronounced; quote from the text, never from the audio.
- The audio is kept in the case folder (`runs/tts-cache`, up to 400 MB, least recently played first out), because the text is case material. It is not evidence and is not shared with a packet.
- If the speaker button is greyed out, hover over it: it says what is missing (usually the setup above).

## Related
- [Transcribe audio and video](workflow-transcribe.md): the other direction, speech to text.
