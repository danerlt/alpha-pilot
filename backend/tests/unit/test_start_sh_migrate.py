import os
import stat
import subprocess
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
START_SH = BACKEND_ROOT / "scripts" / "start.sh"


def _write_stub(bin_dir: Path, name: str, log_file: Path) -> None:
    stub = bin_dir / name
    stub.write_text(
        "#!/bin/bash\n"
        f'echo "{name} $*" >> "{log_file}"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)


def _run_start_sh(tmp_path: Path, extra_env: dict[str, str] | None = None) -> tuple[subprocess.CompletedProcess[str], Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log_file = tmp_path / "calls.log"
    _write_stub(bin_dir, "python", log_file)
    _write_stub(bin_dir, "uvicorn", log_file)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env.pop("SKIP_AUTO_MIGRATE", None)
    if extra_env:
        env.update(extra_env)

    result = subprocess.run(
        ["bash", str(START_SH)],
        cwd=BACKEND_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result, log_file


def test_start_sh_runs_migration_by_default(tmp_path):
    result, log_file = _run_start_sh(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    calls = log_file.read_text(encoding="utf-8")
    assert "python scripts/upgrade_db.py" in calls
    assert "uvicorn src.app:app" in calls
    assert "Running pending migrations..." in result.stdout


def test_start_sh_skips_migration_when_skip_auto_migrate_is_1(tmp_path):
    result, log_file = _run_start_sh(tmp_path, {"SKIP_AUTO_MIGRATE": "1"})

    assert result.returncode == 0, result.stdout + result.stderr
    calls = log_file.read_text(encoding="utf-8") if log_file.exists() else ""
    assert "python scripts/upgrade_db.py" not in calls
    assert "uvicorn src.app:app" in calls
    assert "SKIP_AUTO_MIGRATE=1, skipping automatic migrations..." in result.stdout


def test_start_sh_runs_migration_when_skip_auto_migrate_is_not_1(tmp_path):
    result, log_file = _run_start_sh(tmp_path, {"SKIP_AUTO_MIGRATE": "0"})

    assert result.returncode == 0, result.stdout + result.stderr
    calls = log_file.read_text(encoding="utf-8")
    assert "python scripts/upgrade_db.py" in calls
