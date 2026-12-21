"""Provision the application URL and Redis secret from one Bitwarden item."""

import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

GENERATOR = Path(__file__).with_name("generate-docker-env.sh")
DESTINATION = Path(__file__).resolve().parents[1] / "credentials" / "notifications"


def generate(destination: Path) -> None:
    destination.mkdir(parents=True, mode=0o700, exist_ok=True)
    destination.chmod(0o700)
    with tempfile.TemporaryDirectory(dir=destination) as tmp:
        stage = Path(tmp)
        source = stage / ".env.bitwarden"
        subprocess.run(
            [str(GENERATOR), str(source)],
            env={
                **os.environ,
                "BW_ITEM_NAME": "mixity-notifications-prod",
                "BW_MIN_ENV_VARS": "3",
                "TMPDIR": tmp,
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        # The existing generator emits one JSON-quoted value per line. Never
        # source a secret as shell code or pass it through Compose interpolation.
        fields = {}
        for line in source.read_text(encoding="utf-8").split("\n"):
            if line and not line.startswith("#"):
                key, value = line.split("=", 1)
                fields[key] = json.loads(value)

        password = fields["REDIS_PASSWORD"]
        prefix = fields["NOTIFICATIONS_REDIS_PREFIX"]
        origin = fields["NOTIFICATIONS_WS_ORIGINS"]
        if not (
            32 <= len(password) <= 256 and password.isprintable() and password.strip()
        ):
            raise ValueError("Invalid password")
        if prefix != "mixity_prod" or origin != "https://app.mixity.ru":
            raise ValueError("Unexpected production prefix or origin")

        url = f"redis://:{quote(password, safe='')}@redis:6379/0"
        files = {
            "app.env": (
                f"NOTIFICATIONS_REDIS_URL='{url}'\n"
                f"NOTIFICATIONS_REDIS_PREFIX='{prefix}'\n"
                f"NOTIFICATIONS_WS_ORIGINS='{origin}'\n"
            ),
            "redis_password": password,
        }
        for name, contents in files.items():
            target = destination / name
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError("Unexpected runtime file type")
            path = stage / name
            path.write_text(contents, encoding="utf-8")
            path.chmod(0o600)
        # Both files are complete and validated before replacing either.
        for name in files:
            (stage / name).replace(destination / name)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        generate(DESTINATION)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError):
        raise SystemExit(
            "Notification provisioning failed. Check Bitwarden access, "
            "the three production fields and file permissions."
        ) from None
    print("Notification runtime files generated.")
