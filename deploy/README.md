# Deploying org-intel to AWS (M10): owner guide

One EC2 server runs the whole stack with `docker-compose.prod.yml`:
- Caddy (HTTPS; since M12 the login is the app's own sign-in page);
- the web app;
- the API;
- the Streamlit page at `/classic`;
- Milvus, Postgres and Neo4j.

The models stay on build.nvidia.com. From the laptop, one command updates the server: `./dev.ps1 deploy`.

```
Internet ──443/80──► Caddy  (the only open ports)
                      ├─ /api/*     → API        (the API checks the sign-in cookie; Caddy strips any X-API-Key)
                      ├─ /classic*  → Streamlit  (administrators only: Caddy asks the API first)
                      └─ the rest   → the web app (built files)
API ──► Milvus, Postgres, Neo4j  (private Docker network, no ports open)
```

Values below are what you type or pick in the AWS console. Prices are for **us-east-1 (N. Virginia)**, December
2026; check https://aws.amazon.com/ec2/pricing/on-demand/ for your region.

---

## 1. Launch the instance
EC2 console → **Launch instance**:

| Field | Value |
|---|---|
| Name | `org-intel` |
| Application and OS Images | **Ubuntu** → **Ubuntu Server 24.04 LTS (HVM), SSD Volume Type** → Architecture **64-bit (Arm)** |
| Instance type | **t4g.xlarge** (4 vCPU, 16 GiB; Graviton) |
| Key pair | **Create new key pair** → name `org-intel`, type **ED25519**, format **.pem** → it downloads `org-intel.pem` |
| Network settings | **Edit** → Create security group (see step 2) |
| Configure storage | **50** GiB, **gp3** |

Click **Launch instance**.

Move the key to `C:\Users\<you>\.ssh\org-intel.pem`. Windows' ssh refuses keys that other users can read, so run
this once in PowerShell to make it private:
```powershell
icacls "$HOME\.ssh\org-intel.pem" /inheritance:r /grant:r "$($env:USERNAME):(R)"
```

## 2. Security group (the firewall)
Name `org-intel-sg`, with these inbound rules:

| Type | Port | Source | Why |
|---|---|---|---|
| SSH | 22 | **My IP** | only your laptop can log in to the server |
| HTTP | 80 | `0.0.0.0/0` (Anywhere-IPv4) | the HTTPS certificate check and the redirect to HTTPS |
| HTTPS | 443 | `0.0.0.0/0` (Anywhere-IPv4) | the site |

- Nothing else is open: the databases and the API have no ports outside Docker.
- If your home IP changes, edit the SSH rule: **My IP** again.

## 3. Elastic IP (an address that never changes)
EC2 → **Elastic IPs** → **Allocate Elastic IP address** → **Allocate**. Then select it → **Actions → Associate
Elastic IP address** → Instance `org-intel` → **Associate**.

Note the address, for example `3.121.4.5`.

## 4. A name for the site (DNS)
Caddy needs a hostname to get a free HTTPS certificate from Let's Encrypt.

- **With your own domain:** at your DNS provider, add an **A record**: name `kb` (→ `kb.yourdomain.com`), value =
  the Elastic IP, TTL 300. Then `SITE_HOST=kb.yourdomain.com`.
- **Without a domain (fallback):** use sslip.io, a free service that turns an IP into a name. Write the IP with
  dashes: `SITE_HOST=3-121-4-5.sslip.io`. Nothing to set up.

## 5. The server's settings: `.env.prod` (on the laptop)
The server gets its own `.env`. You write it on the laptop as **`.env.prod`** in the repo folder. Git already
ignores it (`.env.*`). `./dev.ps1 deploy` copies it to the server as `.env`, readable only by you there.

1. Copy `.env.example` to `.env.prod`. Keep every name.
2. Use **new values**. Never reuse the laptop's key or passwords:

| Name | Value on the server |
|---|---|
| `NVIDIA_API_KEY` | your build.nvidia.com key (the same key is fine, or make a second one for the server) |
| `API_KEY` | a new long random string; `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `POSTGRES_PASSWORD`, `POSTGRES_APP_PASSWORD`, `NEO4J_PASSWORD` | three new random strings (Neo4j: 8+ characters) |
| `SITE_HOST` | from step 4 |
| `LOGIN_OWNER_USER`, `LOGIN_TESTER_USER` | the first two accounts (M12): owner becomes Administrator, tester a Quality engineer. Used once, when the users table is empty; after that, manage people on the Admin page |
| `LOGIN_OWNER_HASH`, `LOGIN_TESTER_HASH` | run `./dev.ps1 deploy hash`, type the password; paste the hash **in single quotes**: `LOGIN_TESTER_HASH='$2a$14$...'` |
| `MILVUS_URI`, `POSTGRES_HOST`, `NEO4J_URI`, `API_URL` | leave as they are: Docker replaces them with the internal addresses |
| `DEPLOY_*` | not needed in `.env.prod` |

Give the tester their password in a separate message from the link.

**People (M12).** Sign in as owner and open **Admin → People** to add someone with a role, reset a password or
disable an account. On the server you can also run `docker compose -f docker-compose.prod.yml exec api python
scripts/users.py list` (or `add`, `password`, `role`, `disable`, `enable`). `SESSION_COOKIE_SECURE` is already
`true` in `docker-compose.prod.yml`: the sign-in cookie only travels over HTTPS.

## 6. First deploy
1. In the laptop's **`.env`** (not `.env.prod`), set:
   ```
   DEPLOY_HOST=3.121.4.5
   DEPLOY_USER=ubuntu
   DEPLOY_KEY_PATH=C:\Users\<you>\.ssh\org-intel.pem
   DEPLOY_DIR=org-intel
   ```
2. Make sure your latest work is pushed (`git push`): the server clones from GitHub.
3. Run `./dev.ps1 deploy init` (10–15 minutes the first time). It:
   - installs Docker (from Docker's own apt repository);
   - clones the repo;
   - uploads `.env.prod`, `data/samples` and `data/cache` (so the first ingest makes no new NVIDIA calls);
   - builds the images;
   - creates the Postgres roles;
   - ingests the samples;
   - starts everything and waits until all containers are healthy;
   - prints the link.
4. Open the link, log in, and check Proof, How it works and `/classic`.

## 7. Updating (every later change, such as M9 parts B and C)
```powershell
git push
./dev.ps1 deploy
```
On the server this runs `git pull`, rebuilds the images that changed, restarts them, waits for health and prints
the link. Uploaded files, the databases and the HTTPS certificate are kept.

Changed a password? Since M12 do it in the app (Account → Change password, or Admin → People). Editing `LOGIN_*`
in `.env.prod` changes nothing once the accounts exist.

## 8. Day to day
| Command | What it shows or does |
|---|---|
| `./dev.ps1 deploy status` | containers and their health, memory, disk, the link |
| `./dev.ps1 deploy logs` / `./dev.ps1 deploy logs api` | the last 200 log lines, from all containers or one |
| `./dev.ps1 deploy remove SOP-QA-009.pdf` | takes one document out of the knowledge base (a test upload, or a file added by mistake) and makes the newest remaining revision the latest again |
| `./dev.ps1 deploy backup` | dumps Postgres and copies it, `eval/results` and `data/uploads` into `backups/<date-time>/` on the laptop (git-ignored) |

The backup leaves out Milvus on purpose: it is rebuilt from the documents. On the server, run
`docker compose -f docker-compose.prod.yml -p org-intel-prod run --rm api python scripts/ingest.py data/samples --rebuild`,
then the same for `data/uploads`. With the cache, that makes no new model calls.

## 9. Stop it to save money, start it again
- **Stop:** EC2 → Instances → select `org-intel` → **Instance state → Stop instance**. The disk, with all data,
  is kept.
- **Start:** **Instance state → Start instance**. The Elastic IP stays the same. Docker starts by itself, and every
  container comes back by itself (`restart: unless-stopped`). Allow about 2 minutes for Milvus.
- Don't choose **Terminate**: that deletes the server and its disk.

## 10. What it costs (us-east-1, on demand)
| | Running 24/7 | Stopped |
|---|---|---|
| t4g.xlarge (≈ $0.134 per hour) | ≈ $98 / month | $0 |
| 50 GB gp3 disk (≈ $0.08 per GB-month) | ≈ $4 / month | ≈ $4 / month |
| Elastic IP / public IPv4 (≈ $0.005 per hour) | ≈ $3.60 / month | ≈ $3.60 / month |
| **Total** | **≈ $106 / month** (≈ $3.50 a day) | **≈ $8 / month** |

- Running only on working days, 9 hours a day, comes to about $25 a month plus $8.
- The NVIDIA calls are on build.nvidia.com's free tier.
- Set a safety net: **Billing → Budgets → Create budget → Monthly cost budget**, $30, email alert at 80%.
- To stop all costs: terminate the instance **and** release the Elastic IP.

## 11. When something is wrong
| You see | Likely cause | Fix |
|---|---|---|
| The browser says the certificate is invalid, or the site doesn't load | DNS doesn't point at the Elastic IP yet, or port 80 is closed | check the A record (`nslookup kb.yourdomain.com`) and the security group; then `./dev.ps1 deploy logs caddy` |
| `ssh: connect ... timed out` | your IP changed | step 2: SSH rule → **My IP** |
| `UNPROTECTED PRIVATE KEY FILE` | the key file is readable by others | the `icacls` line in step 1 |
| The first sign-in fails | the `LOGIN_*` hash was pasted without single quotes before the first start | fix `.env.prod`, `./dev.ps1 deploy env`, then set the password with `scripts/users.py password owner` in the api container |
| `/classic` says 403 | you are not an administrator | sign in as an administrator (Streamlit uses the API key, so other roles stay out) |
| "Cannot reach the API" in the page | the API is still starting, or crashed | `./dev.ps1 deploy status`, then `./dev.ps1 deploy logs api` |
| `git pull` fails on the server | the server has a new eval result with the same name as one in git | ssh in, move that file out of `eval/results/`, then run `./dev.ps1 deploy` again |

## Test it on the laptop first (optional)
The same stack runs on Windows with Docker Desktop:
1. Stop the dev databases: `./dev.ps1 down`.
2. In the laptop `.env`, set `SITE_HOST=localhost` and the `LOGIN_*` names (use `./dev.ps1 deploy hash`).
3. Run:
   ```powershell
   docker compose -f docker-compose.prod.yml -p org-intel-prod up -d --build --wait
   docker compose -f docker-compose.prod.yml -p org-intel-prod run --rm --no-deps api python scripts/setup_db.py
   docker compose -f docker-compose.prod.yml -p org-intel-prod run --rm api python scripts/ingest.py data/samples
   ```
4. Open https://localhost. The browser warns once, because Caddy signs the certificate itself for localhost.

To stop it: `docker compose -f docker-compose.prod.yml -p org-intel-prod down`. The data is kept in its own volumes,
separate from the dev databases.
