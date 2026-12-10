"""Phase 0 Task 1 tests: packaging dependencies and README accuracy."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_requirements_lists_requests() -> None:
    req_path = REPO_ROOT / "requirements.txt"
    lines = [
        line.strip().lower()
        for line in req_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert any(line.startswith("requests") for line in lines), (
        "requirements.txt must declare 'requests'"
    )


def test_readme_has_no_stale_claims() -> None:
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    lowered = readme_text.lower()
    assert "simulated" not in lowered, "README.md must not claim BrowserTool is simulated"
    assert "not wired" not in lowered, "README.md must not claim PySide6 GUI is not wired"
