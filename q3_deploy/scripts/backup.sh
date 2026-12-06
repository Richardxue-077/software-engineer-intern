#!/usr/bin/env bash
# Back up the running SQLite database and keep only the seven newest files.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
stamp="$(date +%Y%m%dT%H%M%S)"
remote="/data/backups/app-${stamp}.db"

docker compose exec -T api python -c "
import os, sqlite3
src = os.environ.get('DATABASE_PATH', '/data/app.db')
dst = '${remote}'
os.makedirs(os.path.dirname(dst), exist_ok=True)
source = sqlite3.connect(src)
target = sqlite3.connect(dst)
with target:
    source.backup(target)
source.close()
target.close()
print(dst)
"

docker compose cp "api:${remote}" "backups/app-${stamp}.db"

docker compose exec -T api python -c "
import pathlib
folder = pathlib.Path('/data/backups')
files = sorted(folder.glob('app-*.db'), key=lambda p: p.stat().st_mtime, reverse=True)
for old in files[7:]:
    old.unlink()
"

if python3 -c "import pathlib" >/dev/null 2>&1; then
  HOST_PY=(python3)
elif py -3 -c "import pathlib" >/dev/null 2>&1; then
  HOST_PY=(py -3)
else
  HOST_PY=(python)
fi
"${HOST_PY[@]}" -c "
import pathlib
folder = pathlib.Path('backups')
files = sorted(folder.glob('app-*.db'), key=lambda p: p.stat().st_mtime, reverse=True)
for old in files[7:]:
    old.unlink()
print('kept', len(list(folder.glob('app-*.db'))))
for path in sorted(folder.glob('app-*.db')):
    print(path.name)
"
