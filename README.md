# Clipper agent

Turns finished livestreams into short vertical clips, posts them to your own accounts after you approve them, and shows how each account is doing on one page.

**Working now:** finding moments in finished Twitch streams, the clip queue, the schedule, the approval page, and posting to YouTube, Instagram and Facebook.
**Tried for real:** one private test upload to YouTube, on 27 December 2026. Instagram and Facebook have only been tested against stand-ins. Finding moments was tried with a real stream's chat, speech and Claude, but fetching sound and previews straight from Twitch has not been tried yet.
**Not built yet:** turning an approved moment into a finished vertical clip, narration and view counts.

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
4. A small preview of each waits on the page for you. Approved ones wait for the editing stage.

Chat is read the way Twitch's own site does it, not through an official connection, so a change at Twitch can break it. The page says so if that happens.

## Tests

```bash
uv run pytest -q
```
