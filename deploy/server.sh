#!/usr/bin/env bash
# The server side of ./dev.ps1 deploy (M10). Runs on the EC2 instance, from the repo folder:
#   bash deploy/server.sh install-docker   once: Docker Engine + compose plugin from Docker's apt repository
#   bash deploy/server.sh first-start      once: build, databases, db roles, ingest data/samples, start everything
#   bash deploy/server.sh update           git pull, rebuild, restart what changed, wait until healthy
#   bash deploy/server.sh restart          restart every container (after a new .env)
#   bash deploy/server.sh status | logs [service] | backup <stamp>
#   bash deploy/server.sh remove <file>     take one document out of the knowledge base (scripts/remove_document.py)
# It never prints .env; it reads only SITE_HOST from it, to print the link.
set -euo pipefail
cd "$(dirname "$0")/.."

DOCKER="docker"
if command -v docker >/dev/null && ! docker info >/dev/null 2>&1; then DOCKER="sudo docker"; fi
DC="$DOCKER compose -f docker-compose.prod.yml -p org-intel-prod"
WAIT_SECONDS=600

site_url() {
  local host
  host=$(grep -E '^SITE_HOST=' .env | tail -n1 | cut -d= -f2- | tr -d "\"' \r")
  echo "https://${host}"
}

need_env() {
  [ -f .env ] || { echo "No .env on the server. From the laptop: ./dev.ps1 deploy env"; exit 1; }
}

wait_healthy() {
  echo "== starting and waiting until every container is healthy (up to ${WAIT_SECONDS}s)"
  $DC up -d --wait --wait-timeout "$WAIT_SECONDS"
  $DC exec -T api python -c "import json, urllib.request; print('API health:', json.load(urllib.request.urlopen('http://localhost:8000/health', timeout=10)))"
  echo
  echo "Ready: $(site_url)"
}

case "${1:-}" in
  install-docker)
    if command -v docker >/dev/null; then echo "Docker already installed: $(docker --version)"; exit 0; fi
    # Docker's documented steps for Ubuntu (https://docs.docker.com/engine/install/ubuntu/)
    sudo apt-get update -y
    sudo apt-get install -y ca-certificates curl
    sudo install -m 0755 -d /etc/apt/keyrings
    sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    sudo chmod a+r /etc/apt/keyrings/docker.asc
    . /etc/os-release
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
      | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update -y
    sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    sudo systemctl enable --now docker
    sudo usermod -aG docker "$USER"   # takes effect at the next login; until then this script uses sudo
    sudo docker --version
    ;;

  first-start)
    need_env
    mkdir -p data/uploads data/cache data/samples eval/results backups
    echo "== building the images (first time: a few minutes)"
    $DC build
    echo "== starting the databases"
    $DC up -d --wait --wait-timeout "$WAIT_SECONDS" milvus-etcd milvus postgres neo4j
    echo "== creating the app's Postgres roles"
    $DC run --rm --no-deps api python scripts/setup_db.py
    echo "== ingesting data/samples (answers come from the uploaded cache: no new NVIDIA calls expected)"
    $DC run --rm api python scripts/ingest.py data/samples
    wait_healthy
    ;;

  update)
    need_env
    echo "== git pull"
    git pull --ff-only
    echo "== building"
    $DC build
    wait_healthy
    $DOCKER image prune -f >/dev/null
    ;;

  restart)
    need_env
    $DC up -d --force-recreate
    wait_healthy
    ;;

  status)
    $DC ps --format "table {{.Service}}\t{{.Status}}\t{{.Ports}}"
    echo
    $DOCKER stats --no-stream --format "table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}"
    echo
    df -h / | tail -n1 | awk '{print "Disk: " $3 " used of " $2 " (" $5 ")"}'
    free -h | awk '/Mem:/ {print "Memory: " $3 " used of " $2}'
    echo "Link: $(site_url)"
    ;;

  logs)
    $DC logs --tail 200 --timestamps ${2:-}
    ;;

  backup)
    stamp="${2:?usage: backup <stamp>}"
    mkdir -p backups
    # pg_dump runs inside the postgres container with its own admin login (the password never leaves it)
    $DC exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > "backups/postgres-${stamp}.sql.gz"
    ls -lh "backups/postgres-${stamp}.sql.gz"
    ;;

  remove)
    file="${2:-}"
    [[ "$file" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "Give a file name as the register shows it, e.g. SOP-QA-009.pdf"; exit 1; }
    $DC exec -T api python scripts/remove_document.py "$file"
    ;;
  *)
    sed -n '2,9p' "$0"
    exit 1
    ;;
esac
