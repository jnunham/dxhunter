# DX Hunter

A single-operator, receive-only DXCC hunting console for W8JLN. FastAPI serves a local JavaScript dashboard and runs three input adapters. SQLite holds settings, profiles, receiver references, recent spots and the last complete Wavelog snapshot. The browser polls every five seconds. The dashboard starts with real empty states until data arrives.

## Install on the BeeLink

Use the supplied **dxhunter.bundle**. It contains the complete Git repository and runs without a Git hosting account. The server needs Git, Python 3, OpenSSL, iproute2, util-linux, Docker Engine and Docker Compose with `up --wait` support. The first build needs outbound access to Docker Hub and PyPI. The installer uses your existing Docker installation. For a server without Docker, see the [official Ubuntu installation instructions](https://docs.docker.com/engine/install/ubuntu/).

From PowerShell in the folder containing the bundle, copy and paste:

```powershell
$sshUser = Read-Host 'Ubuntu SSH username'
scp ./dxhunter.bundle "${sshUser}@192.168.0.254:dxhunter.bundle"
ssh -t "${sshUser}@192.168.0.254" 'git clone -b main ~/dxhunter.bundle ~/dxhunter-source && sudo bash ~/dxhunter-source/install.sh'
```

If the bundle is already in your Ubuntu home directory:

```bash
git clone -b main ~/dxhunter.bundle ~/dxhunter-source
sudo bash ~/dxhunter-source/install.sh
sudo cat /opt/homelab/dxhunter/secrets/admin.password
```

Open **https://192.168.0.254:8096**. Compare the self-signed certificate's SHA-256 fingerprint with the installer output on your trusted LAN, then sign in as **admin** using the generated password. The server stores a separate TLS key, API encryption key and admin password in a root-controlled directory mounted read-only for the app. Browser requests use HTTPS. The supplied Wavelog URL uses HTTP on your LAN, including for the API key. A local HTTPS Wavelog URL with a trusted certificate can be entered in Station settings.

Installation creates its own Compose project, `dxhunter`, and files under `/opt/homelab/dxhunter`. It checks TCP 8096 and UDP 2237 before a new installation. Compose also enforces port availability at startup. It uses its own bridge network and an unprivileged container. DXClusterAPI on 8095, Wavelog on 8086, Frigate and Uptime Kuma require no changes.

## First session

1. Open **Station settings**. Enter your operating grid and a Wavelog **read-only** key for the logbook owner. Keep the supplied Wavelog URL unless the service uses another base path. Save.
2. Check **Last complete sync**, the QSO count, and every station name and ID displayed on the dashboard. Wavelog can restrict discovery to the active logbook. If an authorized location is missing, enter its numeric ID under **Additional Wavelog station IDs**. Include locations belonging to the award account you intend to hunt. The app unions all returned and additional locations, including inactive profiles. Use **Excluded station IDs** for locations belonging to another operator or DXCC award account.
3. To receive your local decodes, enter the IPv4 address of the WSJT-X computer. In WSJT-X **Settings → Reporting**, send UDP messages to **192.168.0.254**, port **2237**. If the primary destination already serves another application, use WSJT-X's secondary UDP server where your version supports it, or an existing packet relay that forwards both Status and Decode. Configure DX Hunter with the actual packet sender's IP. Status must identify W8JLN. The receiver sends no control commands.
4. The cluster login defaults to **W8JLN-9**. Choose a distinct SSID in Station settings if another client already uses it. **Feeds** controls connections. **Filters → Sources** controls the table.
5. Select a hunting profile. The starting selection is ATNO, FT8/FT4, 40/30/20/17/15/12/10/6 metres, ten minutes, with no geography restriction. **Apply filters** takes effect immediately. **Save named profile** stores a reusable selection. Loading a saved profile lets you review and apply it. Use **Enable audio** once in an open dashboard tab.

## What the counts mean

| Profile | A spot qualifies when |
|---|---|
| ATNO | Its current DXCC ID has no eligible QSO anywhere in the synchronized locations. |
| All-time unconfirmed | Its entity has no received paper or LoTW confirmation on any band or mode. This includes never-worked entities. |
| Digital DXCC needed | The spot is digital and its entity has no confirmed digital contact on any band. |
| Band-specific DXCC needed | Its entity has no confirmed contact in any mode on the spot's band. |
| All spots | Award status imposes no restriction. The selected radio and receiver filters still apply. |

A confirmed 40 m SSB contact removes that entity from ATNO and all-time unconfirmed when it appears on 20 m FT8. It can still qualify for digital or 20 m hunting. Worked includes confirmed. Unconfirmed equals worked minus confirmed. ATNO equals current catalog entities minus worked current entities. The first-100 meter uses confirmed current entities. These are logbook-based hunting statistics. Formal ARRL adjudication, credit applications and operating-location eligibility are outside the calculation.

Paper QSL or LoTW received flags Y or V count as confirmation. An eQSL alone does not. SWL, explicitly incomplete/NIL contacts and DXCC 0 do not count. A missing numeric DXCC stops publication and surfaces a sync error. Digital classification uses ADIF data modes and their submodes, including legacy PSK31 and MFSK/FT4. The entity catalog ships with 340 current entries. Deleted entities are outside the displayed totals. Each release pins its catalog and Big CTY exception data. Exact callsign exceptions take precedence over longest-prefix matches. Unresolved portable calls require a verified **DXCC callsign override** for award hunting.

## Receiver geography and diagnostics

- RBN rows use reported skimmer grids from the RBN node directory. DX Hunter refreshes the directory hourly, accepts nodes listed in the past 24 hours, and expires the directory after 24 hours without a refresh. The publisher exposes the directory as an HTML table. A format change appears in reference diagnostics.
- Traditional cluster comments and trailing grids can refer to the DX station. Add a **verified receiver directory** entry for the exact spotter when its operating position is known. Manual receiver grids take precedence over the RBN directory. Local UDP decodes use the Status message's **DE grid**, with the configured home grid as fallback.
- Region and radius use the Maidenhead cell centre. Michigan, Ohio, Indiana, Illinois, Wisconsin and Ontario use Natural Earth admin-1 polygons. A coarse grid straddling a border can place the centre on the other side. Enter a finer verified grid or a verified region in the receiver directory. Manual region codes use ISO subdivisions, e.g. US-MI and CA-ON. Global country/continent/CQ filters use published RBN station metadata or operator-verified receiver metadata. The six local polygons also supply country and continent. Unknown attributes fail the corresponding active filter.
- **RX distance** is home grid to receiving station in kilometres. Unknown location remains visible with unrestricted geography. Allowlisted receivers must still pass geography. Blocklists take precedence.
- The pipeline evaluates each raw report against age, radio, receiver and award filters, then groups eligible rows by callsign/band/mode. A fresh, eligible local WSJT-X decode wins over a remote report. The next tie-breaker is recency.
- **Diagnostics** lists reasons and lets you search a retained spot by ID, DX callsign or spotter. Decisions are recalculated under the current filters. A report may have multiple reasons. Unknown-location counts include eligible rows. Decoder-level rejections have separate counters and recent examples.
- Retention is bounded to 12,000 raw reports. The dashboard displays up to 250 opportunities. Inspection paginates the retained reports. Source parser counters cover the current process lifetime. New reports are committed in batches every three seconds or 500 spots. A power loss can discard an uncommitted batch.

## Integrations and verification

| System | Contract used | Verification on November 30, 2026 |
|---|---|---|
| Wavelog | GET station_info with a path key. POST get_contacts_adif with key, station_id, fetchfromid and limit. One station per cursor. | Checked documentation and controller implementation. The configured LAN service returned HTTP 401 without a key. Authenticated station coverage, real export contents and W8JLN totals require the operator's key. |
| RBN digital | TCP telnet.reversebeacon.net:7001, callsign login, DX cluster lines. | Observed the prompt and live FT8 reports. Verified the skimmer suffix, frequency, SNR and UTC time against live traffic. |
| WA9PIE-2 | TCP hrd.wa9pie.net:8000, callsign login, DXSpider spot lines. | Observed a successful login and a live DX line with two trailing bell bytes. The parser accepts the bells and preserves unknown mode when a comment has no explicit mode. |
| WSJT-X | Big-endian Qt stream, schemas 2/3, Status type 1 and Decode type 2, matched by sender endpoint and instance ID. | Tested binary fixtures including dial plus audio offset, replay rejection, wrong sender and Status ordering. A live packet from your radio PC was unavailable. |
| LoTW | ARRL callsign/date/time CSV, refreshed weekly and cached. | Retrieved and parsed the live directory. The filter means the callsign appears in the upload list. It makes no prediction about a future confirmation. |
| PSK Reporter | Evaluated the documented callsign query and retrieval limits. | The publisher recommends at least five minutes between requests. Callsign-scoped retrieval cannot supply a continuous regional hunt. This release sends zero PSK Reporter requests. |
| Existing DXClusterAPI | Separate service at port 8095. | No dependency or guessed endpoint. The application receives its required feeds directly. |

RBN describes its relay as intended primarily for downstream clusters. Disable the RBN connection in Station settings if your operating arrangement uses WA9PIE-2 and local UDP only. Traditional spots are accorded the mode explicitly reported in the comment. DX Hunter does not infer FT8 from dial frequency alone.

The sync builds a complete snapshot off the web event loop and swaps it into SQLite in one transaction. It repeats hourly to pick up old confirmations, edits and deletions. Each station starts at cursor zero. Only a verified successful zero-count page terminates that station. An advancing cursor, complete ADIF records and matching record counts are required. A failure preserves the last complete snapshot and displays its timestamp. A new station scope starts with unavailable totals. Failures retry after 15 minutes. **Sync logbook** requests an immediate refresh. Audio requires a current sync, an award hunting profile, and a newly visible entity (entity/band in band hunting).

**Primary references**

- [Wavelog API documentation](https://docs.wavelog.org/developer/api/) and [controller source](https://github.com/wavelog/wavelog/blob/master/application/controllers/Api.php)
- [RBN telnet service](https://beta.reversebeacon.net/pages/Telnet%2Bservers%2B30) and [node directory](https://beta.reversebeacon.net/nodes/)
- [WA9PIE-2 operator information](https://www.wa9pie.net/home/dxing-resources/wa9pie-2-dx-cluster)
- [WSJT-X reporting settings](https://wsjt.sourceforge.io/wsjtx-main_en.html) and [NetworkMessage.hpp](https://sourceforge.net/p/wsjt/wsjtx/ci/master/tree/Network/NetworkMessage.hpp)
- [PSK Reporter developer guidance](https://pskreporter.info/pskdev.html) and [ARRL LoTW activity export](https://lotw.arrl.org/lotw-help/developer-query-lotw-users/)
- [Big CTY, November 26, 2026 edition](https://www.country-files.com/big-cty/), [DXCC JSON source revision](https://github.com/k0swe/dxcc-json/tree/d9b36ad02e212ae2d2207422ffc5a373bfb67a26), [Natural Earth admin-1, public domain](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-admin-1-states-provinces/) and [ADIF 3.1.8](https://adif.org/318/ADIF_318.htm). Redistribution notices for Big CTY and DXCC JSON are in the app directory.

## Operations

```bash
cd /opt/homelab/dxhunter/src
sudo docker compose ps
sudo docker compose logs --tail=100 hunter
curl -ksS https://127.0.0.1:8096/healthz
sudo bash backup.sh
```

Health checks exercise HTTP, SQLite and worker liveness. The dashboard shows upstream availability separately. Feed connections retry with capped exponential backoff and jitter. Operational events are JSON on stdout. Docker log rotation and retained spot limits bound disk use. A single worker owns input sockets; run one replica.

**Backup.** The command above creates a root-readable archive in `/opt/homelab/dxhunter/backups`. It includes a consistent online SQLite backup, the Git source bundle, TLS secrets and the encryption key required to read the stored API credential. Store the archive privately, preferably on separate encrypted storage. Backup includes all reports committed at backup time.

**Upgrade.** Copy the next release bundle to your Ubuntu home as `dxhunter-next.bundle`, then run:

```bash
sudo bash /opt/homelab/dxhunter/src/upgrade.sh "$HOME/dxhunter-next.bundle"
```

The script verifies the bundle, requires a clean source tree and descendant commit, backs up, then rebuilds only this Compose project. If startup fails it attempts to restart the previous source. Preserve the pre-upgrade backup for database recovery.

**Restore on a replacement host.** Copy a trusted backup archive to `~/dxhunter-backup.tar.gz`. Use a host with Docker and a free installation directory. The commands stop if the destination already exists.

```bash
sudo bash -s -- "$HOME/dxhunter-backup.tar.gz" <<'RESTORE'
set -euo pipefail
umask 077
base=/opt/homelab/dxhunter
test ! -e "$base"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
tar -C "$tmp" -xzf "$1"
python3 -c 'import sqlite3,sys; assert sqlite3.connect(sys.argv[1]).execute("pragma integrity_check").fetchone()==("ok",)' "$tmp/hunter.sqlite"
install -d -m 0755 "$base"
touch "$base/.dxhunter-install"
(umask 022; git clone "$tmp/source.bundle" "$base/src")
install -d -m 0700 -o 10001 -g 10001 "$base/data"
install -m 0600 -o 10001 -g 10001 "$tmp/hunter.sqlite" "$base/data/hunter.sqlite"
cp -a "$tmp/secrets" "$base/secrets"
bash "$base/src/install.sh"
RESTORE
```

A restore on the original machine requires moving its existing DX Hunter installation aside after stopping that project's container. Keep both the previous directory and backup until restored data has been verified. If the replacement host uses a different address, update the WSJT-X destination and station URL through the UI as needed.

## Troubleshooting

| Symptom | Check |
|---|---|
| No award totals | Check the Wavelog read key, base URL and displayed sync state. HTTP 401 means the account or key cannot read the requested resource. HTTP 429 means Wavelog's rate limit was reached. A missing DXCC or ADIF count mismatch stops publication. |
| Fewer QSOs than expected | Compare every displayed station ID with the Wavelog locations that should count. Include additional authorized IDs in Station settings. |
| Local decodes missing | Check the UDP destination, sender IP, DE callsign and UDP 2237. Inspect parser diagnostics. Fresh Status and Decode messages must reach the same listener. Unsupported/free-text/replayed/low-confidence decodes are skipped. |
| Region filter removes a station | Search for its exact spotter in Diagnostics. Add its verified receiving grid and relevant metadata. DX grids in comments provide no receiver location evidence. |
| Traditional cluster looks quiet | Try **All spots** and enable **Unknown** mode. Traditional comments frequently omit digital mode or SNR. A minimum SNR excludes missing measurements. |
| LoTW filter hides everything | Inspect reference status. The first load requires outbound HTTPS to ARRL. Cached data survives outages. |
| Browser cannot connect | Use HTTPS on 8096, inspect Compose health, and check LAN firewall rules. For installation collisions, identify the existing port owner before changing anything. |
| Alerts silent | Enable audio in the current browser tab. Existing opportunities are silent when audio first starts. Check sync status and browser audio permissions. |
| Lost admin password | Run `sudo cat /opt/homelab/dxhunter/secrets/admin.password` on the BeeLink. |
| Expiring LAN certificate | Stop only the DX Hunter Compose project, move its tls.crt and tls.key to a private backup, then rerun `sudo bash /opt/homelab/dxhunter/src/install.sh`. Verify the new fingerprint. |

## Developer tests

From the repository on Python 3.12:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-test.txt
.venv/bin/python -m unittest discover -s tests -v
docker compose config --quiet
```

The tests use synthetic logbooks, binary datagrams and temporary SQLite databases. They need no credentials or external services. The release was exercised with a real browser at desktop and 390 px width, including profile saving, receiver editing and spot inspection. Compose configuration was validated with Docker Compose. Container build/start, Ubuntu install/backup/restore and sustained N95 performance require host validation. No deployment was performed on the BeeLink.

