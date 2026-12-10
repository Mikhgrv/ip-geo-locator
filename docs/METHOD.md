# Probability model

This document describes how `src/ip_geo_locator/scoring.py` turns the answers of the
sources into probabilities. The code and this text must stay in sync.

## 1. Observations

Every source returns zero or one `Observation(source, oblast_code, city_key,
reliability_oblast, reliability_city, details)`:

- oblasts are ISO 3166-2:UA codes (`UA-74` Chernihiv oblast, `UA-30` Kyiv city,
  `UA-32` Kyiv oblast, …; 27 units in total);
- cities are keys from `data/ua_places.csv`. A city that is not in the list is kept as
  `?<normalised name>` instead of being dropped;
- a source may name only the oblast or only the city; it then votes only on that level.

The base reliabilities `r` come from `[model]` in `config.ini`.

## 2. Combination: naive Bayes with a symmetric error

Each level (oblast, city) is computed separately. Let `K` be the number of possible values:
27 for oblasts, `city_count` (default 460, about the number of cities of Ukraine) for cities.
If the sources name more distinct values than `K − 1`, `K` is raised to `n + 1`.

A source with reliability `r` is assumed to name the true value with probability `r` and,
when it is wrong, to name any of the other `K − 1` values with equal probability. With a
uniform prior, the likelihood of a candidate `c` is

```
L(c) = Π_s  [ r_s                 if source s named c
              (1 − r_s) / (K − 1)  otherwise ]
```

All values nobody named share the same likelihood, so together ("other") they get

```
L(other) = (K − n) · Π_s (1 − r_s) / (K − 1)
```

where `n` is the number of named candidates. Everything is normalised so that
`Σ L(c) + L(other) = 1`.

Consequences:

- one source: `P(c) = r`, `P(other) = 1 − r`;
- two independent sources that agree give more than either alone;
- sources that disagree split the probability between their candidates.

## 3. Corrections of r

Applied in this order before combining:

1. **Global correction** `correction_percent`: `r_eff = r × (1 − correction_percent / 100)`
   for every source and level.
2. **Mobile network** (ASN in `mobile_asns` or the `mobile` flag from ip-api): for the
   geolocation services and PTR, the city reliability is multiplied by 0.3 and the oblast
   reliability by 0.6. The network type becomes "мобільна". The `hosting` flag of ip-api
   sets the type "хостинг" (no change of r).
3. **Accuracy radius** (MaxMind `accuracy_radius`, city level only): ≤ 25 km — no change;
   ≤ 100 km — ×0.85; ≤ 500 km — ×0.6; larger — the city vote is ignored.
4. **Correlated geolocation services.** MaxMind, ip-api and FreeIPAPI partly use the same
   input data, so they are not independent. Every factor of these services in `L(c)` and
   `L(other)` is raised to the power `1/√m`, where `m` is the number of these services that
   answered with a location. Three services repeating one another therefore count roughly
   like `√3 ≈ 1.7` services instead of 3 and cannot produce a false 99 %.
5. **Operator territory** (`[territory]`): a hard constraint, filled by the user from
   what they know (licence register, coverage maps). Candidates outside the oblasts listed
   for the ASN get probability 0, however many sources name them; when nobody names an
   allowed oblast, up to five allowed oblasts are shown as equal candidates. The note
   «за файлом територій ASxxx працює лише в: …» marks when it overruled a source.

6. **Kyiv agglomeration.** Geolocation databases usually report any address of Kyiv
   oblast near the capital as "Kyiv". For a vote of a geolocation service (MaxMind,
   ip-api, FreeIPAPI, IP2Location) for the city Kyiv, a candidate settlement of Kyiv
   oblast gets the factor `max((1 − r)/(K − 1), 0.03·r)` instead of `(1 − r)/(K − 1)`;
   on the oblast level a vote for `UA-30` gives `UA-32` the factor
   `max(miss, 0.2·r)`. Without this, three services saying "Kyiv" would push a suburb
   named by whois or PTR down to about 1 %. Votes of whois, PTR and geofeed get no
   such credit.

7. **Kyiv as a fallback of the databases.** Geolocation databases often put regional
   Ukrainian networks into Kyiv (the ISP's registration, an upstream in Kyiv, or the
   capital as a default). When whois, geofeed, PTR or the traceroute path name an oblast
   outside Kyiv city and Kyiv oblast, the databases' votes for `UA-30` and for the city
   Kyiv are multiplied by 0.15. Votes of the databases for other
   cities are not touched.

No observation at all → the level is "невідомо" without percentages.

## 3a. Where whois text is read

The whois-text source looks for place names in this order and uses the first part that
names one: inetnum (`netname`, `descr`, `address`) with the full reliability; the most
specific route/route6 `descr`/`remarks` ×0.8; the organisation object (`address`,
`org-name`) ×0.6; the aut-num (`descr`, `remarks`, `as-name`) ×0.5. Organisation and
aut-num texts often show the ISP's head office, hence the lower trust.

## 3b. Traceroute: observed evidence

`excess = min RTT to target − baseline`, where the baseline is the smallest RTT of any
router (not hop 1: home routers and Wi-Fi often answer slower than routers farther
away) or `[traceroute] baseline_ms`. `max_km = excess · km_per_ms + 100 km`; oblasts
whose centre minus their reach (110 km, Kyiv oblast 150 km, Kyiv 20 km) lie farther from
the vantage point are ruled out like a territory (intersected with the territory file).
An exchange point (`ix.net.ua`, `dtel-ix`, `ua-ix`) marks the hand-over in Kyiv and is
never a vote; routers before it are our own side and never vote. Of the routers after
it (or, without one, within 2 ms of the target) the nearest to the target votes with
`traceroute_oblast`/`traceroute_city` (0.75/0.55) when its *name* names a place. Without
such a name, the RIPE address of the network owning the router is used, but only as a
weak *declared* vote (×0.4, source «власник вузла»): it is the owner's office, which for
a regional network is often Kyiv (at most two RIPE DB searches per address).

## 3c. No source decides alone

* A city vote for a settlement that is not an oblast centre or one of the biggest cities
  (including villages missing from the dictionary) gets `r_city × small_place_factor`
  (1.5, at most 0.9): databases fall back to big cities, so a small place is more telling.
  Villages missing from the dictionary keep the oblast their source gave.

* Declared (geofeed, whois, PTR) and observed (traceroute) evidence vote separately.
* Any declared or observed place outside the Kyiv agglomeration makes the databases'
  "Kyiv" a likely fallback (×0.15, item 7).
* A geofeed saying Kyiv while whois or the path name another oblast gets ×0.6.
* The best candidate is capped at 95% (99% when the observed path agrees); the rest
  goes to "other".
* The city level is nested in the oblast level: `P(city) = P(oblast) · P(city | oblast)`,
  where `P(city | oblast)` combines only the city votes inside that oblast (about
  `city_count / 27` places to choose from). Kyiv city is its own oblast. So the best city
  always lies in a likely oblast, and a city never gets more than its oblast.
* The note «джерела розходяться» lists the leading oblast and the strongest other one
  with their sources; a place named by the registry or the path is shown even when the
  model gives it little weight.

## 4. Consistency

The city is shown together with its oblast. If the most probable city lies in a different
oblast than the most probable oblast, the note "суперечність між рівнями" is added and the
oblast of the city is shown in brackets. When a less likely variant is a known settlement
in the same oblast or in the Kyiv agglomeration and has at least 1 %, it is shown next to
the main city: `Київ, можливо Українка 39%`.

## 5. Rounding

The table shows the top `top_variants` candidates and "інше" (the remaining named
candidates plus the "other" mass) as whole percents. The largest remainder method is used,
so the shown numbers always add up to exactly 100.

## 6. Assumptions

- **Independence** of sources (except the correction for the geolocation services).
  In reality whois, PTR and geofeed are all written by the same ISP and may share
  the same mistake.
- **Uniform prior**: every oblast (and every city) is equally likely before looking at the
  data. Kyiv is in reality much more likely than a small town; this is deliberately ignored.
- **Symmetric errors**: a wrong source picks any other value with equal probability. In
  reality errors concentrate on neighbours and on the capital (head office addresses).

Because of these assumptions, agreement of several sources on the **city** level quickly
gives values close to 100 %: with `K = 460` a single agreeing vote changes the odds by a
factor of several hundred. Treat high city percentages as "the sources agree", not as
"certainly correct".

## 7. Known limitations

- **CGNAT and mobile operators**: thousands of subscribers from different regions share
  the same address; the city is almost never determinable.
- **Binding to the office**: whois addresses, PTR names and commercial databases often
  point to the ISP's head office (often Kyiv) rather than to the subscriber.
- **Small settlements**: they are missing from `ua_places.csv` and from commercial databases,
  so they end up as the nearest bigger town or as "other".
- **VPN, proxies, hosting** reflect the server, not the user.

## 8. Why the reliabilities are estimates "by eye"

No reference set of addresses with a known true location was available, so `r` values were
not measured. They express the expected ordering of sources (geofeed > whois > PTR > MaxMind
> ip-api > FreeIPAPI) and are deliberately moderate. `correction_percent` multiplies all of
them by the same factor, making the output more cautious without changing which variant
wins. If a reference set becomes available, the right `r` for a source is simply the share
of addresses for which it named the correct value.
