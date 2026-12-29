# Clipper agent

Turns finished livestreams into short vertical clips, posts them to your own accounts after you approve them, and shows how each account is doing on one page.

**Working now:** finding moments in finished Twitch streams, editing the ones you approve into vertical clips with captions and a short narration, the clip queue, the schedule, the approval page, posting to YouTube, Instagram and Facebook, daily view counts, warnings, and a list of links to submit to campaigns.
**Tried for real:** one private test upload to YouTube, on 27 December 2026. Instagram and Facebook have only been tested against stand-ins. Finding moments has run on one real 6.7 hour Twitch stream, which took 22 minutes and gave 7 suggestions. Editing has made 2 clips from full-quality Twitch video, and 11 trial clips from saved video. View counts have been read for real from that one private YouTube video.
**Not built yet:** letting a trusted account post without your approval.

See [the plan](docs/PLAN.md) for what comes next.

## Run it

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv run python -m clipper_agent page
```

Then open http://localhost:8420. It can only be opened on the same Mac.

To connect your accounts, follow [the setup guide](docs/SETUP.md). Nothing is posted until you sign in, send a test clip and turn on scheduled posting for that account.

Bring in clips that stream-clipper has already finished:

```bash
uv run python -m clipper_agent import ~/stream-clipper/jobs/JOB --set "Streamer name"
```

Your accounts, clips and choices are kept in `data/`, which never goes to GitHub. Access keys are kept in the Mac's Keychain.

## Find moments

This needs four more programs: `ffmpeg`, `yt-dlp`, `mlx_whisper` (Apple Silicon only) and [Claude Code](https://code.claude.com/docs), signed in.

```bash
brew install ffmpeg
```

```bash
uv tool install yt-dlp
```

```bash
uv tool install mlx-whisper
```

If they are kept somewhere unusual, put that folder in `CLIPPER_TOOLS`.

On the page, under Streams, add a Twitch channel and press Look now. A new channel starts with its latest finished stream. Sets that are switched on are then checked every half hour.

1. It reads the chat and marks where laughing or shock floods in.
2. It fetches the sound of those parts only, and turns speech into text on the Mac.
3. Claude reads them and suggests up to 10, best first. It runs with no tools, and uses your Claude plan's allowance.
4. A small preview of each waits on the page for you.

Chat is read the way Twitch's own site does it, not through an official connection, so a change at Twitch can break it. The page says so if that happens.

## Edit

This needs a version of `ffmpeg` that can draw captions, and [Kokoro](https://github.com/hexgrad/kokoro), a free voice that runs on the Mac.

```bash
brew install ffmpeg-full
```

Clipper never downloads the voice by itself. Fetch it once with this (the voice is about 310 MB, and its Python packages come on top):

```bash
echo '{"voice":"af_heart","folder":"/tmp","lines":["Ready."]}' | uv run --no-project --python 3.12 --with kokoro==0.9.4 --with "en_core_web_sm @ https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl" python clipper_agent/say.py
```

When you approve a moment on the page:

1. That part of the stream is fetched in full quality. The page says about how big it is.
2. Speech becomes timed captions. Slurs are covered in the captions, but not in the sound.
3. Claude looks at six frames and the words. It chooses the framing, the title, a line spoken before the moment and one after. It also lists anything you should worry about. If the boxes on screen move during the moment, it frames each part separately.
4. The clip is made and measured. A clip that is black, silent or the wrong shape never reaches you as finished. A picture that stands still, a word the campaign avoids or unsure framing is shown as a warning.
5. It waits under Finished clips to approve. **Change the video** lets you rewrite the title or narration, or show the whole picture, and make it again.

Narration only plays beside the moment, never over it. Each set has **Campaign rules** for required tags, longest clip, words to avoid and whether narration is allowed.

## Views, warnings and links

Once a day, while Clipper is running, it reads the views, likes and comments of every post from the last 90 days. **Check now** reads them again.

- **Warnings:** if a platform removes a post, a post disappears, or a public one turns private, every account on that platform is paused until you press **I fixed it**. A block in some countries, an age limit or a copyright match is shown, but pauses nothing.
- **Strikes:** no app like this one can read YouTube strikes or warning emails. If you get one, use **I got a warning or strike** under Accounts, which pauses that platform.
- **Low reach:** shown when an account's last 3 posts got under 30% of what is usual for it.
- **Links:** public posts wait under the campaign they went out for. Copy them, hand them in yourself, then press **I submitted these**.
- **Learning:** when Claude picks moments, it sees what you turned down and why. Once an account has 6 clips that are 3 days old, it also sees which did best and worst.

## Tests

```bash
uv run pytest -q
```
