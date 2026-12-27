import pytest

from clipper_agent import db

from tests.platforms import Platform


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "test.db")
    yield c
    c.close()


@pytest.fixture
def platform():
    p = Platform()
    yield p
    p.close()


@pytest.fixture
def video(tmp_path):
    f = tmp_path / "video.mp4"
    f.write_bytes(bytes(range(256)) * 40)
    return f
