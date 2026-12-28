import pytest

from joblens import exporting
from joblens.filtering import SearchProfile


@pytest.fixture
def empty_result(monkeypatch):
    result = {"dataset": "demo", "counts": {"match": 0, "mismatch": 0, "unknown": 0}, "jobs": []}
    monkeypatch.setattr(exporting, "search_jobs", lambda *a, **k: result)
    return result


def test_existing_destination_is_unchanged_without_force(tmp_path, empty_result):
    path = tmp_path / "jobs.csv"
    path.write_text("original", encoding="utf-8")
    with pytest.raises(FileExistsError):
        exporting.export_csv("local", dataset="demo", profile=SearchProfile(), output=path)
    assert path.read_text(encoding="utf-8") == "original"
    assert list(tmp_path.iterdir()) == [path]
    exporting.export_csv(
        "local", dataset="demo", profile=SearchProfile(), output=path, overwrite=True
    )
    assert path.read_text(encoding="utf-8").startswith('"job_id"')


def test_formatter_failure_does_not_replace_destination(tmp_path, monkeypatch, empty_result):
    path = tmp_path / "jobs.csv"
    path.write_text("original", encoding="utf-8")

    def broken(result, stream):
        stream.write("partial")
        raise ValueError("Invalid row")

    monkeypatch.setattr(exporting, "write_csv", broken)
    with pytest.raises(ValueError):
        exporting.export_csv(
            "local", dataset="demo", profile=SearchProfile(), output=path, overwrite=True
        )
    assert path.read_text(encoding="utf-8") == "original"
    assert list(tmp_path.iterdir()) == [path]


def test_symlink_is_not_followed_or_overwritten_implicitly(tmp_path, empty_result):
    target = tmp_path / "original.txt"
    target.write_text("original", encoding="utf-8")
    path = tmp_path / "jobs.csv"
    path.symlink_to(target)
    with pytest.raises(FileExistsError):
        exporting.export_csv("local", dataset="demo", profile=SearchProfile(), output=path)
    assert path.is_symlink() and target.read_text(encoding="utf-8") == "original"
