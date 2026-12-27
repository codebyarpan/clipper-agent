# Queue, schedule and approval page: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finished clips go into a queue, get approved on a local page, and receive a posting time on each of their set's accounts, with no clip ever used twice on a platform.

**Architecture:** One SQLite file holds account sets, clips and posts. Small modules own one job each and take a connection plus an explicit `now`, so time is testable. The page is a local web server over the same functions. Nothing in this plan contacts a platform.

**Tech stack:** Python 3.12 standard library only (`sqlite3`, `zoneinfo`, `http.server`), pytest for tests, uv to run.

**Spec:** [docs/PLAN.md](../../PLAN.md), stages 1 and 2.

## Global constraints

- Platforms: `instagram`, `youtube`, `facebook`.
- At most 10 account sets. Switched on in steps: 3, then 6, then 10.
- A set can only be switched on with a campaign or written permission recorded.
- One clip a day per account.
- A clip is never posted twice on the same platform.
- A warning on one account pauses every account on that platform.
- A missed slot moves to the next free one and never bunches up.
- Clips are 3 to 90 seconds long.
- No passwords, no access keys and no personal data in the repo or logs.
- The page listens on 127.0.0.1 only and shows the SupoClip credit.
- Times are stored in UTC and shown in Asia/Kolkata.

## Files

| File | Owns |
|---|---|
| `clipper_agent/db.py` | Opening the database and its tables |
| `clipper_agent/accounts.py` | Account sets, switching on, pausing, warnings |
| `clipper_agent/checks.py` | Words that need a person to look |
| `clipper_agent/clips.py` | The clip queue, never-twice rule, approve and reject |
| `clipper_agent/schedule.py` | Posting times |
| `clipper_agent/importer.py` | Bringing in clips the old clipper finished |
| `clipper_agent/web.py` | The page |
| `clipper_agent/__main__.py` | `python -m clipper_agent page` and `import` |

## Review focus

1. The Mac sleeps through several slots: each late post gets its own later day, none share one. (Task 3)
2. Clocks change in New York: a post stays at the same New York time. (Task 3)
3. A clip's file is gone when it is due: the post is marked failed with the reason, and others still go. (Task 3)
4. A title contains quotes, `<` or emoji: it is shown as plain text and saved unchanged. (Task 5)
5. Approve is pressed twice, or in two tabs: one set of posts is made. (Task 2)

---

### Task 1: Account sets and pausing

**Files:** Create `pyproject.toml`, `clipper_agent/__init__.py`, `clipper_agent/db.py`, `clipper_agent/accounts.py`. Test `tests/test_accounts.py`, `tests/conftest.py`.

**Produces:**
- `db.connect(path: str | Path) -> sqlite3.Connection`
- `accounts.PLATFORMS: tuple[str, ...]`, `accounts.STEPS = (3, 6, 10)`, `accounts.NotAllowed(Exception)`
- `add_set(conn, name: str, sources: list[str], handles: dict[str, str], permission: str | None = None) -> int`
- `set_permission(conn, set_id: int, permission: str) -> None`
- `switch_on(conn, set_id: int) -> None`, `switch_off(conn, set_id: int) -> None`
- `allow_sets(conn, count: int) -> None`, `allowed_sets(conn) -> int`
- `pause_all(conn)`, `resume_all(conn)`, `is_paused(conn) -> bool`
- `report_warning(conn, account_id: int, text: str)`, `clear_warning(conn, platform: str)`, `paused_platforms(conn) -> dict[str, str]`
- `list_sets(conn) -> list[dict]`, each with `id, name, sources, permission, on, accounts`

**Tests, written and seen failing first:**
- [x] `test_set_keeps_its_sources_and_handles`
- [x] `test_cannot_switch_on_without_permission` raises `NotAllowed`
- [x] `test_fourth_set_waits_for_the_next_step`: three on, the fourth raises; after `allow_sets(conn, 6)` it works
- [x] `test_only_3_6_or_10_sets_can_be_allowed`
- [x] `test_no_more_than_10_sets`
- [x] `test_same_handle_cannot_be_in_two_sets`
- [x] `test_warning_pauses_that_platform_only`
- [x] `test_pause_survives_a_restart`: reopen the file, still paused
- [x] Implement, run `uv run pytest -q`, all pass, commit

### Task 2: Clip queue and the never-twice rule

**Files:** Create `clipper_agent/checks.py`, `clipper_agent/clips.py`. Test `tests/test_clips.py`.

**Produces:**
- `clips.NewClip(set_id, source, start, end, path, title, caption="", transcript="")`
- `clips.Duplicate(Exception)`, `clips.NotReady(Exception)`
- `clips.add(conn, clip: NewClip) -> int`
- `clips.approve(conn, clip_id, title=None, caption=None) -> None`
- `clips.reject(conn, clip_id, reason: str) -> None`
- `clips.waiting(conn) -> list[dict]`, `clips.get(conn, clip_id) -> dict` (with `flags: list[str]`)
- `checks.flags(text: str) -> list[str]`

**Tests, written and seen failing first:**
- [x] `test_same_file_is_refused_even_under_another_name`
- [x] `test_overlap_over_half_of_the_shorter_clip_is_refused`; exactly half is accepted
- [x] `test_same_times_in_another_stream_are_fine`
- [x] `test_rejected_clip_leaves_room_for_a_better_cut`
- [x] `test_length_must_be_3_to_90_seconds`
- [x] `test_approve_saves_the_edited_text`
- [x] `test_approving_twice_changes_nothing`
- [x] `test_rejecting_an_approved_clip_cancels_its_posts`, and it raises `NotReady` once anything was posted
- [x] `test_slurs_are_flagged_and_ordinary_words_are_not`
- [x] Implement, run all tests, commit

### Task 3: Schedule

**Files:** Create `clipper_agent/schedule.py`. Test `tests/test_schedule.py`.

**Consumes:** Tasks 1 and 2.

**Produces:**
- `BASE_TIME = 19:30` in `America/New_York`, `SPACING_MINUTES = 10` between sets, so ten sets run 7:30pm to 9:00pm and uploads happen one at a time
- `LEAD_MINUTES = 30`, `GRACE_MINUTES = 60`
- `plan(conn, now: datetime) -> int` posts created
- `roll_missed(conn, now) -> int` posts moved
- `due(conn, now) -> list[dict]`
- `upcoming(conn, now, days=7) -> list[dict]`
- `mark_posted(conn, post_id, remote_id)`, `mark_failed(conn, post_id, error)`

**Tests, written and seen failing first:**
- [x] `test_approved_clip_gets_one_time_on_each_platform`
- [x] `test_planning_twice_adds_nothing`
- [x] `test_one_clip_a_day_per_account`
- [x] `test_ten_sets_for_a_week_have_no_clashes_or_repeats`
- [x] `test_switched_off_sets_get_no_times`
- [x] `test_time_stays_the_same_in_new_york_when_clocks_change`
- [x] `test_missed_posts_each_move_to_their_own_day`
- [x] `test_nothing_is_due_while_paused`, and only the warned platform stops for a warning
- [x] `test_missing_file_fails_only_that_post`
- [x] Implement, run all tests, commit

### Task 4: Bring in finished clips

**Files:** Create `clipper_agent/importer.py`, `clipper_agent/__main__.py`. Test `tests/test_importer.py`.

**Produces:** `import_job(conn, job_dir: Path, set_id: int) -> tuple[int, list[str]]`, the number added and the reasons for any skipped. Reads `clips.json`, `info.json`, and captions from `clips/captions.txt` or `clips/CAPTIONS.md`.

**Tests, written and seen failing first:**
- [x] `test_imports_title_caption_and_times`, for both caption formats
- [x] `test_importing_again_adds_nothing`
- [x] `test_missing_video_is_skipped_with_a_reason`
- [x] Implement, run all tests, commit

### Task 5: The page

**Files:** Create `clipper_agent/web.py`. Modify `clipper_agent/__main__.py`. Test `tests/test_web.py`.

**Produces:** `make_server(db_path: Path, port: int = 8420, clock=...) -> ThreadingHTTPServer`

Shows clips to approve with video, editable title and caption, and flags; what needs the owner; the next 7 days; accounts; a pause button; a form to add an account set.

**Tests, written and seen failing first, over real HTTP:**
- [x] `test_title_with_html_is_shown_as_text`
- [x] `test_approve_button_schedules_the_clip`
- [x] `test_reject_keeps_the_reason`
- [x] `test_pause_button_stops_everything`
- [x] `test_action_without_the_page_key_is_refused`
- [x] `test_other_host_names_are_refused`
- [x] `test_video_supports_seeking`: a `Range` request returns 206
- [x] Implement, run all tests, open the page and use it, commit
