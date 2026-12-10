# ip-geo-locator

[English](#english) · [Українська](#українська)

---

## English

### Contents

1. [Purpose and accuracy limits](#purpose-and-accuracy-limits)
2. [Requirements and installation](#requirements-and-installation)
3. [Running (CLI and GUI)](#running-cli-and-gui)
4. [Building](#building)
5. [Running on a new computer after git clone](#running-on-a-new-computer-after-git-clone)
6. [Getting a free MaxMind key](#getting-a-free-maxmind-key)
7. [Input file format](#input-file-format)
8. [Services, free limits and terms of use](#services-free-limits-and-terms-of-use)
9. [Output columns and example](#output-columns-and-example)
10. [How to read the probabilities](#how-to-read-the-probabilities)

### Purpose and accuracy limits

`ip-geo-locator` takes a text file with IP addresses and, for every address, shows:

- the provider (ASN, name, the `inetnum` network, sub-allocations of small ISPs);
- the oblast and the city of Ukraine, each with a **probability**, plus the top 3 variants and "other";
- the network type (fixed / mobile / hosting / unknown);
- what every source said.

Only free online services are used; no geolocation database is downloaded.

Limits: an IP address can at best be tied to a network of about a /24 and to a
settlement. It cannot find a street or a person. Mobile operators (CGNAT), VPNs,
company networks routed through a head office, and small villages are often
located wrongly or only to the oblast.

### Requirements and installation

- Python 3.8 or newer. Only the standard library is used: nothing to `pip install`.
- For the GUI on Linux: the `python3-tk` package (`sudo apt install python3-tk`).
  On Windows tkinter comes with the python.org installer.

Installation is just getting the folder (`git clone` or a ZIP).

### Running (CLI and GUI)

```
python ip_geo_locator.py examples/ips.txt
python ip_geo_locator.py examples/ips.txt --config other.ini   # optional
```

The only required argument is the path to the file with IP addresses. Everything else is
set in `config.ini` (every key has a Ukrainian comment). On start the program lists which
sources are on and which are off and why (e.g. "MaxMind: no key in keys.ini").

Results go to `results/<date-time>/`: `result.csv`, `result.txt`, `result.json` and `result_short.txt` (only IP, provider, oblast, city and their percentages). A short
table is also printed to the console.

GUI: double-click `ip_geo_locator_gui.pyw` (or `python ip_geo_locator_gui.pyw`).
Choose the file with "Огляд…", press "Запустити". The window shows progress, the result
table (click a column header to sort), a log, and buttons to open the results folder,
`result.csv` and your own `config.local.ini` (created with hints if missing). The window does not freeze: processing runs in a
background thread and can be stopped with "Зупинити". The last chosen file is remembered
in `.gui_state.json`.

![GUI window](docs/img/gui.png)

### Building

**Linux** — `scripts/build_linux.sh` (can be started from any folder):

1. checks for `python3` 3.8+;
2. runs the tests;
3. builds `dist/ip_geo_locator.pyz` (zipapp) with `scripts/build_pyz.py`;
4. copies `config.ini`, `keys.example.ini`, `data/` and `examples/` into `dist/`;
5. makes the `.pyz` executable.

Run: `cd dist && ./ip_geo_locator.pyz examples/ips.txt`.

**Windows** — `scripts\build_windows.bat`:

1. checks for Python (`py -3` or `python`);
2. runs the tests;
3. installs PyInstaller into a temporary virtual environment `.venv-build` (not into the system);
4. builds `dist\ip_geo_locator.exe` (console) and `dist\ip_geo_locator_gui.exe` (window);
5. copies `config.ini`, `keys.example.ini`, `data\`, `examples\` next to them.

Run: `dist\ip_geo_locator.exe examples\ips.txt` or double-click `dist\ip_geo_locator_gui.exe`.

PyInstaller is only a build tool; the program itself has no dependencies.
`config.ini`, `keys.ini` and `data/` are always looked up **next to the program**
(the script, `.pyz` or `.exe`), not in the current terminal folder.

### Running on a new computer after git clone

`keys.ini` is not stored in git (it is in `.gitignore`), so it has to be created again on
every computer. You can use the same MaxMind key on several computers or create a separate
key for each one in your MaxMind account.

**Windows**

1. Install Python 3.8+ from python.org (tick "Add python.exe to PATH").
2. `git clone <repository URL>` and `cd ip-geo-locator`.
3. `copy keys.example.ini keys.ini`, open `keys.ini` in Notepad and fill in `account_id`
   and `license_key` (or set the environment variables `MAXMIND_ACCOUNT_ID` and
   `MAXMIND_LICENSE_KEY`). Without a key the program works with the other sources.
4. To change settings, put only the changed keys into `config.local.ini` (same
   sections as `config.ini`; it is not in git, so `git pull` never conflicts).
5. `python ip_geo_locator.py examples\ips.txt` or double-click `ip_geo_locator_gui.pyw`.

**Linux**

1. `sudo apt install python3 python3-tk git` (or the equivalent for your distribution).
2. `git clone <repository URL> && cd ip-geo-locator`.
3. `cp keys.example.ini keys.ini` and fill in the key (or `export MAXMIND_ACCOUNT_ID=...`
   and `export MAXMIND_LICENSE_KEY=...`).
4. To change settings, put only the changed keys into `config.local.ini` (same
   sections as `config.ini`; it is not in git, so `git pull` never conflicts).
5. `python3 ip_geo_locator.py examples/ips.txt` or `python3 ip_geo_locator_gui.pyw`.

### Getting a free MaxMind key

The program does not obtain the key by itself; do this once by hand:

1. Open maxmind.com and sign up for **GeoLite** (free).
2. Confirm your e-mail address from the letter MaxMind sends.
3. Log in to your account.
4. Open **Manage License Keys** (the "License Keys" section).
5. Press **Generate new license key**.
6. Copy the **Account ID** and the **License Key**. The key is shown **only once**, so save
   it immediately.
7. Put both values into `keys.ini`:

```ini
[maxmind]
account_id = 123456
license_key = xxxxxxxxxxxxxxxx
```

### Input file format

One record per line. IPv4, IPv6 and CIDR are supported (for a subnet the network address is
looked up and the whole subnet is shown). Empty lines and lines starting with `#` are
skipped. The address is extracted with a regular expression, so you can paste log lines.
Duplicates are processed once. Private, reserved and loopback addresses are marked
"приватна / зарезервована" without any requests. Invalid lines do not stop the run; they
appear in the table with a note and their line number.

```
# my addresses
193.0.6.139
2001:67c:2e8:22::c100:68b
91.198.174.0/24
2024-05-01 12:00:01 GET /index.html from 31.43.0.1 status=200
```

### Services, free limits and terms of use

| Service | Key | Free limit | What happens when the limit is exceeded |
|---|---|---|---|
| RIPEstat Data API | no | fair use (about 4 requests/s recommended) | the source is skipped for that address with a note |
| geofeed (RFC 8805) | no | file from the ISP, downloaded once per run, ≤ 20 MB, https only | skipped with a note |
| PTR (reverse DNS) | no | your DNS resolver | skipped |
| MaxMind GeoLite City web service | Account ID + License Key | 1000 requests/day | "daily limit reached" note |
| ip-api.com | no | 45 requests/min | HTTP 429 → "too many requests" note |
| FreeIPAPI | no | 60 requests/min | HTTP 429 → note |
| IP2Location LITE (optional) | free sign-up to download | none: a local file | — |

The first version has no cache, no rate limiting and no retries: on a large file some
services will answer HTTP 429 and will simply be skipped for the remaining addresses.

Terms of use:

- **ip-api.com** free endpoint: **non-commercial use only** and **HTTP only, without
  encryption** (HTTPS is a paid feature). The addresses you look up travel over the
  network unencrypted. Switch it off (`ip_api = ні`) if that is not acceptable.
- **MaxMind GeoLite**: requires attribution when you publish results: "This product
  includes GeoLite data created by MaxMind, available from https://www.maxmind.com".
- **RIPEstat**: the program sends `sourceapp=ip-geo-locator` as RIPE NCC asks.
- **FreeIPAPI**: free tier, no key.

### Small towns and suburbs

The program can name a small town or a suburb (for example Boiarka or Ukrainka) only if
at least one source names it. To find such names it reads, in this order, the inetnum
(`netname`, `descr`, `address`), the route object's `descr`, the address of the
organisation that holds the network, and the aut-num `descr`; later places are trusted
less. Names glued to ISP endings in host names and netnames (`boyarkanet`,
`ukrainka2`) are found too; street names (`Kyivska str`) and person names
(`Lesi Ukrainky`) are ignored.

Geolocation databases usually call any address of the Kyiv agglomeration "Kyiv". A
database vote for Kyiv therefore counts a little for the settlements of Kyiv oblast, so
a suburb named by whois or PTR is not lost, and the table shows it next to the main city:
`Київ, можливо Українка 39%`. The other way round, when whois, geofeed or PTR place a
network in another region (for example the organisation address is in Zaporizhzhia),
the databases' "Kyiv" is treated as their usual fallback and counts very little.
The inetnum, its `geofeed` and the organisation address are also read straight from the
RIPE Database (one search request per address), because RIPEstat's answer can miss
them. When only the databases say "Kyiv" and the registry names no place, the note
«Київ лише за геобазами» warns that this is likely their default. The column
«Джерела» shows what each registry source found («місто не вказано», «немає посилання»).

**No source decides alone.** The program separates what the operator *declares*
(geofeed, whois, organisation address, PTR) from what the network *shows* (the
traceroute path). Each votes with its own weight; when they disagree, both places stay
in the table and the note says who claims what, e.g. «джерела розходяться: Запорізька
88% — whois, traceroute; м. Київ 10% — geofeed, ip-api»; a place named by the registry is
listed even when it gets little weight. A geofeed that says Kyiv while
whois or the path point elsewhere is trusted less (×0.6): it is often the operator's
default. Without the observed path no answer goes above 95%. The city level follows
the oblast level, so «Київ 95%» next to «Запорізька 70%» cannot happen any more.

**Shodan.** With a Shodan API key (`keys.ini`, section `[shodan]`, `api_key = ...`, or the
`SHODAN_API_KEY` variable) the program asks `api.shodan.io` for the city Shodan shows.
Shodan's own geolocation often knows where a regional network really is when the registry
and the free databases say "Kyiv". With `[shodan] decisive = так` (the default) Shodan's
oblast is the answer and the sources that disagree are only listed in the note
(«вирішує Shodan; інші джерела: …»); `ні` makes it one vote among others (0.90 / 0.80).
If Shodan names a place in Kyiv oblast (e.g. Ukrainka), the other sources' "Kyiv" is
overruled too; if Shodan says just "Kyiv", sources naming a Kyiv-oblast suburb are kept.
A city whose oblast is unknown, or when the oblast itself is unknown, is shown only as a
hint («невідомо, можливо X») without a percentage.
About one request per second. Whether a free account may do host lookups depends on
Shodan's plans; otherwise the note says the key has no access.

**Shodan web (off by default).** If your Shodan plan has no API host lookups, set
`[services] shodan_web = так` in `config.local.ini`: the program then reads the public page
`https://www.shodan.io/host/<ip>` and takes City/Country from it. At most one request per
`[shodan] web_interval_seconds` (10 by default, not less), no login and no cookies, one
page per address per run. If the site shows a check/captcha, answers 403/429 or the page
has no City/Country, the source switches itself off for the rest of the run with the note
«Shodan web недоступний». **Automated reading of shodan.io may conflict with Shodan's
terms of service; enabling it is your decision.** It works only while the page layout
stays the same.

**Small places first.** When a source names a village or a district town rather than
an oblast centre, its city vote counts 1.5 times more (`[model] small_place_factor`;
1 turns it off): databases fall back to big cities, so a small place is the stronger sign.

**Your own knowledge: operator territory.** If you know where an operator really works
(coverage map, licence register) while its registry data says Kyiv, list it in a CSV and
set `[territory] file` (e.g. in `config.local.ini`). Lines are `asn;oblast_codes`, e.g.
`43633;UA-23,UA-12`. Oblasts outside the list are ruled out for that ASN, whatever the
sources say, and the note says so.

**Optional IP2Location LITE.** A free offline database can be added as one more source:
register at lite.ip2location.com, download `IP2LOCATION-LITE-DB3.CSV` (IPv4) or
`IP2LOCATION-LITE-DB3.IPV6.CSV` (IPv4 and IPv6), unpack it (for example into `data/`) and
set `[ip2location] file` in `config.ini`. Without the file the source is simply off. The
file is searched on disk and is not loaded into memory. Do not commit it to git (it is in
`.gitignore`); IP2Location LITE requires attribution: "This site or product includes
IP2Location LITE data available from https://lite.ip2location.com".

**Traceroute (on by default).** For each address the program runs the system
`traceroute` (Linux, `sudo apt install traceroute`; without it the source is skipped) or
`tracert` (Windows). Three things come out of it. The round-trip time over the fastest
router's time bounds the distance (about 100 km per ms, `km_per_ms`), so oblasts far
from the vantage point (`[traceroute] vantage`, Kyiv) are nearly ruled out. An exchange
point (`ix.net.ua`, `dtel-ix`) only marks where the traffic was handed over in Kyiv: it is
not the target's place. The routers after it belong to the target's side: their names
(`*.zp.ua`) give the *observed* vote (0.75 / 0.55); the RIPE address of the network that
owns them is only a weak *declared* vote (×0.4), as it is an office, often in Kyiv. It adds a few seconds per address, at most `[traceroute] timeout_seconds`
(30). To switch it off: `[services] traceroute = ні` in `config.local.ini`.

### Crimea

Crimea and Sevastopol are Ukraine (АР Крим, UA-43; м. Севастополь, UA-40). Many
services put them under country "RU". When a service says another country but its region
or city is Crimean (Simferopol / Симферополь, Sevastopol, Yevpatoriya / Evpatoriya, Kerch,
Yalta, Feodosiya, Alushta, Dzhankoy, Bakhchisaray, Saki, Krasnoperekopsk, Armyansk, Sudak
and others, in Ukrainian, Russian and Latin spellings), the answer counts as a normal vote
for АР Крим / Севастополь, with no "outside Ukraine" note. Geofeed codes RU-CR / RU-SEV are
understood too. Only region *names* are used, because a foreign numeric code (e.g. Russian
"43") means a different region.

Geofeeds of Crimean networks are often on .ru domains that the local DNS does not
resolve ("Temporary failure in name resolution"). Then the program asks DNS-over-HTTPS
(`[geofeed] doh_url`, default `https://dns.google/resolve`) for the address and connects
to it directly; TLS still checks the certificate for the real host name. The Sources
column then says «(через DoH)». `[geofeed] doh = ні` turns this off.

### All settlements over 5000 people (GeoNames)

The built-in list has about 300 places. For every Ukrainian settlement with 5000+ people,
download the free GeoNames dump of Ukraine (CC BY 4.0) into `data/`:
`wget -P data https://download.geonames.org/export/dump/UA.zip` (about 3 MB, no unzip
needed). A city that Shodan or a database names and our list lacks (e.g. Zhashkiv) then
gets its oblast; of several places with one name, the one in an oblast other sources name
wins, otherwise the biggest. If the place still cannot be placed and Shodan decides, the
oblast stays «невідомо» and the city is shown as «невідомо, можливо X», never as Kyiv.

### Other scanners and /24 neighbours

Besides Shodan the program can ask **Censys, Netlas, Criminal IP and ZoomEye** for the
place they show for a host (free accounts; put the keys in keys.ini, see
keys.example.ini; without a key a scanner is skipped). With `[shodan] decisive = так`
Shodan decides; if Shodan does not know the address, the first scanner that does decides.
The scanners' answer formats were written from their documentation and have not been
tried against the live services yet.

**/24 neighbours.** After the run, an address no scanner knows gets the place that most
scanner-confirmed addresses of the same /24 have (at least 2, at least 60 % agreeing), from
this run and from earlier Shodan web answers: note «за сусідами /24: Петриківка (5 з 6)».

### Checking one address

`python3 ip_geo_locator.py --ip 82.207.90.205` prints what every source said for that
address (Shodan web included), the result and the notes, without writing files.

### Sypex Geo, switching sources off, failing services

**Sypex Geo City** is an optional offline database. Download "Sypex Geo City, UTF-8" from
https://sypexgeo.net/en/download/ (free, BSD license), unzip `SxGeoCity.dat` and set
`[sypex] file` (in config.local.ini). It votes like the other geo databases (0.55 / 0.40);
Russian Crimea answers are mapped to АР Крим / Севастополь.

**Every source has a switch** in `[services]`: `ripestat`, `whois`, `geofeed`, `ptr`,
`maxmind`, `shodan`, `shodan_web`, `ip_api`, `freeipapi`, `ip2location`, `sypex`,
`traceroute` (`так` / `ні`). Put them in config.local.ini, e.g. `freeipapi = ні` for a
list of Crimean addresses. The settings block at the start of a run shows each one.

**A failing service is dropped for the run** after `[services] give_up_after` (default 5)
timeouts / connection errors / HTTP 5xx in a row (0 = never). A geofeed host that times out
or is unreachable once is not asked again in that run.

### Output columns and example

| Column | Meaning |
|---|---|
| IP | address or subnet from the input |
| Префікс (BGP) | announced prefix (RIPEstat) |
| ASN | autonomous system |
| Провайдер | holder of the ASN (RIPEstat; otherwise MaxMind / ip-api / FreeIPAPI) |
| Мережа (inetnum) | `netname` of the most specific inetnum; "субвиділення" when it belongs to another organisation or has status `ASSIGNED PA` (a small ISP on its upstream's addresses) |
| Тип мережі | фіксована / мобільна / хостинг / невідомо |
| Область, Імовірність області, % | most probable oblast |
| Місто, Імовірність міста, % | most probable settlement (its oblast is added in brackets if it differs); "можливо Українка 39%" names a less likely settlement near it (same oblast or the Kyiv agglomeration) |
| Варіанти області / міста | top variants and "інше" (other); always sum to 100 |
| Джерела | what every source said |
| Примітки | notes: mobile operator, service errors, conflicts between levels, … |

Example (`result.txt`, shortened; providers are fictional):

```
IP              ASN      Провайдер       Тип мережі  Область       %   Місто     %   Варіанти міста
198.51.100.17   AS64500  ExampleNet LLC  фіксована   Чернігівська  77  Ніжин     63  Ніжин 63; інше 37
203.0.113.5     AS64501  Mobile Op       мобільна    м. Київ       35  Київ      12  Київ 12; інше 88
192.168.1.10                                                                         приватна / зарезервована
```

`result.json` contains everything: every observation of every source, the effective
reliabilities, all candidates with their probabilities, the date and the model settings.

### How to read the probabilities

The percentages are computed from **reliability estimates** of the sources that are set
"by eye" in `[model]` of `config.ini`, reduced by the overall `correction_percent`. They show
the **relative confidence** of the program, i.e. which variant is more likely and how much
the sources agree. They are **not** a measured accuracy: no calibration against reference
data was done. See [docs/METHOD.md](docs/METHOD.md) for the model.

To trust a source more or less, change its value (0…1). For example, if whois city names
in your region are rarely right:

```ini
whois_city = 0.50
```

To make all percentages more cautious, raise the correction:

```ini
correction_percent = 20   ; every reliability is multiplied by 0.8
```

With one source (whois, oblast reliability 0.85, correction 10 %) the oblast gets
0.85 × 0.9 ≈ 77 %. Two independent sources that agree give a higher value; sources that
disagree split the probability between their variants.

---

## Українська

### Зміст

1. [Призначення і межа точності](#призначення-і-межа-точності)
2. [Вимоги і встановлення](#вимоги-і-встановлення)
3. [Запуск (командний рядок і вікно)](#запуск-командний-рядок-і-вікно)
4. [Збірка](#збірка)
5. [Запуск на новому комп'ютері після git clone](#запуск-на-новому-компютері-після-git-clone)
6. [Як отримати безкоштовний ключ MaxMind](#як-отримати-безкоштовний-ключ-maxmind)
7. [Формат вхідного файлу](#формат-вхідного-файлу)
8. [Сервіси, безкоштовні ліміти й умови використання](#сервіси-безкоштовні-ліміти-й-умови-використання)
9. [Колонки таблиці й приклад](#колонки-таблиці-й-приклад)
10. [Як читати ймовірності](#як-читати-ймовірності)

### Призначення і межа точності

`ip-geo-locator` бере текстовий файл з IP-адресами і для кожної адреси показує:

- провайдера (ASN, назву, мережу `inetnum`, субвиділення дрібних провайдерів);
- область і населений пункт України з **імовірністю**, а також топ-3 варіанти й «інше»;
- тип мережі (фіксована / мобільна / хостинг / невідомо);
- що сказало кожне джерело.

Використовуються лише безкоштовні онлайн-сервіси; бази геолокації не завантажуються.

Межа точності: IP-адресу в кращому разі можна прив'язати до мережі розміром приблизно /24
і до населеного пункту. Вулицю чи людину визначити неможливо. Мобільні оператори (CGNAT),
VPN, мережі підприємств, що виходять в інтернет через головний офіс, і малі села часто
визначаються неправильно або лише з точністю до області.

### Вимоги і встановлення

- Python 3.8 або новіший. Використовується лише стандартна бібліотека: нічого
  встановлювати через `pip` не треба.
- Для вікна на Linux: пакет `python3-tk` (`sudo apt install python3-tk`). На Windows
  tkinter входить в інсталятор з python.org.

Встановлення — це просто отримати папку (`git clone` або ZIP).

### Запуск (командний рядок і вікно)

```
python ip_geo_locator.py examples/ips.txt
python ip_geo_locator.py examples/ips.txt --config other.ini   # необов'язково
```

Єдиний обов'язковий аргумент — шлях до файлу з IP. Усе інше задається в `config.ini`
(біля кожного параметра є коментар українською). При старті програма виводить, які
джерела увімкнені, а які ні й чому (наприклад, «MaxMind: немає ключа в keys.ini»).

Результати записуються в `results/<дата-час>/`: `result.csv`, `result.txt`, `result.json` і `result_short.txt` (лише IP, провайдер, область, місто й відсотки).
Коротка таблиця також виводиться в консоль.

Вікно: подвійний клік по `ip_geo_locator_gui.pyw` (або `python ip_geo_locator_gui.pyw`).
Виберіть файл кнопкою «Огляд…» і натисніть «Запустити». У вікні видно прогрес, таблицю
результатів (клік по заголовку колонки сортує), журнал і кнопки «Відкрити папку з
результатами», «Відкрити result.csv», «Мої налаштування (config.local.ini)» (створює файл із підказками, якщо його ще немає). Вікно не зависає: обробка
йде у фоновому потоці, її можна зупинити кнопкою «Зупинити». Останній вибраний файл
запам'ятовується у `.gui_state.json`.

![Вікно програми](docs/img/gui.png)

### Збірка

**Linux** — `scripts/build_linux.sh` (можна запускати з будь-якої папки):

1. перевіряє, що є `python3` версії 3.8+;
2. запускає тести;
3. збирає `dist/ip_geo_locator.pyz` (zipapp) через `scripts/build_pyz.py`;
4. копіює в `dist/` файли `config.ini`, `keys.example.ini`, папки `data/` і `examples/`;
5. робить `.pyz` виконуваним.

Запуск: `cd dist && ./ip_geo_locator.pyz examples/ips.txt`.

**Windows** — `scripts\build_windows.bat`:

1. перевіряє, що є Python (`py -3` або `python`);
2. запускає тести;
3. встановлює PyInstaller у тимчасове віртуальне середовище `.venv-build` (не в систему);
4. збирає `dist\ip_geo_locator.exe` (консольний) і `dist\ip_geo_locator_gui.exe` (віконний);
5. копіює поруч `config.ini`, `keys.example.ini`, `data\`, `examples\`.

Запуск: `dist\ip_geo_locator.exe examples\ips.txt` або подвійний клік по
`dist\ip_geo_locator_gui.exe`.

PyInstaller — лише інструмент збірки, сама програма залежностей не має.
`config.ini`, `keys.ini` і `data/` завжди шукаються **поруч із програмою** (скриптом,
`.pyz` або `.exe`), а не в поточній папці терміналу.

### Запуск на новому комп'ютері після git clone

`keys.ini` не зберігається в git (він у `.gitignore`), тому на кожному комп'ютері його
треба створити заново. Той самий ключ MaxMind можна використовувати на кількох
комп'ютерах або згенерувати окремий у кабінеті MaxMind.

**Windows**

1. Встановіть Python 3.8+ з python.org (позначте «Add python.exe to PATH»).
2. `git clone <адреса репозиторію>` і `cd ip-geo-locator`.
3. `copy keys.example.ini keys.ini`, відкрийте `keys.ini` у Блокноті й впишіть
   `account_id` і `license_key` (або задайте змінні середовища `MAXMIND_ACCOUNT_ID` і
   `MAXMIND_LICENSE_KEY`). Без ключа програма працює з рештою джерел.
4. Свої зміни налаштувань пишіть у `config.local.ini` (ті самі секції, що й у
   `config.ini`, лише змінені ключі). Його немає в git, тож `git pull` не конфліктує.
5. `python ip_geo_locator.py examples\ips.txt` або подвійний клік по `ip_geo_locator_gui.pyw`.

**Linux**

1. `sudo apt install python3 python3-tk git` (або відповідник для вашого дистрибутива).
2. `git clone <адреса репозиторію> && cd ip-geo-locator`.
3. `cp keys.example.ini keys.ini` і впишіть ключ (або `export MAXMIND_ACCOUNT_ID=...` і
   `export MAXMIND_LICENSE_KEY=...`).
4. Свої зміни налаштувань пишіть у `config.local.ini` (ті самі секції, що й у
   `config.ini`, лише змінені ключі). Його немає в git, тож `git pull` не конфліктує.
5. `python3 ip_geo_locator.py examples/ips.txt` або `python3 ip_geo_locator_gui.pyw`.

### Як отримати безкоштовний ключ MaxMind

Програма сама ключ не отримує; це робиться один раз вручну:

1. Відкрийте maxmind.com і зареєструйтеся в **GeoLite** (безкоштовно).
2. Підтвердіть e-mail за посиланням з листа MaxMind.
3. Увійдіть у кабінет.
4. Відкрийте розділ **Manage License Keys** («License Keys»).
5. Натисніть **Generate new license key**.
6. Скопіюйте **Account ID** і **License Key**. Ключ показується **лише один раз**, тож
   збережіть його одразу.
7. Впишіть обидва значення в `keys.ini`:

```ini
[maxmind]
account_id = 123456
license_key = xxxxxxxxxxxxxxxx
```

### Формат вхідного файлу

Один запис на рядок. Підтримуються IPv4, IPv6 і CIDR (для підмережі аналізується адреса
мережі, у таблиці показується вся підмережа). Порожні рядки й рядки з `#` пропускаються.
Адреса витягується регулярним виразом, тому можна вставити рядок логу. Дублікати
обробляються один раз. Приватні, зарезервовані й loopback-адреси позначаються «приватна /
зарезервована» без запитів. Некоректні рядки не зупиняють роботу: вони з'являються в
таблиці з приміткою і номером рядка.

```
# мої адреси
193.0.6.139
2001:67c:2e8:22::c100:68b
91.198.174.0/24
2024-05-01 12:00:01 GET /index.html from 31.43.0.1 status=200
```

### Сервіси, безкоштовні ліміти й умови використання

| Сервіс | Ключ | Безкоштовний ліміт | Що буде при перевищенні |
|---|---|---|---|
| RIPEstat Data API | ні | розумне використання (рекомендовано до ~4 запитів/с) | джерело для цієї адреси пропускається з приміткою |
| geofeed (RFC 8805) | ні | файл провайдера, завантажується один раз за запуск, ≤ 20 МБ, лише https | пропускається з приміткою |
| PTR (зворотний DNS) | ні | ваш DNS-сервер | пропускається |
| MaxMind GeoLite City web service | Account ID + License Key | 1000 запитів на добу | примітка «вичерпано денний ліміт запитів» |
| ip-api.com | ні | 45 запитів на хвилину | HTTP 429 → примітка «забагато запитів» |
| FreeIPAPI | ні | 60 запитів на хвилину | HTTP 429 → примітка |
| IP2Location LITE (необов'язково) | безкоштовна реєстрація для завантаження | немає: локальний файл | — |

У першій версії немає кешу, обмеження частоти й повторів: на великому файлі деякі сервіси
відповідатимуть HTTP 429 і просто пропускатимуться для решти адрес.

Умови використання:

- **ip-api.com**, безкоштовна версія: **лише некомерційне використання** і **лише HTTP, без
  шифрування** (HTTPS — платна функція). Адреси, які ви перевіряєте, передаються мережею
  відкрито. Якщо це неприйнятно, вимкніть джерело (`ip_api = ні`).
- **MaxMind GeoLite**: при публікації результатів потрібна атрибуція: «This product includes
  GeoLite data created by MaxMind, available from https://www.maxmind.com».
- **RIPEstat**: програма передає `sourceapp=ip-geo-locator`, як просить RIPE NCC.
- **FreeIPAPI**: безкоштовний тариф без ключа.

### Малі міста й передмістя

Програма може назвати мале місто чи передмістя (наприклад, Боярку чи Українку), лише
якщо його називає хоча б одне джерело. Щоб знайти такі назви, вона читає по черзі:
inetnum (`netname`, `descr`, `address`), `descr` об'єкта route, адресу організації, якій
належить мережа, і `descr` об'єкта aut-num; дальшим джерелам довіряє менше. Назви,
склеєні з закінченнями провайдерів в іменах хостів і netname (`boyarkanet`,
`ukrainka2`), теж знаходяться; назви вулиць (`Kyivska str`) та імена людей
(`Lesi Ukrainky`) пропускаються.

Геобази зазвичай називають будь-яку адресу Київської агломерації «Київ». Тому голос
геобази за Київ трохи зараховується й населеним пунктам Київської області: передмістя,
яке назвали whois чи PTR, не губиться, і таблиця показує його поруч з основним містом:
`Київ, можливо Українка 39%`. І навпаки: якщо whois, geofeed чи PTR вказують на інший
регіон (наприклад, адреса організації в Запоріжжі), «Київ» від геобаз вважається їхнім
звичним запасним варіантом і майже не враховується. Inetnum, його `geofeed` та адресу
організації програма також читає напряму з бази RIPE (один пошуковий запит на адресу),
бо у відповіді RIPEstat їх може не бути. Якщо «Київ» кажуть лише геобази, а реєстр
місця не називає, примітка «Київ лише за геобазами» попереджає, що це, найімовірніше,
їхнє значення за замовчуванням. Стовпець «Джерела» показує, що знайшли джерела
реєстру («місто не вказано», «немає посилання»).

**Жодне джерело не вирішує саме.** Програма розділяє те, що оператор *заявляє*
(geofeed, whois, адреса організації, PTR), і те, що *показує сама мережа* (шлях
traceroute). Кожне джерело голосує зі своєю вагою. Коли вони розходяться, у таблиці
лишаються обидва місця, а примітка пояснює, хто що каже, наприклад: «джерела
розходяться: Запорізька 88% — whois, traceroute; м. Київ 10% — geofeed, ip-api». Місце,
яке назвав реєстр, показується, навіть коли модель дає йому малу вагу.
Geofeed з «Київ», коли whois чи шлях вказують інше, отримує меншу вагу (×0,6), бо це часто
просто значення за замовчуванням. Без підтвердження шляхом жодна відповідь не перевищує
95%. Місто тепер узгоджене з областю: «Київ 95%» поруч із «Запорізька 70%» більше не буде.

**Shodan.** Якщо є API key Shodan (`keys.ini`, розділ `[shodan]`, `api_key = ...`, або
змінна `SHODAN_API_KEY`), програма питає в `api.shodan.io` місто, яке показує Shodan. Його
власна геолокація часто знає, де насправді регіональна мережа, коли реєстр і безкоштовні
бази кажуть «Київ». З `[shodan] decisive = так` (типово) відповідь береться з Shodan, а
джерела, що кажуть інше, лише згадуються в примітці («вирішує Shodan; інші джерела: …»);
`ні` — Shodan голосує нарівні з іншими (0,90 / 0,80). Якщо Shodan називає місце в Київській
області (наприклад, Українку), «Київ» інших джерел теж відкидається; якщо Shodan каже просто
«Київ», джерела з передмістям залишаються. Місто з невідомою областю, або коли сама область
невідома, показується лише підказкою («невідомо, можливо X») без відсотка. Приблизно 1 запит на секунду. Чи дає
безкоштовний акаунт доступ до пошуку за IP, залежить від тарифу Shodan; якщо ні, примітка
скаже, що ключ не має доступу.

**Shodan web (типово вимкнено).** Якщо ваш тариф Shodan не дає пошуку за IP через API,
задайте `[services] shodan_web = так` у `config.local.ini`. Тоді програма читає публічну
сторінку `https://www.shodan.io/host/<ip>` і бере з неї City/Country. Не частіше ніж раз
на `[shodan] web_interval_seconds` (типово 10, не менше), без входу й cookies, одна сторінка
на адресу за запуск. Якщо сайт показує перевірку чи капчу, відповідає 403/429 або на
сторінці немає City/Country, джерело вимикається до кінця запуску з приміткою «Shodan web
недоступний». **Автоматичне читання shodan.io може суперечити умовам Shodan; вмикаєте на
власний розсуд.** Працює, поки не зміниться верстка сторінки.

**Перевага малим населеним пунктам.** Якщо джерело назвало село чи райцентр, а не
обласний центр, його голос за місто важить у 1,5 раза більше (`[model] small_place_factor`;
1 вимикає): геобази за замовчуванням ставлять великі міста, тож малий пункт — сильніший знак.

**Ваше власне знання: територія оператора.** Якщо ви знаєте, де оператор насправді працює
(карта покриття, реєстр ліцензій), а реєстр каже «Київ», запишіть це в CSV і вкажіть
`[territory] file` (наприклад, у `config.local.ini`). Рядки мають вигляд `asn;коди_областей`,
наприклад `43633;UA-23,UA-12`. Області поза списком для цього ASN виключаються, хоч би що
казали джерела, і примітка про це повідомляє.

**Необов'язково: IP2Location LITE.** Безкоштовну локальну базу можна додати як ще одне
джерело: зареєструйтеся на lite.ip2location.com, завантажте `IP2LOCATION-LITE-DB3.CSV`
(IPv4) або `IP2LOCATION-LITE-DB3.IPV6.CSV` (IPv4 і IPv6), розпакуйте (наприклад, у
`data/`) і вкажіть шлях у `[ip2location] file` у `config.ini`. Без файлу джерело просто
вимкнене. Файл не завантажується в пам'ять, пошук іде прямо по диску. Не додавайте його в
git (він у `.gitignore`); IP2Location LITE вимагає атрибуції: «This site or product
includes IP2Location LITE data available from https://lite.ip2location.com».

**Traceroute (увімкнено за замовчуванням).** Для кожної адреси програма запускає
системний `traceroute` (Linux, `sudo apt install traceroute`; без нього джерело
пропускається) або `tracert` (Windows). З нього береться три речі. Час «туди й назад»
понад час найшвидшого вузла обмежує відстань (~100 км на 1 мс, `km_per_ms`), тож далекі
від точки виміру (`[traceroute] vantage`, Київ) області майже виключаються. Точка обміну
(`ix.net.ua`, `dtel-ix`) лише показує, де трафік передали в Києві, а не де ціль. Вузли
після неї належать стороні цілі: їхні назви (`*.zp.ua`) або адреса з RIPE мережі, якій
вони належать, дають голос. Назва вузла — це *спостережене* свідчення (0,75 / 0,55), а адреса
власника мережі — лише слабке *заявлене* (×0,4), бо це офіс, часто київський. Додає кілька секунд на адресу,
щонайбільше `[traceroute] timeout_seconds` (30). Вимкнути: `[services] traceroute = ні` у
`config.local.ini`.

### Крим

Крим і Севастополь — це Україна (АР Крим, UA-43; м. Севастополь, UA-40). Багато сервісів
записують їх як країну «RU». Якщо сервіс каже іншу країну, але його регіон чи місто кримські
(Сімферополь / Симферополь / Simferopol, Севастополь, Євпаторія / Евпатория, Керч / Керчь,
Ялта, Феодосія, Алушта, Джанкой, Бахчисарай, Саки, Красноперекопськ, Армянськ, Судак та
інші, українською, російською й латиницею), відповідь зараховується як звичайний голос за
АР Крим / Севастополь, без примітки «за межами України». Коди geofeed RU-CR / RU-SEV теж
розпізнаються. Використовуються лише *назви* регіонів, бо чужий числовий код (наприклад,
російський «43») означає інший регіон.

Geofeed кримських мереж часто лежить на доменах .ru, які місцевий DNS не знаходить
(«Temporary failure in name resolution»). Тоді програма питає адресу через DNS-over-HTTPS
(`[geofeed] doh_url`, типово `https://dns.google/resolve`) і з'єднується з нею напряму;
сертифікат при цьому перевіряється для справжнього імені сервера. У колонці «Джерела»
з'явиться «(через DoH)». `[geofeed] doh = ні` вимикає це.

### Усі населені пункти від 5000 мешканців (GeoNames)

Вбудований список має близько 300 пунктів. Щоб мати всі населені пункти України від 5000
мешканців, завантажте безкоштовний файл GeoNames (CC BY 4.0) у папку `data/`:
`wget -P data https://download.geonames.org/export/dump/UA.zip` (близько 3 МБ, розпаковувати
не треба). Тоді місто, яке називає Shodan чи геобаза, а нашого списку немає (наприклад,
Жашків), отримує свою область; з кількох однойменних обирається той, що в області, яку
називають інші джерела, інакше найбільший. Якщо місце так і не вдалося визначити, а вирішує
Shodan, область лишається «невідомо», а місто показується як «невідомо, можливо X», а не Київ.

### Інші сканери й сусіди по /24

Окрім Shodan програма може питати **Censys, Netlas, Criminal IP і ZoomEye**, яке місто вони
бачать для адреси (безкоштовні акаунти; ключі — у keys.ini, див. keys.example.ini; без
ключа сканер пропускається). З `[shodan] decisive = так` вирішує Shodan; якщо Shodan адреси
не знає — перший сканер, що її знає. Формати відповідей сканерів написано за їхньою
документацією; на живих сервісах ще не перевірено.

**Сусіди по /24.** Після запуску адреса, якої не знає жоден сканер, отримує місто, яке
мають більшість підтверджених сканерами адрес тієї ж /24 (щонайменше 2, і не менше 60 % з
них згодні), з цього запуску й з попередніх відповідей Shodan web: примітка
«за сусідами /24: Петриківка (5 з 6)».

### Перевірка однієї адреси

`python3 ip_geo_locator.py --ip 82.207.90.205` показує, що сказало кожне джерело для цієї
адреси (зокрема Shodan web), результат і примітки; файли не записуються.

### Sypex Geo, вимикання джерел, сервіси, що не відповідають

**Sypex Geo City** — необов'язкова офлайн-база. Завантажте «Sypex Geo City, UTF-8» з
https://sypexgeo.net/en/download/ (безкоштовно, ліцензія BSD), розпакуйте `SxGeoCity.dat` і
вкажіть `[sypex] file` (у config.local.ini). Голосує як інші геобази (0,55 / 0,40);
«російський» Крим зараховується як АР Крим / Севастополь.

**Кожне джерело має вимикач** у `[services]`: `ripestat`, `whois`, `geofeed`, `ptr`,
`maxmind`, `shodan`, `shodan_web`, `ip_api`, `freeipapi`, `ip2location`, `sypex`,
`traceroute` (`так` / `ні`). Пишіть їх у config.local.ini, наприклад `freeipapi = ні` для
списку кримських адрес. Блок налаштувань на початку запуску показує стан кожного.

**Сервіс, що не відповідає, вимикається до кінця запуску** після `[services] give_up_after`
(типово 5) таймаутів / помилок з'єднання / HTTP 5xx поспіль (0 — ніколи). Сервер geofeed,
що один раз не відповів або недосяжний, у цьому запуску більше не питається.

### Колонки таблиці й приклад

| Колонка | Що означає |
|---|---|
| IP | адреса або підмережа з вхідного файлу |
| Префікс (BGP) | анонсований префікс (RIPEstat) |
| ASN | автономна система |
| Провайдер | власник ASN (RIPEstat; інакше MaxMind / ip-api / FreeIPAPI) |
| Мережа (inetnum) | `netname` найбільш специфічного inetnum; «субвиділення», якщо мережа належить іншій організації або має статус `ASSIGNED PA` (дрібний провайдер на адресах апстріму) |
| Тип мережі | фіксована / мобільна / хостинг / невідомо |
| Область, Імовірність області, % | найімовірніша область |
| Місто, Імовірність міста, % | найімовірніший населений пункт (у дужках область, якщо вона інша); «можливо Українка 39%» — менш імовірний населений пункт поруч (та сама область або Київська агломерація) |
| Варіанти області / міста | топ-варіанти й «інше»; сума завжди 100 |
| Джерела | що сказало кожне джерело |
| Примітки | мобільний оператор, помилки сервісів, суперечність між рівнями тощо |

Приклад (`result.txt`, скорочено; провайдери вигадані):

```
IP              ASN      Провайдер       Тип мережі  Область       %   Місто     %   Варіанти міста
198.51.100.17   AS64500  ExampleNet LLC  фіксована   Чернігівська  77  Ніжин     63  Ніжин 63; інше 37
203.0.113.5     AS64501  Mobile Op       мобільна    м. Київ       35  Київ      12  Київ 12; інше 88
192.168.1.10                                                                         приватна / зарезервована
```

`result.json` містить усе: кожне спостереження кожного джерела, ефективну надійність, усіх
кандидатів з імовірностями, дату запиту й налаштування моделі.

### Як читати ймовірності

Відсотки розраховуються з **оцінок надійності** джерел, які задано «на око» в розділі
`[model]` файлу `config.ini`, із загальною поправкою `correction_percent`. Вони показують
**відносну впевненість** програми: який варіант імовірніший і наскільки джерела згодні між
собою. Це **не** виміряна точність: калібрування за еталоном не робилося. Модель описано в
[docs/METHOD.md](docs/METHOD.md).

Щоб довіряти джерелу більше чи менше, змініть його значення (від 0 до 1). Наприклад, якщо
назви міст у whois у вашому регіоні рідко правильні:

```ini
whois_city = 0.50
```

Щоб зробити всі відсотки обережнішими, збільште поправку:

```ini
correction_percent = 20   ; кожна надійність множиться на 0.8
```

З одним джерелом (whois, надійність області 0.85, поправка 10 %) область отримує
0.85 × 0.9 ≈ 77 %. Два незалежні джерела, що збігаються, дають більше значення; джерела, що
суперечать одне одному, ділять імовірність між своїми варіантами.
