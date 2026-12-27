import json

import pytest

from clipper_agent import accounts, clips, importer


@pytest.fixture
def set_id(conn):
    return accounts.add_set(conn, "A", ["a"], {"instagram": "a"}, "Campaign")


@pytest.fixture
def job(tmp_path):
    d = tmp_path / "twitchvod-1"
    (d / "clips").mkdir(parents=True)
    made = []
    for n, (start, end) in enumerate([(10, 40), (100, 145)], 1):
        f = d / "clips" / f"{n:02d}_x_clip.mp4"
        f.write_bytes(f"video {n}".encode())
        made.append({"clip": n, "file": str(f), "start": start, "end": end, "duration": end - start,
                     "hook_title": f"Hook {n} 😭", "text": f"words {n}"})
    (d / "clips.json").write_text(json.dumps(made))
    return d


def test_imports_title_caption_and_times(conn, set_id, job):
    (job / "clips" / "captions.txt").write_text(
        '01_x_clip.mp4  (source 0:10 – 0:40)\n"No way" 😭 #tag\n\n02_x_clip.mp4\nHook: Ignored\nCaption: Second one #tag\n')
    assert importer.import_job(conn, job, set_id) == (2, [])
    one, two = clips.waiting(conn)
    assert (one["title"], one["caption"], one["start_s"], one["end_s"]) == ("Hook 1 😭", '"No way" 😭 #tag', 10, 40)
    assert (one["source"], one["transcript"]) == ("twitchvod-1", "words 1")
    assert two["caption"] == "Second one #tag"


def test_reads_the_markdown_captions_too(conn, set_id, job):
    (job / "clips" / "CAPTIONS.md").write_text(
        "# Captions\n\nEach caption: paste as-is.\n\n## 01 — Hook one\nFirst line\n\n#tag #two\n\n## 02 — Hook two\nSecond\n")
    importer.import_job(conn, job, set_id)
    assert [c["caption"] for c in clips.waiting(conn)] == ["First line\n\n#tag #two", "Second"]


def test_no_captions_file_leaves_them_empty(conn, set_id, job):
    importer.import_job(conn, job, set_id)
    assert [c["caption"] for c in clips.waiting(conn)] == ["", ""]


def test_importing_again_adds_nothing(conn, set_id, job):
    importer.import_job(conn, job, set_id)
    added, skipped = importer.import_job(conn, job, set_id)
    assert added == 0 and len(skipped) == 2
    assert len(clips.waiting(conn)) == 2


def test_missing_video_is_skipped_with_a_reason(conn, set_id, job):
    (job / "clips" / "01_x_clip.mp4").unlink()
    added, skipped = importer.import_job(conn, job, set_id)
    assert added == 1
    assert skipped == ["Hook 1 😭: the video file is missing"]
