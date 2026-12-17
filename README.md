# DX Hunter

A self-hosted, receive-only DXCC hunting console for amateur radio operators. It watches the Reverse Beacon Network, a traditional DX cluster of your choice and your own WSJT-X, compares every spot against your actual logbook ([Wavelog](https://www.wavelog.org/), ARRL Logbook of the World, or an ADIF file from any logging program), and shows only the DXCC opportunities you still need — filtered by who is actually hearing the DX near you.

It runs as a single Docker container. There are no configuration files to edit: the first time you open it in a browser, a setup wizard asks for your callsign, grid square, where your log comes from, spot sources, WSJT-X computer and the receivers near you that should count.

## Quick start

You need a Linux machine (or anything that runs Docker) on the same network as your radio PC. On Ubuntu/Debian, copy and paste:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/jnunham/dxhunter.git ~/dxhunter
cd ~/dxhunter && bash install.sh
```

`install.sh` will offer to install Docker (using Docker's official script) if it is missing, check that the web port (8096/tcp) and WSJT-X port (2237/udp) are free — asking for different ones if not — then build and start the container and print the address to open, for example `https://<server-ip>:8096`.

Already have Docker and prefer to do it by hand? `docker compose up -d --build` in this folder is all `install.sh` does after its checks.

Your browser will warn about the certificate the first time: DX Hunter makes its own self-signed HTTPS certificate so your password and Wavelog key are encrypted on the network. `install.sh` prints its fingerprint so you can confirm it before accepting.

## The setup wizard

Open the address in a browser. The wizard walks through:

1. **Login** – choose a username and password for the console. (Until this is done, the first person to open the page sets it — so finish setup right after installing.)
2. **Station** – your callsign, grid square (a *Use my location* button fills it in when the browser allows), and the login to use on the cluster/RBN. Use an SSID such as `-9` if another program already logs in with your plain callsign.
3. **Your logbook** – where DX Hunter learns what you've worked and confirmed. Pick one (you can change it later in Station settings):
   - **Wavelog**: your Wavelog address and a **read-only** API key (Wavelog → account menu → *API Keys*). **Test connection** lists every station location the key can see; untick any that belong to another operator or award account. Synced every hour.
   - **ARRL Logbook of the World**: your LoTW website username and password (**Test LoTW login** checks them). Your QSOs are downloaded every 6 hours. Only QSOs you've uploaded to LoTW count, and "confirmed" means confirmed on LoTW (paper QSLs aren't in LoTW). LoTW only reports the DXCC entity of confirmed QSOs, so for the others DX Hunter works it out from the callsign.
   - **ADIF file**: export an `.adi` file from any logging program (Log4OM, N1MM Logger+, HRD, MacLoggerDX, DXKeeper, or WSJT-X's own `wsjtx_log.adi`) and upload it. Upload a fresh export now and then (Station settings → Logbook). QSOs without a DXCC field get one from the callsign; portable calls that can't be placed are counted as skipped.
   - **Not now**: only the *All spots* hunt works until you pick one.

   Whichever you choose, each QSO you log in WSJT-X counts as **worked** straight away (WSJT-X sends a *Logged ADIF* message), so a station you just worked stops showing as needed without waiting for the next sync or upload.
4. **Spot sources** – Reverse Beacon Network, a traditional DX cluster (WA9PIE-2 is offered as a preset; enter any host and port), and your WSJT-X. Enter the IPv4 address of the computer running WSJT-X; if WSJT-X is already sending, its address appears as a one-click button.
5. **Receivers near you** – the nearest active RBN skimmers to your grid, with distances. Count receivers *anywhere*, *within a distance of you*, or *only the skimmers you tick*.
6. **Hunting** – ATNO, all-time unconfirmed, digital DXCC, band-specific DXCC or all spots, plus bands and modes (default 40–6 m, FT8/FT4). Modes are grouped; click a group's name to tick or untick all of it.
7. **Review** – then the dashboard opens and your browser asks for the login you created.

You can run the wizard again any time from **Station settings → Run setup wizard**; it starts with your current settings filled in. Everything else (filters, saved profiles, verified receiver directory, callsign overrides) is in the web interface.

### Pointing WSJT-X at DX Hunter

DX Hunter only listens; it never sends control commands to WSJT-X, and it only uses decodes from a WSJT-X that reports your callsign. There are two ways to connect:

**Multicast (recommended if you also run GridTracker, JTAlert, a logger…).** WSJT-X sends to a group such as `224.0.0.1` or `239.255.0.1` and every program on the network can listen at once. Because multicast can't reach a container on Docker's default network, run this once in the DX Hunter folder (it switches the container to host networking; `install.sh` also asks on first install):

```bash
bash install.sh --multicast
```

Then in the wizard (or Station settings) choose **Multicast group** and enter the same address WSJT-X uses. In WSJT-X 2.5 and newer, check **Settings → Reporting → Outgoing interfaces** includes your network adapter (not only loopback) and **Multicast TTL** is at least 1, or the packets never leave the radio PC. Other programs on the DX Hunter machine can keep listening to the same group and port.

**Unicast.** Set WSJT-X **Settings → Reporting → UDP Server** to the DX Hunter machine's address and port 2237 (or the port you chose at install). If that destination is already taken by another program, use WSJT-X's secondary UDP server where available, or switch everything to multicast. `bash install.sh --unicast` switches back to Docker's default networking.

Optionally restrict DX Hunter to one sender with **Only accept WSJT-X from IPv4**; left blank, any WSJT-X reporting your callsign is accepted. The wizard's *Spot sources* step shows which addresses it is currently receiving from.

## Live opportunities: who heard it, which bands, and your chances

Above the table:

- **Heard** is the quickest way to set how far afield to look. It's a one-click preset that keeps your hunting profile, bands and modes:
  - **Only my radio**: just what your WSJT-X decodes.
  - **Within 500 miles** (recommended): your decodes plus spots heard by skimmers and cluster spotters within 800 km of you.
  - **Anywhere**: every spot, wherever it was heard.

  If you've set other "where it was heard" filters, none of the three is highlighted.
- **Showing: …** under the buttons spells out every filter in force (profile, bands, modes, sources, where it was heard, SNR, age). **Reset to recommended** goes back to: within 500 miles, every band 160–6 m, every mode except Unknown, every source, 10 minutes, and no SNR limit.
- **Heard by** has one switch per source: **My WSJT-X** (stations your own radio decoded), **RBN** (Reverse Beacon Network skimmers) and **DX cluster** (spots posted by people, the only source of phone spots). Turn any combination on or off; it takes effect immediately and is saved like the other filters. Each switch has a light: **green** = spots arrived in the last 10 minutes, **amber** = connected or listening but no spots yet, **red** = reconnecting or failed, **grey** = turned off in Station settings → Feeds. Hover for the details and the time of the last spot.
- **DX cluster spots and where the spotter is**: a cluster spot doesn't say where the person who posted it is, so DX Hunter finds out. That way your region and distance filters work for cluster spots too, and a spot posted from Arkansas doesn't show when you've picked Michigan and Ohio.
  - **US spotters** are looked up on [callook.info](https://callook.info), a free service built on public FCC licence data. Only the spotter's callsign is sent. Each callsign is looked up once and remembered for 30 days.
  - **Being gentle with Callook:** it only looks up spotters of spots that already pass your band, mode and needed-DXCC filters. It makes at most one lookup a second and 300 a day, and pauses for an hour if Callook refuses or fails.
  - **Canadian spotters** are placed from their prefix (VE3 = Ontario), with no lookup.
  - **Cluster-relayed skimmer spots** are placed from the RBN node list.
  - **Spotters that can't be placed** (portable or mobile calls, other countries, not looked up yet) are shown by default. *Filters → Show DX cluster spots from people whose location isn't known* hides them instead.
  - The DX cluster card shows how many spotters are located. *Station settings → Look up where US DX cluster spotters are* turns lookups off.
- **One row per station**: when several sources hear the same station on the same band and mode, the Source column lists all of them (e.g. "DX cluster + RBN").
- **Is anything missing?** The source cards under the table show, for each source, how many spots arrived recently, how many are shown, how many are the same station already shown from another source, and why the rest are hidden (e.g. "21 entity worked on some band or mode"). Hover over a Heard by switch for the same counts.
- **Bands**: click a band to hide or show it. The Filters tab has the same settings plus modes, SNR, receiver geography and more.
- **Modes**: click a group (CW, Phone, WSJT-X, Other digital, Image, Unknown) to hide or show all of it. A group is green when any of its modes is shown (e.g. Phone with only SSB); hover to see which. Clicking a green group hides all of it, clicking a grey one shows all of it, and the Filters tab picks individual modes:
  - CW
  - Phone: SSB, AM, FM, digital voice (D-STAR, C4FM, DMR, FreeDV, M17)
  - WSJT-X modes: FT8, FT4, JT65, JT9, Q65, MSK144, FST4, JT4
  - Other digital: RTTY, PSK, JS8, Olivia, Contestia, MFSK, Hellschreiber, Domino, Thor, VarAC, Packet, PACTOR
  - Image: SSTV, Fax
  
  **Where each kind of spot comes from.** RBN skimmers are automatic decoders: they hear CW, RTTY, FT8 and FT4, never voice. Phone and image (SSTV) spots only arrive when a person spots them on a **DX cluster**, so turn one on in Station settings (WA9PIE-2 is offered as a preset) if you hunt on phone. Without a cluster, the Phone and Image buttons are shown struck through. Your own WSJT-X adds whatever it decodes (FT8, FT4, JT65, Q65…).

  Modes are read from spot comments (RBN always names one) and from WSJT-X. When a cluster spot doesn't say, DX Hunter guesses from the frequency (FT8/FT4/JS8 calling frequencies, then the band plan's CW and phone segments) and shows the guess with a **?**, e.g. "SSB?". Spots in the shared data sub-bands are left as Unknown rather than guessed.
- **Sort** by newest spot or by best chance.

The **Chance** column estimates how likely you are to work each station from your QTH right now. It looks at spots on the same band over the last 20 minutes:

1. **You decoded it yourself** (WSJT-X): the strongest evidence; a better decode scores higher.
2. **Skimmers within 800 km (about 500 miles) of you hear it**, weighted by how strongly. Skimmers have better antennas than most stations, so a barely-heard signal counts for less.
3. **Your own signal was heard near it**: an RBN skimmer within 2,500 km of the DX's country spotted your call (when you call CQ on CW or FT8). If 1 or 2 is also true, the path is confirmed both ways and it scores higher.
4. **Other stations from the same country are getting through** to skimmers near you, even if this one hasn't been heard there yet.

That gives **Good**, **Fair**, **Low** or **No data** (nothing heard on that path). No number is shown, so it can't be mistaken for a signal report. Hover over a value to see the reasons. It can't see pile-ups, the DX's antenna or whether they're listening split, so treat it as "worth calling now", not a guarantee. It needs your grid square in Station settings.

## Settings explained

The same explanations appear next to each setting in the app.

### Filters

A spot must pass every filter that is set. Anything left blank (or with nothing ticked) doesn't filter at all. The quick buttons on the dashboard change the same settings.

**1 · What you're hunting**

| Setting | What it does |
|---|---|
| Hunting profile | **ATNO**: countries you've never worked. **All-time unconfirmed**: countries you've never confirmed. **Digital DXCC needed**: digital spots of countries not confirmed on a digital mode. **Band-specific DXCC needed**: countries not confirmed on the spotted band. **All spots**: everything, needed or not. |
| Saved filter sets | Load a set of filters saved with *Save as filter set* (e.g. one for contests, one for 6 m). |
| Only stations that use LoTW | Hides stations that haven't uploaded to LoTW recently. |

**2 · Which spots to show**

| Setting | What it does |
|---|---|
| Bands | Spots on unticked bands are hidden. |
| Modes | Grouped as CW, Phone, WSJT-X, Other digital, Image, Unknown; click a group name to tick or untick all of it. "Unknown" is for spots whose mode couldn't be told. |
| Heard by | Which sources to show: My WSJT-X (your own decodes), RBN (automatic skimmers: CW, RTTY, FT8, FT4), DX cluster (spots posted by people, the only source of phone spots). |
| Maximum age | Spots older than this many seconds disappear (600 = 10 minutes). |
| Minimum SNR | Hide spots heard weaker than this. FT8 runs about -24 to +10 dB; RBN CW is dB above the noise. |

**3 · Where the spot was heard**

These are about the **station that heard the spot** (skimmer, cluster spotter or your WSJT-X), *not* the DX station. They keep spots that were heard near you, since what's heard near you is what you can likely work. Your own WSJT-X decodes always pass them: you heard those yourself. A receiver placed by its grid in one of the built-in regions (MI, OH, IN, IL, WI, Ontario) is CQ zone 4.

| Setting | What it does |
|---|---|
| Distance from you | Only spots heard within this many km of your grid (800 km ≈ 500 miles). |
| Show cluster spots from people who can't be placed | Most US cluster spotters are located automatically; portable, mobile and foreign ones can't be. Ticked, their spots still show; unticked, they're hidden whenever a filter in this section is set. |
| Regions | Only spots heard in these states or provinces. |
| Continents | Only spots heard on these continents. **Not** the DX station's continent. Usually unnecessary if you picked regions. |
| Countries / CQ zones | Only spots heard in these countries (ISO codes, e.g. US, CA) or CQ zones. |
| Only these spotters | Only spots from these skimmers or people. |
| Never these spotters | Hide spots from these skimmers or people. |

### Station settings

| Setting | What it does |
|---|---|
| Station callsign / grid | You, and where you operate from (6-character grid is best); used for distances and the Chance column. |
| Cluster login | What DX Hunter logs in to the DX cluster as; add -1 to -15 (W8JLN-9) so it doesn't clash with another program. |
| DX cluster host / port | The cluster's address and port (often 7300, 7373 or 8000). |
| Logbook | Where your log comes from: Wavelog, LoTW, an ADIF file, or none. |
| Wavelog additional / excluded station IDs | Which Wavelog station locations count. Exclude other operators' or clubs'; your own operations anywhere in the same country count for DXCC. |
| WSJT-X multicast group | Must match WSJT-X's UDP Server setting when it's multicast (224.x to 239.x); blank if WSJT-X sends straight to this machine. |
| Multicast listen interface | Only for machines with several network connections. Usually blank. |
| Only accept WSJT-X from | The WSJT-X computer's address; give it a DHCP reservation so it can't change. |
| Feeds | Which sources DX Hunter connects to at all. |
| Look up where US DX cluster spotters are | Places cluster spotters via callook.info so the "where it was heard" filters work for them. |
| Verified receiver directory | Only for a receiver DX Hunter can't place itself (e.g. a local skimmer missing from the RBN list). |
| DXCC callsign overrides | For a callsign put in the wrong country (DXpedition, portable): pick the right one. |
| DXpedition list | Address and key from **DX Needed** ([wavelog-dx-checker](https://github.com/jnunham/wavelog-dx-checker)) › Settings › DX Hunter link. See *DXpeditions* below. |

### DXpeditions

DXpeditions often work away from the usual frequencies (Fox/Hound on 14.090 rather than 14.074, say). DX Hunter handles them like this:

- **Your own WSJT-X** decodes them on any frequency your radio is on, Fox/Hound included.
- **The RBN** can't help: skimmers only decode FT8 on the standard frequencies.
- **The DX cluster** is the main source. A spot comment that mentions Fox/Hound (F/H, FOX, SuperFox) counts as FT8. Without a mode in the comment, DX Hunter guesses from the band plan and marks the guess with "?".
- **With the DXpedition list** (from DX Needed, which reads the weekly ARRL DX Bulletin), spots of the stations in the latest bulletin, during their activity dates, get a **DXPED** tag and go to the top of the list. They're never hidden by the Modes filter when their mode was only guessed or is unknown. The list is read every 3 hours, and straight away when you save the address or key; its status shows under *Reference data* in Inspect. Your hunting profile still decides whether they're needed.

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
- Traditional cluster comments and trailing grids can refer to the DX station, so they aren't used to place the spotter. US cluster spotters are placed from their FCC licence address (callook.info), Canadian ones from their prefix, and relayed skimmers from the RBN directory. Add a **verified receiver directory** entry for anyone else whose operating position is known. Manual receiver grids take precedence over the RBN directory. Local UDP decodes use the Status message's **DE grid**, with the configured home grid as fallback.
- Region and radius use the Maidenhead cell centre. Built-in region polygons (Natural Earth admin-1) currently cover Michigan, Ohio, Indiana, Illinois, Wisconsin and Ontario; elsewhere use the radius, country, continent or CQ-zone filters, or give receivers a region code in the receiver directory, which then appears as a filter choice. A coarse grid straddling a border can place the centre on the other side. Enter a finer verified grid or a verified region in the receiver directory. Manual region codes use ISO subdivisions, e.g. US-MI and CA-ON. Global country/continent/CQ filters use published RBN station metadata or operator-verified receiver metadata. Built-in polygons also supply country and continent. Unknown attributes fail the corresponding active filter.
- **Distance to spotter** is home grid to receiving station in kilometres. Unknown location remains visible with unrestricted geography. Allowlisted receivers must still pass geography. Blocklists take precedence.
- The pipeline evaluates each raw report against age, radio, receiver and award filters, then groups eligible rows by callsign/band/mode. A fresh, eligible local WSJT-X decode wins over a remote report. The next tie-breaker is recency.
- **Diagnostics** lists reasons and lets you search a retained spot by ID, DX callsign or spotter. Decisions are recalculated under the current filters. A report may have multiple reasons. Unknown-location counts include eligible rows. Decoder-level rejections have separate counters and recent examples.
- Retention is bounded to 12,000 raw reports. The dashboard displays up to 250 opportunities. Inspection paginates the retained reports. Source parser counters cover the current process lifetime. New reports are committed in batches every three seconds or 500 spots. A power loss can discard an uncommitted batch.

## Integrations and verification

| System | Contract used | Verification notes |
|---|---|---|
| LoTW | GET `lotwuser/lotwreport.adi` with login, password, `qso_query=1`, `qso_qsl=no` (every uploaded QSO with QSL_RCVD Y/N) and `qso_qsldetail=yes` (DXCC for confirmed QSOs). A refused login returns an HTML page, detected by the missing `<eoh>`. | Checked ARRL's developer documentation. |
| WSJT-X Logged ADIF | UDP message type 12: id, then the logged QSO as ADIF text. | NetworkMessage.hpp. |
| Wavelog | GET station_info with a path key. POST get_contacts_adif with key, station_id, fetchfromid and limit. One station per cursor. | Checked documentation and controller implementation. The setup wizard's **Test connection** calls station_info with your key and lists the locations it can see. |
| RBN digital | TCP telnet.reversebeacon.net:7001, callsign login, DX cluster lines. | Observed the prompt and live FT8 reports. Verified the skimmer suffix, frequency, SNR and UTC time against live traffic. |
| DX cluster (your choice) | TCP host:port set in the wizard, callsign login, standard `DX de` spot lines. WA9PIE-2 (hrd.wa9pie.net:8000) is offered as a preset. | Verified live against WA9PIE-2 (DXSpider), including trailing bell bytes. Other DXSpider/AR-Cluster/CC Cluster nodes use the same line format but have not each been tested. |
| WSJT-X | Big-endian Qt stream, schemas 2/3, Status type 1 and Decode type 2, matched by sender endpoint and instance ID. | Tested with binary fixtures including dial plus audio offset, replay rejection, wrong sender and Status ordering. |
| LoTW | ARRL callsign/date/time CSV, refreshed weekly and cached. | Retrieved and parsed the live directory. The filter means the callsign appears in the upload list. It makes no prediction about a future confirmation. |
| PSK Reporter | Evaluated the documented callsign query and retrieval limits. | The publisher recommends at least five minutes between requests. Callsign-scoped retrieval cannot supply a continuous regional hunt. This release sends zero PSK Reporter requests. |

RBN describes its relay as intended primarily for downstream clusters. You can turn the RBN connection off in the wizard or Station settings and rely on a traditional cluster plus your own WSJT-X. Traditional spots are accorded the mode explicitly reported in the comment. DX Hunter does not infer FT8 from dial frequency alone.

The sync builds a complete snapshot off the web event loop and swaps it into SQLite in one transaction. It repeats hourly to pick up old confirmations, edits and deletions. Each station starts at cursor zero. Only a verified successful zero-count page terminates that station. An advancing cursor, complete ADIF records and matching record counts are required. A failure preserves the last complete snapshot and displays its timestamp. A new station scope starts with unavailable totals. Failures retry after 15 minutes. **Sync logbook** requests an immediate refresh. Audio requires a current sync, an award hunting profile, and a newly visible entity (entity/band in band hunting).

**Primary references**

- [Wavelog API documentation](https://docs.wavelog.org/developer/api/) and [controller source](https://github.com/wavelog/wavelog/blob/master/application/controllers/Api.php)
- [RBN telnet service](https://beta.reversebeacon.net/pages/Telnet%2Bservers%2B30) and [node directory](https://beta.reversebeacon.net/nodes/)
- [WA9PIE-2 cluster information](https://www.wa9pie.net/home/dxing-resources/wa9pie-2-dx-cluster)
- [WSJT-X reporting settings](https://wsjt.sourceforge.io/wsjtx-main_en.html) and [NetworkMessage.hpp](https://sourceforge.net/p/wsjt/wsjtx/ci/master/tree/Network/NetworkMessage.hpp)
- [PSK Reporter developer guidance](https://pskreporter.info/pskdev.html) and [ARRL LoTW activity export](https://lotw.arrl.org/lotw-help/developer-query-lotw-users/)
- [Big CTY, November 26, 2026 edition](https://www.country-files.com/big-cty/), [DXCC JSON source revision](https://github.com/k0swe/dxcc-json/tree/d9b36ad02e212ae2d2207422ffc5a373bfb67a26), [Natural Earth admin-1, public domain](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-admin-1-states-provinces/) and [ADIF 3.1.8](https://adif.org/318/ADIF_318.htm). Redistribution notices for Big CTY and DXCC JSON are in the app directory.

## Operations

All commands run from the DX Hunter folder (`cd ~/dxhunter`). They use `sudo` automatically if your user is not in the `docker` group.

| Task | Command |
|---|---|
| Status / health | `docker compose ps` |
| Logs | `docker compose logs --tail=100 hunter` |
| Back up | `bash backup.sh` → `backups/dxhunter-<time>.tar.gz` |
| Restore | `bash restore.sh backups/dxhunter-<time>.tar.gz` |
| Upgrade | **Update available** in the header (see below), or `bash upgrade.sh` |
| Forgot password | `docker compose exec hunter python -m app.reset --password && docker compose restart hunter`, then open the page to run setup again |
| Stop / start | `docker compose stop` / `docker compose up -d` |

**Where data lives.** Settings, filters, saved profiles, the last complete logbook summary, QSOs logged in WSJT-X since, recent spots and the generated secrets (TLS certificate, the key that encrypts your stored Wavelog API key and LoTW password, your hashed password) are kept in the Docker volume `dxhunter_dxhunter-data`. Nothing is written into the source folder except backups and an optional `.env`.

**Backup** takes a consistent online copy of the database plus the secrets folder. The archive contains the encryption key for your Wavelog API key and LoTW password — store it privately. **Restore** makes a safety backup of the current data first, then replaces it. On a new machine: clone the repository, `bash install.sh`, copy your archive over, and `bash restore.sh <archive>`.

**In-app updates.** When a new version is pushed to GitHub, **Update available** appears in the header (the updater checks GitHub every hour; the page asks it every 10 minutes). To check right away, open **Station settings → Updates** and click **Check for updates**. That section shows your version, whether you're up to date (or says if the updater isn't running), the list of changes under *What's new*, and an **Update now** button. Click it, then **Update now**: the button shows progress, DX Hunter restarts in about a minute and the page reloads by itself. The list of changes is under *What's new* if you want it. The small `updater` container in `compose.yaml` does this: it pulls the new code, rebuilds and restarts DX Hunter, and puts the previous version back if the new one fails its health check. It needs the Docker socket, so it is never on your network: DX Hunter reaches it on Docker's internal network (or this machine's loopback address with host networking) using a shared token. It won't touch the folder if you've edited files by hand. It compares GitHub with the version that is actually **running** (each build is stamped with its commit), not just the folder, so pulling the code without rebuilding still shows the update. A version built by hand can't be identified, so the updater offers one update to rebuild it. The updater also gives files in the folder back to their owner if `git` was run there with `sudo` (that leaves root-owned files git can't write to, shown as *unpack-objects failed*), and when an update changes the updater itself it replaces its own container, so updater fixes arrive through the button too. If a check fails, the Updates section says why instead of "up to date". The first time, run `git pull && docker compose up -d --build` once to start the updater; after that it's all in the browser.

**Security.** DX Hunter serves HTTPS only, with a certificate it creates (your password and Wavelog key are encrypted on your network). Every page and API call needs the login from the setup wizard. After 5 wrong logins from one address, that address waits a minute (doubling up to an hour) before trying again. Changes must come from DX Hunter's own page, and the pages forbid scripts and framing from anywhere else. Station settings warn if your Wavelog address is plain `http://`, because the API key would then cross your network unencrypted. Your stored Wavelog key and LoTW password are encrypted at rest. LoTW's download service only accepts the login in the address, so it is sent that way, over HTTPS.

**Upgrade** (`bash upgrade.sh`, the command-line alternative) does `git pull`, takes a backup, rebuilds and restarts. If the new version fails its health check it rolls back to the previous commit and restarts that. Settings saved by earlier single-station releases (including the old fixed WA9PIE-2 source) are migrated automatically.

**Optional settings.** You never need these, but a `.env` file next to `compose.yaml` can hold `DXH_WEB_PORT`, `DXH_WSJTX_PORT` (written by `install.sh` if you picked other ports), `DXH_TLS=off` when a reverse proxy already provides HTTPS, and `DXH_TLS_NAMES` (extra names/IPs for the generated certificate). Run `docker compose up -d` after changing it.

Health checks exercise HTTP, SQLite and worker liveness. Feed connections retry with capped exponential backoff and jitter. Operational events are JSON on stdout. Docker log rotation and retained spot limits bound disk use. A single worker owns the input sockets; run one replica.

## Troubleshooting

| Symptom | Check |
|---|---|
| Browser cannot connect | Use `https://` and the port printed by `install.sh`. Check `docker compose ps` shows *healthy*, and that a firewall (e.g. `ufw`) allows the port. |
| Setup page asks for a login you don't know | Someone (maybe you, earlier) already created one. Reset it: `docker compose exec hunter python -m app.reset --password && docker compose restart hunter`. |
| Wavelog test fails | HTTP 401/403 means the key is wrong or lacks read access. "Cannot reach" means the address or port is wrong, or the Wavelog host blocks the Docker network. Enter the address you use in your browser, without `/index.php` — the wizard tries both forms. |
| LoTW "refused the request" | Use your LoTW **website** login (the one for lotw.arrl.org), not your TQSL certificate password. LoTW can be slow; the test allows a minute. |
| ADIF upload "No QSOs found" | Make sure it's an ADIF (`.adi`) export, not ADX (XML), CSV or Cabrillo. |
| No award totals | Check the sync state on the dashboard. HTTP 429 is Wavelog's rate limit. A QSO missing a numeric DXCC or an ADIF count mismatch stops publication so a partial log is never treated as complete. |
| Fewer QSOs than expected | Compare the station IDs shown on the dashboard with your Wavelog locations. Add authorized IDs under *Additional Wavelog station IDs*. |
| WSJT-X decodes missing | Check the WSJT-X card on the dashboard: it says whether DX Hunter is listening on unicast or a multicast group. For multicast: run `bash install.sh --multicast`, enter the same group as WSJT-X, and check WSJT-X's *Outgoing interfaces* / *Multicast TTL*. Diagnostics → *Source parser diagnostics* shows rejected packets and the sender address seen; the callsign WSJT-X reports must match yours. |
| Cluster shows "Awaiting setup" | Enter a callsign and cluster host in Station settings or the wizard. |
| Region filter removes a station | Search its spotter in Diagnostics and add its verified grid in the receiver directory. DX grids in cluster comments are not receiver locations. |
| Traditional cluster looks quiet | Try **All spots** and enable the **Unknown** mode: cluster comments often omit mode and SNR. A minimum SNR excludes spots without one. |
| LoTW filter hides everything | Check *Reference data* in Diagnostics. The first load needs outbound HTTPS to ARRL; cached data survives outages. |
| Alerts silent | Press *Enable audio* in the open tab. Alerts need a current Wavelog sync and an award hunting profile. |
| "encryption.key is missing" in logs | Restore the secrets from a backup, or run `docker compose exec hunter python -m app.reset --wavelog-key`, restart, and re-enter the key in the wizard. |

## Developer tests

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-test.txt
.venv/bin/python -m unittest discover -s tests -v
docker compose config --quiet
```

The tests use synthetic logbooks, binary WSJT-X datagrams, a local fake cluster and temporary SQLite databases. They need no credentials or external services.

## External station displays

Use the station login over HTTPS for both read-only endpoints. They apply the current hunt and receiver filters and return the same priority order as the dashboard. Each response includes the total visible count, profile, sync state, award totals and the requested spots. Scores and source summaries are computed only for dashboard requests.

- `GET /api/v1/opportunities?limit=12` reads the latest snapshot. The default limit is 12 and the allowed range is 1 to 250.
- `GET /api/v1/opportunities/stream?limit=12` sends the same JSON in server-sent events every three seconds. Each event replaces the previous display. Reconnect after a disconnect.

From the repository root with the test requirements installed, run `python -m benchmarks.display` to simulate five displays and a 12,000-report history on loopback. Supply a QTHClock executable as the final argument to check the Go client too. The benchmark uses a temporary station with live feeds disabled. Run `python -m benchmarks.spots` to time filtering and scoring separately.

## Working from the dashboard

Select any opportunity or press Enter on its row for the chance explanation, receiver details, recent reports, award status and station links. The phone layout shows the same opportunities as cards. **Feeds** shows the last reported activity and a route to Diagnostics.

**Filters** previews matches before you apply changes. Hunt profile, saved filters, signal threshold and band shortcuts change the station filters. Watched-only and DXpedition quick views further narrow this browser's displayed results. Select **Show all matches** to clear a local view and stop following a paired band.

Under **Watches**, add a callsign or choose an entity, band/entity pair, mode or expeditions from a station's details. Watch rules are shared on this station. Visual alerts apply to the displayed dashboard feed (at most 250 opportunities) while the dashboard is polling. Enable audio for sounds. Quiet hours use local time. Alert preferences, cooldown duration, the confirmed goal and companion URL belong to this browser. Automatic goals advance in steps of 25 after 100 confirmed.

For two-way links, enter your trusted QTHClock web URL in Watches, and the trusted DX Hunter web URL under Display in QTHClock. Do not put credentials in these addresses. Open a station with **Show on QTHClock**. Enable **Follow band** to narrow results to the band inferred by the linked clock tab. This does not tune the radio or change shared filters. Results refresh after the logbook syncs.
