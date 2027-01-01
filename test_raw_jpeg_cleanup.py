from pathlib import Path
from unittest.mock import call, patch

import pytest

import raw_jpeg_cleanup
from raw_jpeg_cleanup import (
    DEFAULT_RAW_EXTENSIONS,
    EXIT_SCAN_FAILED,
    EXIT_SKIPPED,
    EXIT_USAGE,
    Pair,
    find_pairs,
    main,
    normalize_extensions,
    raw_companion,
    trash_pairs,
)

RAW = normalize_extensions(DEFAULT_RAW_EXTENSIONS)
EXAMPLES = Path(__file__).parent / "examples" / "photos"


def touch(directory: Path, *names: str) -> None:
    for name in names:
        (directory / name).touch()


def jpegs(pairs: list[Pair]) -> list[str]:
    return [pair.jpeg.name for pair in pairs]


def test_jpeg_with_raw_companion_is_selected(tmp_path: Path) -> None:
    touch(tmp_path, "DSC00001.ARW", "DSC00001.JPG")
    pairs = find_pairs(tmp_path, RAW)
    assert pairs == [Pair(jpeg=tmp_path / "DSC00001.JPG", raw=tmp_path / "DSC00001.ARW")]


def test_jpeg_with_non_raw_twin_is_not_selected(tmp_path: Path) -> None:
    # Same stem, but the twin is not a RAW file.
    touch(tmp_path, "notes.txt", "notes.JPG", "scan.png", "scan.jpg", "a.jpg", "a.jpeg")
    assert find_pairs(tmp_path, RAW) == []


def test_non_raw_twin_next_to_a_raw_still_selects_the_jpeg(tmp_path: Path) -> None:
    touch(tmp_path, "DSC00001.txt", "DSC00001.JPG", "DSC00001.ARW")
    assert jpegs(find_pairs(tmp_path, RAW)) == ["DSC00001.JPG"]


def test_lonely_jpeg_is_not_selected(tmp_path: Path) -> None:
    touch(tmp_path, "DSC00003.JPG", "DSC00004.ARW")
    assert find_pairs(tmp_path, RAW) == []


def test_extension_case_is_ignored_and_stem_case_is_not(tmp_path: Path) -> None:
    touch(tmp_path, "a.arw", "a.jpeg", "B.Cr2", "B.Jpg", "c.ARW", "C.JPG")
    assert jpegs(find_pairs(tmp_path, RAW)) == ["B.Jpg", "a.jpeg"]


def test_first_raw_in_sort_order_is_the_companion(tmp_path: Path) -> None:
    touch(tmp_path, "a.dng", "a.ARW", "a.arw", "a.jpg")
    assert find_pairs(tmp_path, RAW) == [Pair(jpeg=tmp_path / "a.jpg", raw=tmp_path / "a.ARW")]


def test_raw_companion_chooses_the_first_exact_stem_on_each_recheck(tmp_path: Path) -> None:
    touch(tmp_path, "a.jpg", "a.dng", "a.ARW", "a.0.arw")
    jpeg = tmp_path / "a.jpg"
    assert raw_companion(jpeg, RAW) == tmp_path / "a.ARW"
    (tmp_path / "a.ARW").unlink()
    assert raw_companion(jpeg, RAW) == tmp_path / "a.dng"
    (tmp_path / "a.dng").unlink()
    assert raw_companion(jpeg, RAW) is None


def test_raw_companion_skips_unrelated_names_before_building_paths(tmp_path: Path) -> None:
    touch(tmp_path, "a.jpg", "a.arw", "ab.nef")
    with patch.object(raw_jpeg_cleanup, "Path", wraps=Path) as make_path:
        assert raw_companion(tmp_path / "a.jpg", RAW) == tmp_path / "a.arw"
    assert call(str(tmp_path / "ab.nef")) not in make_path.call_args_list


def test_raw_must_be_in_the_same_directory(tmp_path: Path) -> None:
    (tmp_path / "raw").mkdir()
    touch(tmp_path / "raw", "DSC00001.ARW")
    touch(tmp_path, "DSC00001.JPG")
    assert find_pairs(tmp_path, RAW) == []


def test_subdirectories_are_scanned(tmp_path: Path) -> None:
    nested = tmp_path / "2024" / "05"
    nested.mkdir(parents=True)
    touch(nested, "x.nef", "x.jpg")
    assert jpegs(find_pairs(tmp_path, RAW)) == ["x.jpg"]


def test_only_allowlisted_extensions_count(tmp_path: Path) -> None:
    touch(tmp_path, "a.arw", "a.jpg", "b.xyz", "b.jpg")
    assert jpegs(find_pairs(tmp_path, RAW)) == ["a.jpg"]
    assert jpegs(find_pairs(tmp_path, normalize_extensions(["xyz"]))) == ["b.jpg"]


def test_directories_and_symlinks_are_not_companions(tmp_path: Path) -> None:
    (tmp_path / "a.arw").mkdir()
    touch(tmp_path, "a.jpg", "b.jpg", "c.jpg", "original.arw")
    (tmp_path / "b.arw").symlink_to(tmp_path / "missing.arw")
    link = tmp_path / "c.arw"
    link.symlink_to(tmp_path / "original.arw")
    assert link.is_file()

    assert find_pairs(tmp_path, RAW) == []
    assert raw_companion(tmp_path / "c.jpg", RAW) is None


def test_normalize_extensions_rejects_empty_and_jpeg() -> None:
    assert normalize_extensions(["ARW", " .cr2 ", ""]) == frozenset({".arw", ".cr2"})
    with pytest.raises(ValueError):
        normalize_extensions([""])
    with pytest.raises(ValueError):
        normalize_extensions([".arw", "jpg"])


@pytest.mark.parametrize("invalid", [".", "..arw", "tar.gz", "arw nef", "arw\tnef", ".arw;.nef", "a/b", r"a\b"])
def test_normalize_extensions_rejects_malformed_entries(invalid: str) -> None:
    with pytest.raises(ValueError, match="invalid RAW extension"):
        normalize_extensions(["cr2", invalid])


def test_dry_run_is_the_default_and_changes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    touch(tmp_path, "a.arw", "a.jpg")
    with patch.object(raw_jpeg_cleanup.send2trash, "send2trash") as trash:
        assert main([str(tmp_path)]) == 0
    trash.assert_not_called()
    out, err = capsys.readouterr()
    assert out == str(tmp_path / "a.jpg") + "\n"
    assert "1 JPEG file(s) would be trashed" in err
    assert (tmp_path / "a.jpg").exists()


def test_trash_flag_trashes_only_paired_jpegs(tmp_path: Path) -> None:
    touch(tmp_path, "a.arw", "a.jpg", "notes.txt", "notes.jpg", "lonely.jpg")
    with patch.object(raw_jpeg_cleanup.send2trash, "send2trash") as trash:
        assert main([str(tmp_path), "--trash"]) == 0
    trash.assert_called_once_with(str(tmp_path / "a.jpg"))


def test_pair_is_revalidated_right_before_trashing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    touch(tmp_path, "a.arw", "a.jpg", "b.arw", "b.jpg")
    pairs = find_pairs(tmp_path, RAW)
    assert jpegs(pairs) == ["a.jpg", "b.jpg"]
    (tmp_path / "a.arw").unlink()
    with patch.object(raw_jpeg_cleanup.send2trash, "send2trash") as trash:
        assert trash_pairs(pairs, RAW) == (1, 1)
    trash.assert_called_once_with(str(tmp_path / "b.jpg"))
    assert "skip (no RAW companion any more)" in capsys.readouterr().err


def test_missing_jpeg_is_reported_and_skipped(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    touch(tmp_path, "a.arw", "a.jpg")
    pairs = find_pairs(tmp_path, RAW)
    jpeg = tmp_path / "a.jpg"
    jpeg.unlink()
    with patch.object(raw_jpeg_cleanup.send2trash, "send2trash") as trash:
        assert trash_pairs(pairs, RAW) == (0, 1)
    trash.assert_not_called()
    assert capsys.readouterr().err == f"skip (JPEG no longer exists): {jpeg}\n"


def test_trash_failure_is_reported_and_skipped(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    touch(tmp_path, "a.arw", "a.jpg")
    pairs = find_pairs(tmp_path, RAW)
    with patch.object(raw_jpeg_cleanup.send2trash, "send2trash", side_effect=OSError("no trash here")):
        assert trash_pairs(pairs, RAW) == (0, 1)
    assert "no trash here" in capsys.readouterr().err
    assert (tmp_path / "a.jpg").exists()


def test_trash_run_with_a_skipped_file_exits_nonzero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    touch(tmp_path, "a.arw", "a.jpg", "b.arw", "b.jpg")
    with patch.object(raw_jpeg_cleanup.send2trash, "send2trash", side_effect=[None, OSError("no trash here")]):
        assert main([str(tmp_path), "--trash"]) == EXIT_SKIPPED
    assert "trashed 1 JPEG file(s), skipped 1." in capsys.readouterr().err


@pytest.mark.parametrize("name", ["missing", "file", "file/child"])
def test_invalid_folder_is_a_usage_error(tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    touch(tmp_path, "file")
    folder = tmp_path / name
    assert main([str(folder)]) == EXIT_USAGE
    out, err = capsys.readouterr()
    assert out == ""
    assert err == f"not a directory: {folder}\n"


@pytest.mark.parametrize(
    "error, detail",
    [(PermissionError(13, "Permission denied"), "Permission denied"), (OSError("I/O error"), "I/O error")],
)
def test_folder_stat_error_fails_before_scanning(tmp_path, capsys, error, detail):
    with (
        patch.object(Path, "stat", side_effect=error),
        patch.object(raw_jpeg_cleanup, "find_pairs") as scan,
    ):
        result = main([str(tmp_path)])
    assert result == EXIT_SCAN_FAILED
    scan.assert_not_called()
    out, err = capsys.readouterr()
    assert out == ""
    assert err == f'cannot scan directory "{tmp_path}": {detail}; check directory access\n'


def test_invalid_raw_extensions_fail(tmp_path: Path) -> None:
    assert main([str(tmp_path), "--raw-extensions", "jpg"]) == EXIT_USAGE


def test_space_separated_raw_extensions_fail_before_scanning(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with patch.object(raw_jpeg_cleanup, "find_pairs") as scan:
        assert main([str(tmp_path), "--raw-extensions", "arw nef"]) == EXIT_USAGE
    scan.assert_not_called()
    out, err = capsys.readouterr()
    assert out == ""
    assert "arw nef" in err
    assert "comma" in err


def test_example_folder(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(EXAMPLES)]) == 0
    out, _err = capsys.readouterr()
    selected = out.splitlines()
    assert selected == [
        str(EXAMPLES / "2024-05" / "DSC00010.JPG"),
        str(EXAMPLES / "DSC00001.JPG"),
        str(EXAMPLES / "DSC00002.jpeg"),
    ]


@pytest.mark.parametrize("trash_requested", [False, True])
def test_unreadable_subtree_fails_before_listing_or_trashing(tmp_path, capsys, monkeypatch, trash_requested):
    touch(tmp_path, "a.jpg", "a.arw")
    unreadable = tmp_path / "unreadable"
    unreadable.mkdir()
    touch(unreadable, "b.jpg", "b.arw")
    real_scandir = raw_jpeg_cleanup.os.scandir

    def scandir(path):
        if Path(path) == unreadable:
            raise PermissionError(13, "Permission denied", str(unreadable))
        return real_scandir(path)

    monkeypatch.setattr(raw_jpeg_cleanup.os, "scandir", scandir)
    with patch.object(raw_jpeg_cleanup.send2trash, "send2trash") as trash:
        assert main([str(tmp_path)] + (["--trash"] if trash_requested else [])) == 1
    trash.assert_not_called()
    out, err = capsys.readouterr()
    assert out == ""
    assert str(unreadable) in err
    assert "cannot scan directory" in err
    assert "would be trashed" not in err
    assert (tmp_path / "a.jpg").exists()


@pytest.mark.parametrize("trash_requested", [False, True])
def test_raw_directory_read_error_fails_scan(tmp_path, capsys, trash_requested):
    touch(tmp_path, "a.jpg", "a.arw")
    with (
        patch.object(raw_jpeg_cleanup.os, "walk", return_value=[(str(tmp_path), [], ["a.jpg", "a.arw"])]),
        patch.object(raw_jpeg_cleanup.os, "scandir", side_effect=PermissionError(13, "Permission denied", str(tmp_path))),
        patch.object(raw_jpeg_cleanup.send2trash, "send2trash") as trash,
    ):
        assert main([str(tmp_path)] + (["--trash"] if trash_requested else [])) == 1
    trash.assert_not_called()
    out, err = capsys.readouterr()
    assert out == ""
    assert str(tmp_path) in err
    assert "cannot scan directory" in err


def test_raw_directory_read_error_during_recheck_skips_jpeg(tmp_path, capsys):
    touch(tmp_path, "a.jpg", "a.arw")
    pairs = find_pairs(tmp_path, RAW)
    with (
        patch.object(raw_jpeg_cleanup.os, "scandir", side_effect=PermissionError(13, "Permission denied", str(tmp_path))),
        patch.object(raw_jpeg_cleanup.send2trash, "send2trash") as trash,
    ):
        assert trash_pairs(pairs, RAW) == (0, 1)
    trash.assert_not_called()
    err = capsys.readouterr().err
    assert str(tmp_path) in err
    assert "Permission denied" in err
    assert (tmp_path / "a.jpg").exists()
