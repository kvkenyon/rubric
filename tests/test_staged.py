import subprocess
from pathlib import Path

from rubric.staged import select_staged_files


def test_staged_selection_is_sorted_deduplicated_and_ignores_deleted(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "z.py").write_text("pass\n", encoding="utf-8")

    def runner(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 0, b"z.py\0deleted.py\0a.py\0z.py\0", b"")

    selected = select_staged_files(tmp_path, runner=runner)
    assert [path.name for path in selected] == ["a.py", "z.py"]
