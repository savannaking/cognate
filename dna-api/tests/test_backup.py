"""The backup routes. What saving and restoring do is in test_backup_sql.py."""
import io

import pytest

from dna_api.backup import BackupError, NotReplaced


class FakeBackups:
    def __init__(self, sync):
        self.sync, self.got = sync, []

    def status(self):
        return {"saved_at": None, "here": {}, "replaced": None}

    def save(self):
        self.file = io.BytesIO(b"PK" * 1_000_000)
        return self.file

    def restore(self, file, replace):
        assert self.sync._thread is None, "fetching is paused"
        if not replace:
            raise NotReplaced()
        self.got.append(file.read())

    def check(self, file):
        raise BackupError("This isn't one.")


@pytest.fixture
def backups(client, monkeypatch):
    fake = FakeBackups(client.app.state.sync)
    for name in ("status", "save", "restore", "check"):
        monkeypatch.setattr(client.app.state.backups, name, getattr(fake, name))
    return fake


def test_the_file_is_a_download(client, backups):
    r = client.get("/backup/file")
    assert r.content == b"PK" * 1_000_000
    assert r.headers["content-disposition"].startswith('attachment; filename="cognate-backup-20')
    assert backups.file.closed


def test_replacing_has_to_be_asked_for(client, backups):
    r = client.post("/backup/restore", content=b"zip")
    assert r.status_code == 409 and not backups.got
    assert client.post("/backup/restore?replace=true", content=b"zip").status_code == 200
    assert backups.got == [b"zip"]


def test_a_refused_file_says_why(client, backups):
    r = client.post("/backup/check", content=b"zip")
    assert r.status_code == 400 and r.json()["detail"] == "This isn't one."


def test_fetching_goes_on_after_a_pause(client):
    sync = client.app.state.sync
    sync.start()
    with sync.paused():
        assert sync._thread is None
    assert sync._thread.is_alive()
    sync.stop()
