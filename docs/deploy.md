# Deploying Orrery to the Droplet

> Replace `<your-domain>` throughout with the host you serve Orrery from.

Production runs the same stack as dev but via **`docker-compose.prod.yml`** (standalone):
no `--reload`, no source bind mounts, only the backend published (host-local on
`127.0.0.1:8000`), running as the dedicated `orrery` user, behind the box's **host nginx**
+ **certbot** TLS. The frontend is built to static files served by nginx.

Architecture: browser → nginx (`:443`, TLS) → static SPA from `/srv/orrery/frontend` +
`/api` proxied to `127.0.0.1:8000` (backend) → engineering/corporate agents → LiteLLM
gateway → Anthropic, with Postgres + Qdrant + the git-versioned file store at
`/var/lib/orrery/files`. gateway/qdrant/postgres/agents are **not** published to the host.

## One-time server prep

```bash
# 1. Docker access for the orrery user (run as root/sudo)
sudo groupadd docker            # if the group is missing
sudo usermod -aG docker orrery
sudo systemctl restart docker
# log out/in as orrery, then verify:
docker ps

# 2. The static dir nginx serves (root)
sudo mkdir -p /srv/orrery/frontend
sudo chown -R orrery:orrery /srv/orrery
sudo chmod 755 /srv /srv/orrery /srv/orrery/frontend

# 3. File store (should already exist from earlier prep; ensure ownership + git)
sudo mkdir -p /var/lib/orrery/files
sudo chown -R orrery:orrery /var/lib/orrery
sudo -u orrery git -C /var/lib/orrery/files rev-parse --is-inside-work-tree \
  || sudo -u orrery git -C /var/lib/orrery/files init -b main

# 4. Clone the repo (as orrery)
sudo -iu orrery
git clone https://github.com/jgronktn/orrery.git ~/orrery
cd ~/orrery
```

## Secrets — `.env` (in the repo root, as orrery)

Create `~/orrery/.env`. The session secret + Postgres password are generated for you
(below); paste your real `ANTHROPIC_API_KEY`. Never commit this file.

```dotenv
# required
ANTHROPIC_API_KEY=sk-ant-...
ORRERY_SESSION_SECRET=<generated>
POSTGRES_PASSWORD=<generated>
ORRERY_UID=<id -u orrery>
ORRERY_GID=<id -g orrery>
ORRERY_CORS_ORIGINS=["https://<your-domain>"]

# optional (leave blank to disable)
LOGFIRE_TOKEN=
EXA_API_KEY=
SLACK_BOT_TOKEN=
SLACK_APPROVAL_CHANNEL=
```

Set the UID/GID:

```bash
echo "ORRERY_UID=$(id -u orrery)" >> .env
echo "ORRERY_GID=$(id -g orrery)" >> .env
```

Copy the Google service-account key to the repo root (from your machine):

```bash
scp service-account.json orrery@<droplet>:~/orrery/service-account.json
```

## Build + run (as orrery, in `~/orrery`)

```bash
docker compose -f docker-compose.prod.yml build          # 4 Python images (slow first time)
docker compose -f docker-compose.prod.yml --profile build run --rm frontend-builder
docker compose -f docker-compose.prod.yml up -d          # backend auto-runs `alembic upgrade head`
docker compose -f docker-compose.prod.yml ps             # all services healthy
```

## nginx + TLS (root)

```bash
sudo apt install -y certbot python3-certbot-nginx        # if not already present
sudo cp infra/nginx/orrery.conf /etc/nginx/sites-available/
# edit /etc/nginx/sites-available/orrery.conf — set server_name to <your-domain>
sudo ln -s /etc/nginx/sites-available/orrery.conf /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d <your-domain>                    # adds 443 + 80->443 redirect
```

## Firewall

Allow inbound **22, 80, 443 only** (DigitalOcean Cloud Firewall and/or `ufw`). The
internal services bind to the Docker network (and the backend to `127.0.0.1`), so they
are not reachable from the internet regardless.

## Accounts

Public sign-up is off: every account is created by an admin. The prod database starts
empty, so make the first admin from the server:

```bash
docker compose -f docker-compose.prod.yml exec backend \
  python -m orrery_backend.accounts invite you@example.com "Your Name" admin
```

It prints a one-use set-password link (valid 7 days). Links start with the first entry in
`ORRERY_CORS_ORIGINS`. After that, invite and manage everyone from the People page (avatar
menu, admins only). The same command does it from the server:

```bash
... accounts list
... accounts invite EMAIL "NAME" member --functions engr,ops   # sees only these
... accounts invite EMAIL "NAME" partner                       # sees everything
... accounts set-role EMAIL admin|partner|member [--functions ...]
... accounts disable EMAIL      # signs them out everywhere; `enable` undoes it
... accounts link EMAIL         # new set-password link (expired invite, lost password)
```

Function keys: `engr`, `it`, `hr`, `acct`, `ops`. Corporate can't be granted to a member.

Partners and members can add things (timeline items, uploads, shipments) and edit or delete
the timeline items and shipments they added. Only an admin can rename, move or delete files
and folders, change projects, or approve proposals.

**Upgrading a server from before roles existed:** the migration makes every existing
account a member with no functions. Nobody sees anything until you run `set-role` for
your own account, so do it right after the deploy, then `list` and `disable` anyone you
don't recognise.

## Verify

1. `curl -I https://<your-domain>` → `200`, valid Let's Encrypt cert, 80→443 redirect.
2. From the public internet, `nc -vz <droplet> 4000` (and 8000/5432/6333/8001/8002) → refused.
3. Log in; the session cookie is `Secure`+`HttpOnly`. The login page offers no Register link.
4. Upload a file >1 MB in a project → lands in `/var/lib/orrery/files/...`, git-committed;
   ask an agent → a response returns and the gateway logs the call.
5. `docker compose -f docker-compose.prod.yml logs backend` → migrations ran, no errors.
6. Reboot the droplet → everything comes back (`restart: unless-stopped`).

## Updates

```bash
cd ~/orrery && git pull
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml --profile build run --rm frontend-builder
```

If `gateway/config.yaml` changed (a new model, for example), the gateway has to be
restarted to read it:

```bash
docker compose -f docker-compose.prod.yml restart gateway
```

The images install their packages before copying in the code, so an ordinary update only
copies code. A changed `pyproject.toml` reinstalls packages and takes much longer.

Docker keeps old build steps, which add up to many gigabytes. To see how much, then clear
the ones not used for a week (this never touches images in use, volumes or files):

```bash
docker system df
docker builder prune -a --filter until=168h
```

## Engineering registers

The part registers are built from the parts master workbook and the assembly drawings.
Upload the workbook to `engineering/00_index/`, look at the report, then save:

```bash
docker compose -f docker-compose.prod.yml exec backend python -m orrery_backend.engineering.import_records
docker compose -f docker-compose.prod.yml exec backend python -m orrery_backend.engineering.import_records --apply
```

The first command changes nothing, and the part folders are never touched.

Once saved, the registers are the master copy: they're changed by asking the engineering
agent and approving what it prepares, and the workbook is no longer used. Importing again
would undo every change made since, so it's refused unless you add `--replace`.

## Saved-fact labels

Each fact an agent saves is labeled with the functions it came from, which decides whose
questions can find it. The backend labels older facts when it starts. Any it can't place
show as `(none)` and are found only by the executive assistant:

```bash
docker compose -f docker-compose.prod.yml exec backend python -m orrery_backend.labels list
docker compose -f docker-compose.prod.yml exec backend python -m orrery_backend.labels set ID engr
```

## Backups

- Postgres: nightly `pg_dump` (cron), e.g.
  `docker compose -f docker-compose.prod.yml exec -T postgres pg_dump -U orrery orrery | gzip > ~/backups/orrery-$(date +%F).sql.gz`.
- Search index and saved facts (Qdrant):
  `docker compose -f docker-compose.prod.yml exec -T qdrant tar czf - -C /qdrant storage > ~/backups/qdrant-$(date +%F).tgz`.
- File store: it's a git repo at `/var/lib/orrery/files` — add a private remote and push
  for off-box history.

## Notes

- The LiteLLM gateway has no master key, but port 4000 is **not** published in prod (the
  config's warning is satisfied — it's reachable only on the Docker network).
- Frontend fonts (Space Grotesk / Space Mono) load from Google Fonts at runtime; if the
  CDN is blocked the UI falls back to system fonts (cosmetic only).
