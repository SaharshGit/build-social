# How BuildSocial is deployed

A record of how production was set up on Google Cloud, step by step: what each piece is, why it's there, the
exact command, and how to check it. Read it top to bottom once; after that, use it to look things up or to
rebuild the setup from scratch.

The app itself (containers, images, Caddy, backups) is described in the README's "Deploying" section. This
document is about the **cloud side**: the machine it runs on and everything around it.

## The big picture

```
visitor ── https://buildsocial.adec.in ──▶ DNS at GoDaddy: buildsocial → 34.14.167.152
                                               │
                         Google Cloud project "buildsocial" (Mumbai, asia-south1)
                         ┌─────────────────────▼──────────────────────────────┐
                         │ firewall: only 80/443 open to the world            │
                         │ buildsocial-vm (e2-medium, Debian 13)              │
                         │   Docker: caddy, api, worker, postgres (+ migrate) │
                         │   data disk buildsocial-data: database, certificates│
                         └──────┬───────────────────────────────┬─────────────┘
                                │ identity: buildsocial-server   │
                     bucket buildsocial-prod-…           Secret Manager: the settings
                     (uploads, images, backups)          Cloud Logging / Monitoring
```

| Thing | Name | Notes |
|---|---|---|
| Project | `buildsocial` (ID `gen-lang-client-0983313359`) | made by AI Studio for the Gemini key, renamed; IDs can't change |
| Region / zone | `asia-south1` / `asia-south1-a` | Mumbai |
| Server | `buildsocial-vm` | e2-medium: 2 vCPU, 4 GB; Debian 13 |
| Data disk | `buildsocial-data` | 30 GB, mounted at `/mnt/data`, holds Docker's data |
| Static IP | `buildsocial-ip` = `34.14.167.152` | the DNS record points here |
| Server identity | `buildsocial-server@gen-lang-client-0983313359.iam.gserviceaccount.com` | service account |
| Bucket | `gs://buildsocial-prod-0983313359` | files and database backups |
| Domain | `buildsocial.adec.in` | adec.in is registered at GoDaddy; DNS stays there |

**Cost** (Mumbai, approximate, paid from the billing account's welcome credit while it lasts): VM about
₹2,450/month, disks about ₹500, static IP about ₹310, bucket a few rupees. About ₹3,300/month in all. A budget
alert, `buildsocial-monthly` (₹3,000; emails at 50/90/100%), watches it. It only warns; it never stops anything.

## Before the cloud: accounts

1. **Domain safety (GoDaddy).** 2-step verification on the account, Domain Lock on, auto-renew on, privacy
   "limited" (WHOIS shows only state and country). Losing the domain is the easiest way to lose the site.
2. **Budget alert (Billing → Budgets & alerts).** "Promotions and others" is *unticked*, so the welcome credit
   isn't subtracted. Otherwise the cost always looks like ₹0 and the alert never fires.
3. **gcloud on the laptop.** The command-line twin of the Cloud console. The same API sits behind both, so
   anything done here also shows up in the console. Installed from Google's apt source, then `gcloud init`
   (sign in, pick the project).

## G2. Turn on the services

Each Google Cloud service is switched off in a new project. Switching one on is free; only what you create
costs money.

```bash
gcloud services enable compute.googleapis.com storage.googleapis.com secretmanager.googleapis.com \
  iap.googleapis.com logging.googleapis.com monitoring.googleapis.com
```

Check: `gcloud services list --enabled`

## G3. The server's identity (service account)

The programs on the server need to use the bucket, read the settings and write logs. Instead of a key file on
the server (which could leak), the VM *is* a Google identity: a **service account**. Google gives it
short-lived credentials automatically. The rule is **least privilege**: it gets only what it needs.

```bash
PROJECT=gen-lang-client-0983313359
SA=buildsocial-server@$PROJECT.iam.gserviceaccount.com
gcloud iam service-accounts create buildsocial-server --display-name="BuildSocial server (VM)"
gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$SA --role=roles/logging.logWriter --condition=None
gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$SA --role=roles/monitoring.metricWriter --condition=None
```

Why not the default one: GCP's default "Compute Engine service account" usually has **Editor** on the whole
project, so anyone who broke into the server would control the project.

Check: `gcloud projects get-iam-policy $PROJECT --flatten="bindings[].members" --filter="bindings.members:buildsocial-server@" --format="value(bindings.role)"`

## G4. The production bucket

Separate from the bucket the laptop uses, so development never mixes with real users' files.

```bash
BUCKET=buildsocial-prod-0983313359
gcloud storage buckets create gs://$BUCKET --project=$PROJECT --location=asia-south1 \
  --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update gs://$BUCKET --lifecycle-file=deploy/backup-lifecycle.json
gcloud storage buckets add-iam-policy-binding gs://$BUCKET --member=serviceAccount:$SA --role=roles/storage.objectUser
```

- **Mumbai,** next to the server: fast, and transfer between them is free.
- **Uniform access + public access prevention:** permissions are bucket-wide, and nothing can ever be public.
- **Lifecycle rule:** dumps under `backups/` are deleted after 14 days. App files are never touched.
- **objectUser on this bucket only:** the server can read, write, list and delete files, but can't change the
  bucket or its permissions.
- Deleted files are kept 7 days by default ("soft delete"), so a mistake can be undone.

Check: `gcloud storage buckets describe gs://$BUCKET`

## G5. Network: firewall and a fixed IP

New projects come with a `default` network whose rules open **SSH (22) and Remote Desktop (3389) to the whole
internet**. Bots try passwords on those ports around the clock. We deleted both, and opened only what's needed:

```bash
gcloud compute firewall-rules delete default-allow-ssh default-allow-rdp --quiet
gcloud compute firewall-rules create buildsocial-allow-web --network=default --direction=INGRESS --action=ALLOW \
  --rules=tcp:80,tcp:443,udp:443 --source-ranges=0.0.0.0/0 --target-tags=buildsocial-web
gcloud compute firewall-rules create buildsocial-allow-iap-ssh --network=default --direction=INGRESS --action=ALLOW \
  --rules=tcp:22 --source-ranges=35.235.240.0/20 --target-tags=buildsocial-ssh
gcloud compute addresses create buildsocial-ip --region=asia-south1
```

- **Tags:** a rule applies only to VMs with its tag. A future VM without the tags stays closed.
- **SSH through IAP:** `35.235.240.0/20` is Google's Identity-Aware Proxy. `gcloud compute ssh --tunnel-through-iap`
  checks your Google sign-in, then tunnels you in. Nobody else can even reach port 22.
- **Static IP:** a normal VM's IP changes when it restarts, which would break the DNS record. A reserved
  one stays fixed. It costs a bit more while *not* attached to a running VM.

Check: `gcloud compute firewall-rules list` and `gcloud compute addresses list`

## G6. The server and its data disk

```bash
ZONE=asia-south1-a
gcloud compute disks create buildsocial-data --zone=$ZONE --size=30GB --type=pd-balanced
gcloud compute instances create buildsocial-vm \
  --zone=$ZONE --machine-type=e2-medium \
  --image-family=debian-13 --image-project=debian-cloud \
  --boot-disk-size=20GB --boot-disk-type=pd-balanced \
  --disk=name=buildsocial-data,device-name=buildsocial-data,mode=rw,auto-delete=no \
  --address=buildsocial-ip --tags=buildsocial-web,buildsocial-ssh \
  --service-account=$SA --scopes=cloud-platform \
  --metadata=enable-oslogin=TRUE \
  --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring \
  --deletion-protection --labels=app=buildsocial
```

- **Separate data disk, `auto-delete=no`:** the database and certificates live on their own disk. If the VM is
  deleted or rebuilt, this disk survives and can be attached to a new one.
- **`--scopes=cloud-platform`:** the modern setup. IAM roles (G3) decide what the server may do.
- **OS Login:** SSH access follows your Google account. There are no key files to copy around.
- **Shielded VM:** checks that the machine boots only trusted, unmodified software.
- **Deletion protection:** it can't be deleted by accident. Switch it off first:
  `gcloud compute instances update buildsocial-vm --zone=$ZONE --no-deletion-protection`

Getting in: `gcloud compute ssh buildsocial-vm --zone=asia-south1-a --tunnel-through-iap`. The first time, it
creates `~/.ssh/google_compute_engine` on the laptop. The "install NumPy" warning is only a speed tip.

## G7. Setting up the server

Done by [`deploy/server-setup.sh`](../deploy/server-setup.sh). It's safe to run again, and it never formats a
disk that has data:

```bash
gcloud compute scp deploy/server-setup.sh buildsocial-vm:/tmp/ --zone=asia-south1-a --tunnel-through-iap
gcloud compute ssh buildsocial-vm --zone=asia-south1-a --tunnel-through-iap --command='sudo bash /tmp/server-setup.sh'
```

1. **Data disk:** formatted once, mounted at `/mnt/data`, and remounted after reboots. Docker **refuses to start
   without it**. Otherwise it would quietly start on the system disk with an empty database.
2. **Docker settings** (`/etc/docker/daemon.json`): all Docker data at `/mnt/data/docker`, container logs
   capped, and `live-restore` (the site stays up while Docker itself is updated).
3. **Swap:** a 2 GB file, used only when memory is really short (`swappiness=10`).
4. **Docker** from Docker's official apt source, and `git`.
5. **Automatic security updates** (`unattended-upgrades`): Debian's security fixes every night. No automatic
   reboots, so kernel updates wait for a planned restart (`sudo systemctl reboot`).
6. **Google Ops Agent:** system logs and the containers' logs go to **Cloud Logging**, and memory/disk/CPU go to
   **Cloud Monitoring** (console → Logging → Logs Explorer; Monitoring → Dashboards → VM Instances).
7. **`/opt/buildsocial`:** where the code lives. Your user can run `docker` without sudo.

Checked after a reboot: the disk mounted itself, Docker started with its data on it, swap came back, and the
agent was running.

## G8. The settings in Secret Manager

The app's production settings (API keys, database password, domain, bucket, spending limits) are the secret
**`buildsocial-env`**: the contents of `.env.production`. They don't live as a hand-copied file on the server,
on the laptop, or in git.

Done in the console:
1. **Secret Manager → Create secret:** name `buildsocial-env`, value pasted from a file built from the laptop's
   `.env` (which was deleted right after), and **Manually manage locations → asia-south1**.
2. **The secret's Permissions tab → Grant access:** `buildsocial-server` gets **Secret Manager Secret Accessor**
   on *this secret only* (not project-wide).

On the server, [`deploy/fetch-env.sh`](../deploy/fetch-env.sh) downloads it into `/opt/buildsocial/.env.production`
(readable by its owner only), as the server's own identity.

- **Change a setting:** Secret Manager → `buildsocial-env` → **New version**, then on the server
  `deploy/fetch-env.sh` and `docker compose ... up -d`. Earlier versions stay. To go back to one:
  `deploy/fetch-env.sh 1` (a version number).
- **The database password is special:** Postgres keeps the password it first started with. Changing it needs a
  rotation inside Postgres too, not just a new version.
- **Cost:** free (the free tier covers a few secrets and thousands of reads a month).

Check: `gcloud secrets get-iam-policy buildsocial-env` (only `buildsocial-server` as accessor).

## DNS at GoDaddy

adec.in is registered at GoDaddy, and its DNS stays there (Domain Portfolio → adec.in → DNS → DNS Records).
Only `buildsocial` points at Google Cloud. `@` (GoDaddy's parking page) and `www` are left alone, because
adec.in is meant for a later product.

| Type | Name | Value | Why |
|---|---|---|---|
| A | `buildsocial` | `34.14.167.152` (TTL 600 s) | makes buildsocial.adec.in reach the server |
| CAA | `buildsocial` | `0 issue "letsencrypt.org"` | only Let's Encrypt (Caddy's) may issue its certificates |
| TXT | `@` | `v=spf1 -all` | "adec.in sends no email", so fakes fail SPF checks |
| TXT | `_dmarc` | GoDaddy's record, with `p=quarantine` changed to `p=reject` | mail servers reject fake @adec.in mail |

The CAA is only on `buildsocial`, so a future adec.in product can use any certificate authority. When adec.in
needs real email, the SPF and DMARC records change to the email provider's.

Check (from the server; `dig` is in bind9-dnsutils): `dig +short A buildsocial.adec.in @8.8.8.8`

## G9. First deploy (2026-12-24)

On the server, from `main`:

```bash
gcloud compute ssh buildsocial-vm --zone=asia-south1-a --tunnel-through-iap
cd /opt/buildsocial
git clone https://github.com/SaharshGit/build-social.git .    # first time only; later: git pull
deploy/fetch-env.sh
SOURCE_COMMIT=$(git rev-parse --short HEAD) docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```

- The first build takes about 5–10 minutes on the server (Chromium for the image renderer is the slow part).
  To keep it going if the SSH connection drops, run it with `nohup ... > deploy.log 2>&1 &` and watch the log.
- Caddy got the certificate from Let's Encrypt by itself within seconds, once the DNS record pointed here.
  It renews it automatically (the first one is valid until March 2027).
- **Google sign-in** needed `https://buildsocial.adec.in` in the OAuth client's **Authorised JavaScript
  origins**, and `adec.in` under **Google Auth Platform → Branding → Authorised domains**.
- **Who can sign in:**
  - Two settings decide it. The OAuth app is in **Testing** (Google Auth Platform → Audience), so only its
    listed test users get past Google. And secret version 2 sets `BUILDSOCIAL_ALLOWED_EMAILS` to the admin only.
  - To open sign-up to everyone: on Audience, click **Publish app**, then add a secret version with
    `BUILDSOCIAL_ALLOWED_EMAILS=` empty (version 1 already has that), then `deploy/fetch-env.sh` and
    `docker compose ... up -d`.
- The first person to sign in as admin got a new workspace with the Brew House example brand (the database was
  empty, so there was no default workspace to take over).

Check from anywhere: `curl https://buildsocial.adec.in/api/health` should return `{"status":"ok","database":"ok"}`.

## G10. Safety nets (2026-12-24)

Three separate layers. A failure in one doesn't take out the others.

**1. Nightly database backup** ([`deploy/backup.sh`](../deploy/backup.sh), cron on the server):

```bash
crontab -l     # on the server:  15 3 * * * cd /opt/buildsocial && deploy/backup.sh >> $HOME/backup.log 2>&1
```

- The server's clock is UTC, so 03:15 UTC = 08:45 IST.
- It dumps Postgres, checks that the dump can be read, and uploads it to `gs://buildsocial-prod-0983313359/backups/`
  as the server's identity. The bucket's lifecycle rule deletes dumps after 14 days.
- See the results: `tail ~/backup.log` on the server, or `gcloud storage ls -l gs://buildsocial-prod-0983313359/backups/`.
- Restoring is described at the top of the script.

**2. Daily snapshot of the data disk** (the database plus the HTTPS certificates):

```bash
gcloud compute resource-policies create snapshot-schedule buildsocial-daily --region=asia-south1 \
  --daily-schedule --start-time=21:30 --max-retention-days=7 \
  --on-source-disk-delete=keep-auto-snapshots --storage-location=asia-south1
gcloud compute disks add-resource-policies buildsocial-data --resource-policies=buildsocial-daily --zone=asia-south1-a
```

- GCP rounds the start to the hour: snapshots are taken from 21:00 UTC (02:30 IST), within a 4-hour window.
  7 are kept, and they're kept even if the disk is deleted.
- Snapshots store only changes, so they cost a few rupees a month.
- See them: `gcloud compute snapshots list`. Restore by making a new disk from a snapshot
  (`gcloud compute disks create … --source-snapshot=…`) and attaching it in place of `buildsocial-data`.
- Backup vs snapshot: the dump is portable (another server, or Cloud SQL later). The snapshot is the fastest way
  back if the whole disk or server is lost.

**3. Uptime alert** (Cloud Monitoring, created in the console: Monitoring → Uptime checks):

- `buildsocial health` checks `https://buildsocial.adec.in/api/health` every 5 minutes, from several regions.
- The response must contain `"database":"ok"`, so a broken database alerts too.
- The alert policy `buildsocial health uptime failure` emails the "BuildSocial admin email" channel.
- In the console, the email channel and the content check didn't save. They were added afterwards:
  `gcloud beta monitoring channels create --type=email …`, `gcloud alpha monitoring policies update …
  --add-notification-channels=…`, and `gcloud monitoring uptime update … --matcher-content='"database":"ok"'`.
  Check that `gcloud alpha monitoring policies list` shows 1 channel.
- Free within Monitoring's free allowance.

## G11. Live tests (2026-12-24)

All on https://buildsocial.adec.in, signed in as the admin:

| Test | Result |
|---|---|
| Real Google sign-in through Caddy over https | works. The admin lands with the Users page and "no limit". |
| A text post: worker → research (Gemini with web search) → writing (Sarvam, DeepSeek) → review | done, no errors |
| An image post: design → render with Chromium on the server → check | done. `image-1.png` is in the bucket. |
| Files in the production bucket | `research_cache/`, `traces/`, `fonts/`, `brands/…/posts/…/image-1.png`, `backups/` |

The second post reused the saved market research ("Market" step hollow), so it cost nothing.

Found on the way, to fix in the app (not the deployment):
- Cost display mixes ₹ and $. Gemini web searches are counted at the paid rate even inside Google's free 5,000
  a month (one fresh-research run showed ₹6.89; the real cost was about ₹0.35).
- "Create an Instagram post" can pick a text-only format, and a follow-up "add a graphic" can't change it.

## Still to do

- **Step 4 CI/CD:** Cloud Build builds and tests every push to `main`, stores the images in Artifact Registry,
  and deploys them to the server.
