import os
import subprocess
import sys
from pathlib import Path

PORTAL = Path(__file__).resolve().parent.parent

REQUIRED = [
    "ARVEN_PORTAL_SECRET_KEY",
    "ARVEN_PORTAL_DB_NAME",
    "ARVEN_PORTAL_DB_USER",
    "ARVEN_PORTAL_DB_PASSWORD",
    "ARVEN_PORTAL_DB_HOST",
    "ARVEN_PORTAL_DB_PORT",
]


def load_settings(env):
    return subprocess.run(  # noqa: S603 - comando fixo, sem entrada externa
        [sys.executable, "-c", "import config.settings"],
        cwd=PORTAL,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_portal_does_not_start_without_each_required_variable():
    env = {**os.environ, **{name: os.environ.get(name, "1") for name in REQUIRED}}
    assert load_settings(env).returncode == 0

    wrong = []
    for name in REQUIRED:
        result = load_settings({key: value for key, value in env.items() if key != name})
        if result.returncode == 0 or f"missing environment variable {name}" not in result.stderr:
            wrong.append(name)

    assert not wrong, wrong
