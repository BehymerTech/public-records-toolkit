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
Open the evidence item (Evidence, then the item): the recording plays at the top of its page, with a seek bar, so you can jump to a time from the transcript (the file's **text** button below shows it). Video plays in the page too. Seeking works on long recordings because the toolkit sends only the part being played. If the browser cannot play a format (some MOV or FLAC files), the page says so and offers a download.

## What a transcript looks like
A header says it is a machine transcript, which model made it and how long the recording is; then one line per passage: `[1:05:12] Motion by ...`, hours, minutes and seconds into the recording. The text is searchable in Search, and the board watch's saved searches can find names in it.

## Check your work
- A machine transcript mishears names and numbers. Open the recording at the time shown before quoting it.
- Speed: about ten times faster than the recording on a recent processor (a three-hour meeting in about twenty minutes).
- The transcript says who is speaking only when they say their name; speakers are not identified.

## Related
- [Watch a board's meetings for names](workflow-boardwatch.md)
- [Use the dropbox](workflow-dropbox.md)
