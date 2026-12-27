# Clipper agent

Turns finished livestreams into short vertical clips, posts them to your own accounts after you approve them, and shows how each account is doing on one page.

**Working now:** the clip queue, the posting schedule and the approval page.
**Not yet:** posting, finding new clips, narration and view counts. Nothing is sent to any platform.

See [the plan](docs/PLAN.md) for what comes next.

## Run it

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv run python -m clipper_agent page
```

Then open http://localhost:8420. It can only be opened on the same Mac.

Bring in clips that stream-clipper has already finished:

```bash
uv run python -m clipper_agent import ~/stream-clipper/jobs/JOB --set "Streamer name"
```

Your accounts, clips and choices are kept in `data/`, which never goes to GitHub.

## Tests

```bash
uv run pytest -q
```
