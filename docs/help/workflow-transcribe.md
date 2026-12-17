# Transcribe audio and video

**Goal:** make a recording searchable (a board meeting, an interview, a voicemail, a video saved from a page) with every line stamped with its time in the recording. **You need:** speech to text set up once on this machine (below). Everything runs on this machine: no recording is sent anywhere, and no AI reads it.

## Set it up (once)
Open **Workflows > Connectors**, choose **Set up speech to text on this machine** and press **Run once**. It installs faster-whisper in its own folder (about 400 MB) and fetches the speech model (about 0.5 GB). It needs ffmpeg, which most systems have. Running it again only checks the setup.

## Three ways in
1. **Drop the file in the dropbox** (Workflows > Dropbox, up to 300 MB): MP3, M4A, WAV, OGG, OPUS, FLAC, MP4, MOV, WEBM, MKV. The text step transcribes it and the evidence step files it, type *recording*, with its SHA-256.
2. **From a link**: Workflows > Connectors, **Save a public video or audio recording from a link**, give the page address (a YouTube video, a meeting archive), and **Run once**. It downloads the recording (video up to 720p, or the sound only) and puts it in the dropbox with its page, title, channel and upload date; the dropbox transcribes and files it a few minutes later. Playlists, live streams that have not ended and login-only recordings are refused.
3. **Recordings already in evidence**: **Transcribe audio and video already in evidence** finds every recording in the case's evidence that has no transcript and adds one beside it (the recording is not changed; the chain of custody says what was added). Give evidence IDs to do only those. Schedule it daily to catch new ones.

## What a transcript looks like
A header says it is a machine transcript, which model made it and how long the recording is; then one line per passage: `[1:05:12] Motion by ...`, hours, minutes and seconds into the recording. The text is searchable in Search, and the board watch's saved searches can find names in it.

## Check your work
- A machine transcript mishears names and numbers. Open the recording at the time shown before quoting it.
- Speed: about ten times faster than the recording on a recent processor (a three-hour meeting in about twenty minutes).
- The transcript says who is speaking only when they say their name; speakers are not identified.

## Related
- [Watch a board's meetings for names](workflow-boardwatch.md)
- [Use the dropbox](workflow-dropbox.md)
