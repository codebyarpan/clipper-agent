# Clipper agent

Turns finished livestreams into short vertical clips, posts them to your own accounts after you approve them, and shows how each account is doing on one page.

**Working now:** the clip queue, the schedule, the approval page, and posting to YouTube, Instagram and Facebook.
**Tried for real:** one private test upload to YouTube, on 27 December 2026. Instagram and Facebook have only been tested against stand-ins.
**Not built yet:** finding new clips, narration and view counts.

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

## Tests

```bash
uv run pytest -q
```
