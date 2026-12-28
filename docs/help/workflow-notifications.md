# Get notifications, on the site and on your phone

**Goal:** hear about it when evidence is filed, when a task comes back from the AI pass, and when something needs fixing. **You need:** nothing for the bell on the site. For push to a phone or computer: the site's HTTPS address (below) and, on an iPhone or iPad, iOS 16.4 or later.

## On the site
1. The **bell** in the page header shows how many notifications you have not read. Press it for the list; press one to open the item.
2. There are three kinds: **Evidence filed** (with how many facts were matched and how many wait for review), **Back from the AI pass** (a task is ready for your review in Triage) and **Problems** (a dropped file could not be filed, the AI pass could not finish a task, or a saved login stopped working).
3. Read marks and choices are each account's own. Under **Settings > Notifications** choose, for each kind, *on the site and pushed*, *on the site only* or *off*; how often to push; and quiet hours.

## Give the site an HTTPS address (once, an administrator)
Browsers allow an installed app and push only over trusted HTTPS. Open **Settings > Site address**.

**A name on your own network (no domain needed).** Use the suggested name, which is this computer's name followed by `.local`: phones and computers on the same network find it without any setup. Tick **Serve the site over HTTPS**, keep *Made by the toolkit*, press **Save and apply**. Then follow *Trust it on each device* on that page once per device: the certificate is made on your machine, so the device must be told to trust it. Certbot and Let's Encrypt cannot certify such names, only names under a real domain.

A longer name such as `records.family.local` usually does not work on phones: names ending in `.local` are looked up device to device, in the one-part form only. If your router has its own DNS, a name ending in `.home.arpa` is the better choice.

**A real domain you own, with certbot.** The site can stay private: point the name at this machine's private address in your DNS, and use certbot's DNS method, which needs no open port. Certbot keeps its files for root only, so give the server a copy after each renewal with a deploy hook, for example `/etc/letsencrypt/renewal-hooks/deploy/toolkit.sh`:
```bash
#!/bin/sh
install -d -o YOUR_USER -m 700 /home/YOUR_USER/toolkit-cert
install -o YOUR_USER -m 600 "$RENEWED_LINEAGE/fullchain.pem" "$RENEWED_LINEAGE/privkey.pem" /home/YOUR_USER/toolkit-cert/
```
Then choose *Certificate files* and give the two paths. Renewed files are picked up within the hour.

## Turn on push
1. **iPhone or iPad:** open the HTTPS address in Safari, tap **Share**, then **Add to Home Screen**. Open the app from its icon (push does not work in a Safari tab) and sign in; the app keeps its own sign-in. **Android and computers:** open the HTTPS address; installing is optional.
2. In **Settings > Notifications** press **Turn on push on this device** and allow it when asked.
3. Press **Send a test**.

## Find words on a page, in the app
An app opened from the Home Screen has no *Find on Page* of its own, so the header has a button for it (a page with a magnifying glass); with a keyboard, press **Cmd+F**. Every match is marked. Go through them with the arrows, **Return** and **Shift+Return**, or **Cmd+G**; **Esc** closes it. Capitals and accents make no difference, and folded sections open when a match is inside.

It finds what the page has loaded: in a long list, that is the part on screen now (use the list's own search or the search at the top for the rest). It cannot look inside a PDF or an HTML report shown in a frame, and says so.

## Check your work
- The test arrives with the phone locked. If it does not, the device's row on that page shows what the push service answered.
- A push says only how many of what, never a name, a title or a file number, because it can show on a locked screen. It goes, encrypted, through the push service of the phone's or browser's maker (Apple, Google, Mozilla, Microsoft), which can see that a message was sent but not what it says. The server needs the internet to send it, and the phone to receive it. Opening the app still needs your own network.
- Signing out turns push off on that device. A disabled account gets nothing. For a lost phone, press **remove** beside it, and change the password.
- The app keeps no case records on the device. Without the server it only says that it cannot be reached.
- The first time this version runs, what is already in the case counts as known: only later events are announced.

- If a phone cannot connect, or shows a letter instead of the app's icon, `runs/https.log` in the case folder lists the icon requests and the connections that failed, with the reason.

## Related
- [Drop files in and get evidence](workflow-dropbox.md)
