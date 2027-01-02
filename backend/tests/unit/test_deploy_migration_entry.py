import subprocess
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVER_COMPOSE_FILES = (
    REPO_ROOT / "docker" / "docker-compose.dev-server.yml",
    REPO_ROOT / "docker" / "docker-compose.test.yml",
    REPO_ROOT / "docker" / "docker-compose.prod.yml",
)
DEPLOY_COMMON = REPO_ROOT / "scripts" / "lib" / "deploy_common.sh"


def test_server_compose_backend_sets_skip_auto_migrate():
    for compose_file in SERVER_COMPOSE_FILES:
        data = yaml.safe_load(compose_file.read_text(encoding="utf-8"))
        backend_env = data["services"]["backend"]["environment"]
        assert backend_env["SKIP_AUTO_MIGRATE"] == "1", f"{compose_file.name} backend 未注入 SKIP_AUTO_MIGRATE=1"


def test_dev_server_compose_removed_stale_migrate_comment():
    text = (REPO_ROOT / "docker" / "docker-compose.dev-server.yml").read_text(encoding="utf-8")
    assert "让 backend 先跑迁移" not in text


def test_deploy_common_migrates_before_up_without_service_ports():
    text = DEPLOY_COMMON.read_text(encoding="utf-8")
    migrate_cmd = "run --rm --no-deps backend python scripts/upgrade_db.py"
    assert migrate_cmd in text
    assert "--service-ports" not in text
    assert "exec -T backend python scripts/upgrade_db.py" not in text

    migrate_at = text.index(migrate_cmd)
    last_good_at = text.index('cp "$DEPLOY_DIR/current.tag" "$DEPLOY_DIR/last-good.tag"')
    up_at = text.index('_up "$IMAGE_TAG" "$FRONTEND_TAG"')
    current_tag_at = text.index('echo "$SHA" > "$DEPLOY_DIR/current.tag"')
    health_at = text.index("健康三检")

    assert migrate_at < last_good_at < up_at < current_tag_at < health_at
    assert "[5/7] 数据库迁移（单点，起栈前）..." in text
    assert "[6/7] 起应用栈..." in text
    assert "[7/7] 健康三检（API + scheduler）..." in text


def test_deploy_scripts_pass_bash_syntax_check():
    for script in (DEPLOY_COMMON, REPO_ROOT / "backend" / "scripts" / "start.sh"):
        result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
        assert result.returncode == 0, f"{script} bash -n 失败: {result.stderr}"
