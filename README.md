# Bar Inventory

Web application for stock control and inventory counts in a small bar: products, storage locations, deliveries, write-offs, transfers, inventory counts, daily POS sales import with kitchen and bar norms, a stock chart per product and a full movement journal. Quantities only: no prices are shown.

- Requirements: [`docs/requirements.md`](docs/requirements.md) (English translation; the owner's original is [`docs/requirements.ru.md`](docs/requirements.ru.md))
- Architecture and agreed design decisions: [`docs/architecture.md`](docs/architecture.md)

## Quick start

**You need:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) on Windows or macOS, or Docker Engine with the Compose plugin on Linux (`docker compose version` must work). Nothing else: no Python, no Node.

```bash
git clone <this repository> bar-inventory
cd bar-inventory
```

| | Windows | Linux / macOS |
|---|---|---|
| Start (first run: creates `.env`, builds for a few minutes) | double-click **`start.bat`** | `./start.sh` |
| Load example data (optional, fresh install only) | double-click **`examples.bat`** | `./examples.sh` |
| Stop (data is kept) | **`stop.bat`** | `./stop.sh` |

1. **Start.** The first run creates `.env` with random secrets, builds and starts the app, and prints the first password for the user **`admin`**. On Windows it starts Docker Desktop if needed and opens the browser.
2. **Open** http://localhost:8080 and sign in as `admin` with that password.
3. **Change the password**: *Change password* at the bottom of the left menu. Then delete the value after `INITIAL_ADMIN_PASSWORD=` in `.env` (the start script keeps reminding you until you do).
4. **Set up:** staff accounts on the *Users* page; products and storage places in the catalog. The kitchen products and POS norms of the owner's bar come with the database. Roles: **staff** post deliveries, transfers and POS days, run and complete counts, and reverse documents (also correct or void a written-off POS day); a **manager** can also do manual write-offs (the *Write-offs* page), the catalog and POS norms, prices and backdated documents; an **administrator** can do everything, including users and settings.

Port 8080 is taken? Set `HTTP_PORT=` in `.env` before the first start (or later, then start again).

On Windows, turn on **"Start Docker Desktop when you sign in"** in Docker Desktop → Settings → General: the app then comes back by itself after a reboot. On Linux, enable the Docker service (`sudo systemctl enable --now docker`); the containers restart with it.

By default only this computer can open the app (`BIND_ADDR=127.0.0.1`). To use tablets on the bar's Wi-Fi, see the comments at `BIND_ADDR` in `.env.example`: they need `BIND_ADDR=0.0.0.0` **and** `COOKIE_SECURE=false`. Otherwise they are signed out every 15 minutes, because without HTTPS browsers keep the sign-in cookie only on `localhost`.

**Backups:** the app makes a backup every day into the `backups` folder next to this file (see "Backups"). That folder is on the same disk as the data. Copy it regularly to a USB stick or to a OneDrive / Google Drive folder — once a day if you can, at least once a week.

### Example data

`examples.bat` / `./examples.sh` fill a **fresh** install with a realistic picture, through the same API as the UI:

1. a week of POS days with deliveries (`examples/pos/`), moved to the seven days before yesterday;
2. the owner's own POS day (`backend/app/examples/pos_day.xlsx`) for yesterday;
3. operations over the last nine hours that run some products low: a delivery to a *Freezer*, transfers, spoilage, a staff meal, breakage, a refill and a count with shortages. Some products end red (at or below the minimum), one at exactly zero.

It uses the `admin` password from `.env`, or asks for it. It refuses to run when the database already has POS reports.

### Start over with an empty database

**This deletes all data** (make a dump first if any of it matters, see "Backups"):

```bash
docker compose down -v      # stops the app and deletes its database volume
```

Then start again; to get a new first password too, delete `.env` before starting (a new one with new secrets is created). Do not delete `.env` while the old database volume still exists: the database keeps the password it was created with.

### Update to a new version

```bash
git pull
docker compose up -d --build     # or start.bat / ./start.sh
```

Database migrations run by themselves when the backend starts. A dump is made every day anyway; before a big update you can make one by hand (`docker compose exec backup pgtool dump`).

### Without the start scripts

```bash
cp .env.example .env          # then put random values into POSTGRES_PASSWORD, JWT_SECRET and INITIAL_ADMIN_PASSWORD
docker compose up -d --build
```

On first start the backend creates the administrator from `INITIAL_ADMIN_USERNAME` / `INITIAL_ADMIN_PASSWORD` if no users exist. Alternatively: `docker compose exec backend python -m app.cli create-admin <username>`.

## Daily POS sales (kitchen and bar usage)

**Sales (POS)** in the menu: upload the POS "sales by item" report (`.xlsx`, exactly as exported) and choose its business day. The app computes the usage (fries, wings, meat packs, buns; spirits, mixers, limes for cocktails) by the norms on the **POS norms** page and writes it off with **Write off from stock**. The write-off is dated at the start of that business day.

- **Upload each day's report before you complete a night count.** A count completed after the sales already contains them. The app then refuses to write those sales off, because they would be counted twice. Mark such a report as covered by that inventory instead. The count's completion dialog lists the days not written off yet.
- `business_day_starts_at` in Settings must lie between closing and the next opening (e.g. 06:00). A count made after midnight then still belongs to the same day.
- Before writing off, the used quantity (in g, ml or pcs) of each product can be corrected right in the report; the stock "after" is recalculated at once, and a correction shows up in the breakdown as "Manual correction". A written-off day can be corrected later too, also after an inventory.
- **Stock never goes below zero.** A day that sells more than the shelf has is refused with the product and the missing quantity: record the missing delivery or count the stock first.
- Products at or below their minimum stock (total over all places) are shown in red: in the report, on Stock and Products, and on the dashboard. Set the minimum in the product card.
- Items without a norm are listed on top of the report. A manager or administrator sets a norm (there is a one-click burger preset) or marks items that use nothing tracked as "no norm". Changing a norm does not change reports already written off.
- **Cocktail recipes** are matched by name: when an item without a norm has a recipe of the same name, the report and the POS norms page show "Recipe: …" and the norm dialog applies it with one click (never on its own). The recipes are the bar's own data and are kept out of this public repository: `backend/app/data/recipes.local.json` (git-ignored; the format is in `recipes.example.json`). A recipe is offered only when every amount is known and every ingredient is a product of the catalog or a premix with its bottles. `docker compose exec backend python -m app.cli recipes check` lists what each recipe still waits for; `recipes seed` creates the bar products whose SKU and bottle size are known.
- A day can be written off only once, and the same sales cannot be uploaded under two dates. To redo a day, an administrator uses **Void & re-import**: the write-off is reversed.

**Glasses & measures** (menu, catalog): how much a glass holds when a recipe says FILL, small measures (oz = 30 ml, dash, tsp, …) and **premixes** such as the long tea mix (vodka + rum + tequila, 1 : 1 : 1 by default). A norm is written as lines in these terms ("Coke × 1 Cinder glass", "Long tea mix 2 × oz", "Lemon 1 wedge"); changing a glass, a measure or a premix recalculates every norm that uses it, while days already written off keep their numbers. A glass or premix in use cannot be emptied.

Lemons and limes are counted in **wedges**. The product card has an optional weight of a wedge: counts and deliveries can then be entered in grams too, and stock shows "12 wedges (≈ 96 g)". The weight can be changed at any time.

Meat is counted in **packs** of 200 g, converted to grams: a count can be entered as "2 packs + 50 g". The pack size of a product is fixed after its first delivery or count; a pack of another size is a new product.

Click a product on **Stock** or **Products** for its card: stock by place and a chart of the stock at the end of each business day (7 / 30 / 90 days, with the minimum, and what came in and went out each day).

## Currency

The app shows quantities only (owner's decision). Prices and costs are still stored in **won** in the background, and the USD→KRW rate support is kept but hidden: the daily rate fetch is off (`RATE_AUTO_UPDATE=false`).

## Stack

FastAPI + SQLAlchemy 2 + PostgreSQL 16 (backend, `backend/`), React + TypeScript + Vite + Tailwind (frontend, `frontend/`), Docker Compose. The REST API (`/api/v1`, OpenAPI at `/api/docs`) is the contract for the web client and for a future mobile app or POS integration.

## Production (VPS with HTTPS)

1. Point a DNS A record (e.g. `stock.mybar.com`) at the VPS. Open only ports 80 and 443 in its firewall.
2. In `.env`: `DOMAIN=stock.mybar.com`, `HTTP_PORT=80`, `COOKIE_SECURE=true`, fresh random secrets.
3. Start:
   ```sh
   docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
   ```
   Caddy (`deploy/Caddyfile`) gets and renews the Let's Encrypt certificate, redirects http:// to https:// and sends HSTS. Only Caddy publishes ports; `web`, `backend` and `db` are reachable only inside Docker.
4. Sign in as `admin`, change the password, then delete `INITIAL_ADMIN_PASSWORD` from `.env`.

Rate limiting keys on the client address: Caddy passes it in `X-Forwarded-For`, and `web` trusts that header only from Caddy's fixed address `172.31.250.10` (network `edge`, subnet `172.31.250.0/24`). If that subnet clashes with a network on the server, change it in both `docker-compose.prod.yml` and `frontend/nginx.conf`.

IPv6: do not create an AAAA record for the domain unless Docker is set up to keep IPv6 client addresses (`"ip6tables": true, "userland-proxy": false` in `/etc/docker/daemon.json`). Otherwise all IPv6 visitors share one address and one login rate-limit bucket.

## VPS behind the Cloudflare tunnel (the bar's live setup)

The app runs on a small VPS (AWS Lightsail, Seoul, Ubuntu 24.04) and is reached only through the Cloudflare tunnel: the server accepts no web traffic, only ssh by key. `cloudflared` connects out to Cloudflare.

- **Setup** (once, repeatable): `sudo sh deploy/vps-setup.sh [backup-pull.pub]` on the server. It creates the user `deploy`, closes ssh to keys only (no root, no passwords), lets in only 22/tcp with `ufw` (IPv4 and IPv6), turns on security updates without automatic reboots and `fail2ban`, adds 2 GB swap, installs Docker. The optional key file gets the user `backup-pull`, which can only receive a tar of recent dumps (`deploy/backup-export.sh`) for the PC copy.
- **Code** lives in `/opt/cinder`, owned by `deploy`; no git on the server. From the PC: `git archive HEAD | ssh deploy@<ip> "tar -x -C /opt/cinder"`, then `docker compose up -d --build` there. `.env` and `backend/app/data/recipes.local.json` are not in git: copy them with `scp`, `chmod 600 .env`.
- **Never publish ports on the VPS.** Docker writes its own firewall rules and bypasses `ufw`: a published port is open to the internet whatever `ufw` says. Keep `web` on `127.0.0.1` (do not set `BIND_ADDR`), add no `ports:`, and do not use `docker-compose.prod.yml` there. Check after changes: `sudo ss -tlnp` shows nothing but ssh on a public address.
- **ssh from scripts:** `ufw limit` lets in at most 6 new ssh connections per 30 seconds from one address, then drops them for a while. A script that does many steps on the server sends them in **one** ssh session (e.g. `ssh deploy@<ip> 'cmd1 && cmd2 && …'` or a script on stdin). Connection sharing (`ControlMaster`) does not work with the ssh of Git for Windows or Windows' own ssh.
- **Before any `up`** (with or without a migration), save the logs first. Recreating a container deletes its log, and the evidence of a problem the owner reports later goes with it (agent-room, replies 396-397):
  ```sh
  install -d -m 700 logs && docker compose logs --timestamps --since 168h </dev/null | gzip > logs/pre-deploy-$(date +%Y%m%d-%H%M%S).log.gz && chmod 600 logs/*.gz && find logs -name 'pre-deploy-*.log.gz' -mtime +30 -delete
  ```
  The logs hold client addresses and user ids, hence 700/600. `logs/` is not in git.
- **A frontend-only deploy** is `docker compose up -d --build --no-deps web`. Without `--no-deps`, `up` also recreates the backend whenever its image changed, even if only a test under `backend/` did (agent-room, replies 422-423).
- **A deploy with a migration** runs the migration when the backend starts, so everything is checked before `up`:
  1. Take a fresh dump: `docker compose exec -T backup pgtool dump`. Stop the script (`exit 1`) if it fails. In a script sent as `ssh … 'sh -s' < script`, give every `docker compose exec` that has no heredoc of its own `</dev/null`, or it reads the rest of the script. Do not pipe the dump's output through `| tail`: the server's `sh` (dash) has no `pipefail`, and the failure would be lost (agent-room, reply 365).
  2. Take a snapshot of the data the migration changes. Check it is **not empty** before going on, and stop the script otherwise. Run `psql` directly; wrapping it in `eval` broke the quoting of `-F '|'` once, and the deploy went on with empty files (agent-room, reply 390).
  3. Run `up -d --build`, check `alembic current`, take the same snapshot by the new schema and `diff` the two.
  4. If the snapshot "before" is lost, restore that dump into a scratch database (`createdb` + `pg_restore` in the `backup` container) and take it from there; drop the scratch database afterwards (`dropdb`).
- **Backups** on the VPS: `BACKUP_EVERY_MIN=30`, `BACKUP_KEEP_ALL_HOURS=48`, `BACKUP_KEEP_DAYS=30`, plus the R2 copy and the PC copy (see "Backups").

### Two copies

The app must run on **one** machine. Two machines with the same tunnel token do not conflict: Cloudflare splits the visitors between them, and each writes into its own database, so stock silently diverges. After moving to the VPS, the PC:

1. loses the tunnel token: the lines `COMPOSE_PROFILES`, `TUNNEL_ARGS` and `TUNNEL_TOKEN` are **deleted** from its `.env` (not commented out). Without the token it cannot join the tunnel at all;
2. gets `MOVED_TO=https://cinderbar.app` in `.env`. Then `start.bat` / `start.sh` refuse to start, and the backend refuses too (`python -m app.cli guard`, the first step of its container), also when started with plain `docker compose up` (it then shows as *Restarting* in `docker compose ps`: that is intended, `docker compose stop` ends it);
3. is stopped (`docker compose stop`); its database stays as a cold copy.

Check after the move: the tunnel `bar-inventory` in Cloudflare (Zero Trust → Networks → Tunnels) has exactly **one** connector, with the VPS address as its origin IP.

**Rollback to the PC** is the same procedure the other way: on the VPS `docker compose stop`, dump, delete the tunnel lines from its `.env` and set `MOVED_TO`; on the PC restore that dump (`pgtool restore`), put the tunnel lines back, delete `MOVED_TO`, and start.

## Security

Checked against the usual attack list (agent-room, replies 373-375); what protects what:

- **Sign-in.** Passwords are hashed with argon2. There is no self-registration: only an admin creates users and sets roles, and the last admin cannot be removed. Changing a role, a password or deactivating signs the user out everywhere.
- **Login limits.** These count failed logins:
  - 10 per address and username in 5 min;
  - 50 per address over all usernames in 15 min;
  - 30 per username in 15 min, which stops only the addresses that themselves failed for that name. Strangers' wrong passwords cannot lock out the real user.
- **Access.** Every API route except login, refresh and logout needs a signed-in user with the right permission. Users are not tied to a site; roles decide what they see and change.
- **Input.** Every quantity and amount is refused below zero, and document quantities must be above zero (`tests/test_negative_quantities.py` checks every input). All SQL is parameterized.
- **The POS file.** Size and zip limits apply, and DTD/entities are refused. There are no other uploads.
- **Pages.** React escapes all text. A strict CSP allows no inline scripts. The page cannot be framed.
- **Secrets.** Secrets live only in `.env`, which git ignores. The backend refuses to start with the `JWT_SECRET` or `POSTGRES_PASSWORD` of `.env.example`. nginx answers 404 to any path with a dot-segment (`/.env`, `/.git/...`) and to the API docs.
- **On the VPS.** Only the tunnel reaches the app: web listens on 127.0.0.1, and db and backend are not published.

## Tests

```bash
docker compose -f docker-compose.yml -f docker-compose.test.yml run --rm tests
```

Tests use a separate database `<POSTGRES_DB>_test` on the same Postgres server and refuse to run against any database whose name does not end in `_test`.
Each run truncates that database, so two runs at the same time (for example a developer and CI) must not share it: give the second one its own, e.g. `-e TEST_DATABASE_URL=postgresql+psycopg://…/bar_ci_test`.

Backup script (`backup/pgtool.sh`: retention, health, a failed R2 copy):

```bash
docker compose -f docker-compose.yml -f docker-compose.test.yml run --rm backup-tests
```

Frontend type check, unit tests and build (no local Node needed):

```bash
docker run --rm -v "$PWD/frontend:/app" -v bar-web-nm:/app/node_modules -w /app node:22-alpine   sh -c "npm ci && npm run typecheck && npm test && npx vite build"
```

When testing login limits against a running instance, use non-existent usernames: behind Docker Desktop all clients share one source address, so failed attempts for a real user lock that user out on every device for 5 minutes.

## Backups

The `backup` service dumps the database into `./backups` on the host: once a day at `BACKUP_AT` (time zone `TZ`, default 04:00 UTC), or every `BACKUP_EVERY_MIN` minutes when that is set (30 on the VPS: at :00 and :30), and once on start if the newest dump is older than one interval. Each dump is checked to be a readable archive before it counts.

Kept: every dump younger than `BACKUP_KEEP_ALL_HOURS` (48), then the first dump of each day (the day in `TZ`) younger than `BACKUP_KEEP_DAYS` (14; 30 on the VPS), and always the newest 7 whatever their age. Files with other names are never deleted.

**A copy on the same disk is not a backup.** Two off-site copies:

- **Cloudflare R2.** With `R2_BUCKET`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` in `.env` (API token "Object Read & Write" for that bucket only) every dump is copied there right after it is made; a copy missed while the network was down goes with the next one. Files are never rewritten, so a **bucket lock** (retention rule, e.g. 30 days) keeps them safe even from someone who steals the token. The first dump of each day (the same rule as the local daily tier) also goes to `daily/`. Two lifecycle rules delete them: prefix `bar-` after `R2_RECENT_DAYS` (31), prefix `daily/` after `R2_DAILY_DAYS` (90). **Each rule needs its prefix** (a rule without one would also delete `daily/` after 31 days), and the two numbers in `.env` must match the rules: the code cannot see them. Once a month the service downloads the newest dump from the bucket and restores it into a scratch database (`pgtool offsite-verify`).
- **Two guards outside the code** (owner, reply 448). The cap above limits only our own uploads; a stolen token could still fill the bucket past 10 GB, and the lock would keep that for 30 days. So: (1) the token `cinder-backups-vps` is limited by **Client IP Address Filtering** to the VPS addresses, IPv4 and IPv6 (Cloudflare → R2 → Manage API Tokens → the token → Edit). **If the VPS address changes (new server, released static IP), update that filter first**: otherwise every upload fails and `backup` turns unhealthy. (2) A **Budget Alert** (R2 → Overview → Billing Dashboard → Add Budget Alert, $1) mails the account address as soon as anything is billed.
- **The 10 GB cap.** R2 is free up to 10 GB and has no hard limit of its own (past it, Cloudflare bills). Before every upload `pgtool` asks the bucket for its size (`rclone size`, the whole bucket); if that plus what this run would send is over `R2_MAX_BYTES` (8 GB, GB = 10^9 bytes), **nothing is uploaded** and `backup` turns unhealthy. The bucket lock means nothing can be deleted sooner, so the cap stops uploads instead. A size it cannot read also stops the upload. Earlier signals, with uploads still going: the bucket is over `R2_WARN_BYTES` (5 GB), or the forecast, newest dump × dumps kept (48 × 31 + 90), is over the cap. Local dumps and the PC copy are never affected. Two uploads at the same moment (a manual `pgtool offsite` during a scheduled one) could each pass the check: at most one more batch, which the 2 GB margin covers. **Where to see it:** **Settings → Backups** (admin only): status, bucket size against the cap, forecast; `docker compose exec backup pgtool health` always prints `R2: <used> of cap 8.00 GB …`; the same line is in `docker compose logs backup` after each upload; Cloudflare shows it with a delay under R2 → `cinder-backups` → Metrics.
- **The owner's PC.** `scripts\pull-backups.ps1 -Install` (once) schedules a daily copy at 09:10 and at sign-in (only while the owner is signed in) into `backups-vps\`: the newest dump and the first one of each of the last 8 days, kept 30 days. After every run, also a failed one: when the newest copy there is older than 26 hours by the time in its name (the VPS stopped dumping, or the copy keeps failing), a warning window opens on the PC. Test: `powershell -File scripts\test-backup-freshness.ps1`. It uses the key `~\.ssh\cinder_backup_pull`, which can do nothing on the server but receive that copy, and `BACKUP_PULL_FROM=backup-pull@<ip>` in the PC's `.env`. Its log is `backups-vps\pull.log`.

Restore a copy from elsewhere by putting the file into `./backups` and running `restore` below.

```sh
docker compose exec backup pgtool dump                 # make a dump now
docker compose exec backup pgtool list
docker compose exec backup pgtool verify bar-20261125-040000.dump   # restore into a scratch database, show row counts, drop it
docker compose exec backup pgtool health               # why the service is unhealthy
docker compose exec backup pgtool offsite-verify       # restore the newest dump from R2 into a scratch database
```

Restore (replaces the live data; the current database is kept under a `bar_before_<time>` name until you drop it):

```sh
docker compose stop backend
docker compose exec backup pgtool restore bar-20261125-040000.dump --yes
docker compose start backend
```

Once a week, run `docker compose ps`: the `backup` service turns **unhealthy** when no dump has succeeded for three intervals (26 hours for a daily dump), when the copy to R2 is failing or has not succeeded for that long, when the monthly restore from R2 failed, or when R2 is near or at its size cap. `docker compose exec backup pgtool health` says which. Every check also writes `./backup-status/` (`backup.env`: whole numbers only; `problem.txt`: the reason, with the R2 account id masked), which the backend mounts read-only for **Settings → Backups**; three missed checks (30 min) show there as "not reporting".

`verify` and `restore` print row counts and `balance_mismatches`, which must be 0.
