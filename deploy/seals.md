# Shared company seals

Before the first rollout, run once as the deployment user from the project root
on the VPS. For local development, copy the same PNG into the same directory.

```sh
(
    set -eu
    src=backend/repairs/seals/mishenkin.png
    dst=backend/credentials/seals/mishenkin.png
    test -s "$src"
    mkdir -p -m 0711 backend/credentials/seals
    cp -pn "$src" "$dst"
    cmp "$src" "$dst"
)
```

If the files differ, check which is current before deployment. Keep the old file
for rollback. The directory is mounted read-only in the backend. The container
user must be able to traverse the directory and read each PNG.

After deployment, check the mount and print a repair agreement with the seal.

```sh
docker compose exec -T backend python -c 'from PIL import Image; Image.open("/app/credentials/seals/mishenkin.png", formats=["PNG"]).load()'
```

Keep all seal images out of Git, Docker build layers and public media.
Use Django's `settings.SEALS_DIR` with a fixed filename in each application.
