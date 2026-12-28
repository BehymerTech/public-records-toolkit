# Transcribe audio and video

**Goal:** make a recording searchable (a board meeting, an interview, a voicemail, a video saved from a page) with every line stamped with its time in the recording. **You need:** speech to text set up once on this machine (below). Everything runs on this machine: no recording is sent anywhere, and no AI reads it.

## Set it up (once)
Open **Collect > Connectors**, choose **Set up speech to text on this machine** and press **Run once**. It installs faster-whisper in its own folder (about 400 MB) and fetches the speech model (about 0.5 GB). It needs ffmpeg, which most systems have. Running it again only checks the setup.

## Three ways in
1. **Drop the file in the dropbox** (Collect > Dropbox, up to 300 MB): MP3, M4A, WAV, OGG, OPUS, FLAC, MP4, MOV, WEBM, MKV. The text step transcribes it and the evidence step files it, type *recording*, with its SHA-256. A file pulled from a Nextcloud folder (see [Pull files from a Nextcloud folder](workflow-nextcloud.md)) goes the same way.
2. **From a link**: paste a YouTube or Vimeo video's address into any **Web capture** box (Collect, or a person, business or social account, which also ties the recording to that record) and capture it. For any other site, or to keep the sound only: Collect > Connectors, **Save a public video or audio recording from a link**, give the page address (a meeting archive, for example), and **Run once**. It downloads the recording (video up to 720p, or the sound only) and puts it in the dropbox with its page, title, channel and upload date; the dropbox transcribes and files it a few minutes later. Playlists, live streams that have not ended and login-only recordings are refused.
3. **Recordings already in evidence**: **Transcribe audio and video already in evidence** finds every recording in the case's evidence that has no transcript and adds one beside it (the recording is not changed; the chain of custody says what was added). Give evidence IDs to do only those. Schedule it daily to catch new ones.

## How a recording is titled
The item is titled with what it is, when it was made and how long it is, for example *Audio recording, March 11, 2026, 7:28 a.m. (32:52): Voice 260311_072805*. The start time comes from the file name when the phone or recorder wrote one there (such as `260311_072805`), read as the device's own time; the summary also gives the time stored in the file itself and says whether the two agree with the length. With no time in the name, the file's stored time is given as when the file was written (on many phones, when the recording stopped). A *(2)* or *_2_* left by a copied file is dropped from the title. A recording saved from a link keeps the page's own title.

## Play the recording
Open the evidence item (Evidence, then the item): the recording plays at the top of its page, with a seek bar, so you can jump to any point. Video plays in the page too. Seeking works on long recordings because the toolkit sends only the part being played. Under the player, **Transcript** opens the words line by line. Press a line's time to play from there (it starts three seconds early); the line being spoken is highlighted as it plays. The file's *text* button opens the same thing.

If the browser cannot play a format (some MOV or FLAC files), the page says so and offers a download.

## Link to a moment
- **Copy a link**: point at a line of the transcript (on a phone, tap it) and press *copy link*. The link opens the item with the player at that time. It works for anyone who can sign in to the site.
- **Cite a time in words**: write the evidence number and the time anywhere the site shows text (a finding, a comment, a task, a document), and it becomes a link: `EV-0001 at 1:05:12`. When an item holds several recordings, name the one you mean by part of its file name: `EV-0001 [part of the name] at 1:05:12`. The AI pass cites recordings this way. A time of day (*at 3:00 p.m.*) is left alone.
- **Find times or patterns on the page**: open the transcript, press the find button (magnifier over a page) in the header, then **.\*** to search by pattern (a regular expression). `1:4[0-9]:[0-9][0-9]` finds every line from 1:40:00 to 1:49:59. Letter case is ignored, and `^` and `$` mean the start and end of a line.
- **From Search**: a hit inside a transcript shows its time, and opens there.
- **No recording on file**, only a transcript: the page says so, and when the item's source is a YouTube video, the times open that video online at the same moment.

## What a transcript looks like
A header says it is a machine transcript, which model made it and how long the recording is; then one line per passage: `[1:05:12] Motion by ...`, hours, minutes and seconds into the recording. The text is searchable in Search, and the board watch's saved searches can find names in it.

## Check your work
- A machine transcript mishears names and numbers. Open the recording at the time shown before quoting it.
- Speed: about ten times faster than the recording on a recent processor (a three-hour meeting in about twenty minutes).
- The transcript says who is speaking only when they say their name; speakers are not identified.

## Related
- [Watch a board's meetings for names](workflow-boardwatch.md)
- [Use the dropbox](workflow-dropbox.md)
