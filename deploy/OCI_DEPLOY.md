# Deploying Libre-Library on Oracle Cloud Always Free (OCI)

This runbook deploys **Libre-Library** on an **Oracle Cloud Infrastructure (OCI) Always Free Ampere ARM64 VM** (`2 OCPUs`, `12 GB RAM`, `200 GB Block Storage`, `10 TB/month` egress) with:
- Automatic **Let's Encrypt HTTPS** + HTTP/2 + HTTP/3 via **Caddy** (required for mobile QR camera scanning)
- **Zero raw port 8080 exposure** (app + MongoDB stay inside the private Docker network)
- **HTTPS-only session cookies** (`SESSION_HTTPS_ONLY=true`) and **spoof-proof reverse-proxy IP throttling** (`FORWARDED_ALLOW_IPS`)
- **Configurable OCI monthly budget alerts** (start at **`$1`**, or adjust anytime to **`$3`** or any amount)
- **Automated daily rolling backups** (`tools/backup.py`)

---

## Step 1 — Set Up Your Configurable OCI Budget Alert FIRST (`$1` or `$3`)

Before creating any VM—especially if you upgrade to Pay-As-You-Go (PAYG) to unlock instant ARM capacity while staying within Always Free limits—configure a **Root Tenancy Budget** so Oracle emails you immediately if even a cent of paid usage occurs.

### Option A: 1-Command Setup via OCI Cloud Shell (Fastest)
1. Sign in to [cloud.oracle.com](https://cloud.oracle.com) and click the **Cloud Shell (`>_`)** icon in the top-right bar.
2. Upload or paste [`deploy/setup_oci_budget.sh`](setup_oci_budget.sh), then run:
   ```bash
   chmod +x setup_oci_budget.sh
   # Start with a strict $1/month alert cap (warns at $0.50 actual & $1.00 forecast/actual):
   ./setup_oci_budget.sh 1 your-email@example.com

   # Want to raise or adjust the cap to $3/month anytime later? Re-run the same command:
   ./setup_oci_budget.sh 3 your-email@example.com
   ```

### Option B: Manual Setup in OCI Console GUI
1. Open **Billing & Cost Management → Cost Management → Budgets → Create Budget**.
2. Set:
   - **Target Type:** `Compartment` → select your **Root Tenancy**.
   - **Name:** `libre-library-monthly-cap`
   - **Budget Amount:** `1` (for **`$1`**) or `3` (for **`$3`**) — you can edit this number anytime under **Budgets → Edit**.
   - **Schedule:** `Monthly` (reset day `1`).
3. Add **Alert Rules**:
   - **Rule 1:** `Actual Spend` → `50%` of budget → your email (early warning at `$0.50` or `$1.50`).
   - **Rule 2:** `Forecasted Spend` → `100%` of budget → your email.
   - **Rule 3:** `Actual Spend` → `100%` of budget → your email.

### Always-Free Guardrail Checklist (Stay `$0.00/month`)
| Resource | Always-Free Limit | What to Choose for Libre-Library |
| :--- | :--- | :--- |
| **Compute (ARM)** | **2 OCPUs + 12 GB RAM** (`VM.Standard.A1.Flex`) | 1 VM with **2 OCPUs, 12 GB RAM** (label shows *Always Free Eligible*) |
| **Boot / Block Volume** | **200 GB total** at **10 VPU (Balanced)** | **100 GB** boot volume (leave VPU slider at default `10` — never raise above 10!) |
| **Outbound Egress** | **10 TB / month** | Standard public IPv4 (1 ephemeral/reserved IP on the VM is free) |
| **Load Balancer** | Do **not** add OCI Load Balancer | Use **Caddy** inside Docker on the VM (`$0`) |

---

## Step 2 — Provision & Harden the Ubuntu 24.04 ARM64 VM

1. In OCI Console → **Compute → Instances → Create Instance**:
   - **Name:** `libre-library-oci`
   - **Image:** `Canonical Ubuntu 24.04 Minimal aarch64` (or standard Ubuntu 24.04 ARM64)
   - **Shape:** `Ampere` → **`VM.Standard.A1.Flex`** → **2 OCPUs**, **12 GB RAM**
   - **Boot Volume:** Check *Specify a custom boot volume size* → **100 GB** (VPU = `10`)
   - **SSH Key:** Download the private key (`.key`) or paste your public key.
2. **Open HTTPS/HTTP in OCI VCN Security List**:
   - Go to **Networking → Virtual Cloud Networks → your VCN → Public Subnet → Default Security List → Add Ingress Rules**:
     - `0.0.0.0/0` TCP destination port **`80`** (HTTP → HTTPS redirect & Let's Encrypt)
     - `0.0.0.0/0` TCP destination port **`443`** (HTTPS)
     - `0.0.0.0/0` UDP destination port **`443`** (HTTP/3 QUIC for fast mobile loading)
     - *(Recommended)* Restrict port `22` (SSH) to your own IP instead of `0.0.0.0/0`.
     - **Do NOT open port `8080` or `27017`.**
3. **SSH into the VM and harden OS + firewall + 4 GB swap**:
   ```bash
   ssh -i your-oci-key.key ubuntu@<YOUR_OCI_PUBLIC_IP>

   # System updates, firewall & SSH brute-force protection
   sudo apt-get update && sudo apt-get upgrade -y
   sudo apt-get install -y ufw fail2ban git curl openssl ca-certificates

   # OCI Ubuntu images use iptables rules by default; align UFW cleanly
   sudo ufw default deny incoming
   sudo ufw default allow outgoing
   sudo ufw allow 22/tcp
   sudo ufw allow 80/tcp
   sudo ufw allow 443/tcp
   sudo ufw allow 443/udp
   sudo ufw --force enable

   # Add 4 GB swapfile as an OOM safety cushion during initial builds/OCR spikes
   sudo fallocate -l 4G /swapfile
   sudo chmod 600 /swapfile
   sudo mkswap /swapfile
   sudo swapon /swapfile
   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
   ```

---

## Step 3 — Point a Free HTTPS Domain to Your VM

Mobile browsers require **HTTPS** for the **QR Attendance camera scanner**. Pick either zero-cost option:
- **Zero-account instant option (`sslip.io`):** Replace dots in your VM IP with dashes, e.g. `129-150-10-20.sslip.io`. No signup required.
- **Clean free subdomain (`DuckDNS`):** Create a free domain at [duckdns.org](https://www.duckdns.org) (e.g., `librelibrary.duckdns.org`) and point it to `<YOUR_OCI_PUBLIC_IP>`.

---

## Step 4 — Install Docker, Configure `.env` & Launch

```bash
# 1. Install official Docker Engine + Compose plugin
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
newgrp docker

# 2. Clone Libre-Library
sudo mkdir -p /opt/libre-library && sudo chown "$USER:$USER" /opt/libre-library
git clone https://github.com/K1ezy/Kieser-s-Libre-Library.git /opt/libre-library
cd /opt/libre-library

# 3. Create production .env with generated strong secrets
cp deploy/env.oci.example .env
chmod 600 .env
echo "Generated MONGO_ROOT_PASSWORD: $(openssl rand -hex 32)"
echo "Generated SECRET_KEY:          $(openssl rand -hex 32)"
nano .env   # Set SITE_ADDRESS, MONGO_ROOT_PASSWORD, SECRET_KEY, and AI_PROVIDER

# 4. Launch MongoDB + Libre-Library + Caddy (first ARM build compiles llama-cpp-python: ~6-10 min)
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml logs -f libre-library caddy
```

### Pre-Download Offline Embeddings & Local Qwen Model (Inside Container)
```bash
# Download all-MiniLM-L6-v2 offline embeddings
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml \
  exec libre-library python download_model.py

# Create your first admin account (if starting fresh instead of restoring a backup)
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml \
  exec libre-library python tools/bootstrap_admin.py
```

---

## Step 5 — Migrate Your Local Windows Library & Enable Daily Backups

On your **Windows PC**:
```powershell
.venv\Scripts\python.exe tools/backup.py --backup
# Copy the newest backups\backup_<timestamp> folder to your OCI VM:
scp -i your-oci-key.key -r backups\backup_<timestamp> ubuntu@<YOUR_OCI_PUBLIC_IP>:/opt/libre-library/backups/
```

On the **OCI VM**:
```bash
cd /opt/libre-library
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml \
  exec libre-library python tools/backup.py --restore backups/backup_<timestamp>
```

Enable **automated daily backups (2:30 AM UTC, 7-day rolling retention)**:
```bash
chmod +x /opt/libre-library/deploy/oci_backup_cron.sh
(crontab -l 2>/dev/null; echo "30 2 * * * /opt/libre-library/deploy/oci_backup_cron.sh >> /var/log/libre-backup.log 2>&1") | crontab -
```

---

## Step 6 — Post-Deploy Verification Checklist

1. **HTTPS & Health Check:** `curl -fsS https://<SITE_ADDRESS>/healthz` → `{"status":"ok",...}`
2. **Port Isolation:** Confirm `http://<YOUR_OCI_PUBLIC_IP>:8080` times out (blocked by firewall & Compose `!reset []`).
3. **Cookie & Security Headers:** `curl -sI https://<SITE_ADDRESS>/login` shows `strict-transport-security`, `x-content-type-options: nosniff`, `x-frame-options: SAMEORIGIN`, and `permissions-policy: camera=(self)`.
4. **Mobile Smoke Test (over cellular data):** Sign in, open an EPUB in Universal Reader, verify **QR Attendance** camera permission works over HTTPS, test **Inspect ID**, and send a query to **TARS AI**.
5. **Persistence Test:** Run `docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml restart` and confirm accounts, books, progress, and telemetry survive intact.
