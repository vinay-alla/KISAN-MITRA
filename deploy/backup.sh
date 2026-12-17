#!/usr/bin/env bash
# Backs up the database of the Docker Compose setup, using the PostgreSQL tools inside the database container (the server
# needs no Python). Keeps the newest 14 files in ./backups (KEEP, BACKUP_DIR). Copy them off this machine as well.
# Restore into an empty database:  docker compose exec -T db pg_restore -U km --no-owner -d DBNAME < backups/FILE.dump
set -euo pipefail
cd "$(dirname "$0")/.."

dir=${BACKUP_DIR:-backups}
keep=${KEEP:-14}
umask 077
mkdir -p "$dir"
file="$dir/kisanmitra-$(date -u +%Y%m%d-%H%M%S).dump"

docker compose exec -T db pg_dump -U km --format=custom --no-owner kisan_mitra > "$file.part"
docker compose exec -T db pg_restore --list < "$file.part" > /dev/null      # a file that cannot be read back is not a backup
mv "$file.part" "$file"
ls -1t "$dir"/kisanmitra-*.dump | tail -n +$((keep + 1)) | xargs -r rm -f --
echo "$file"
