# Development guide

## Architecture

```
ip_geo_locator.py / ip_geo_locator_gui.pyw   launchers (add src/ to sys.path)
src/ip_geo_locator/
  cli.py          argparse, console output
  gui.py          tkinter window (no processing logic)
  runner.py       pipeline shared by CLI and GUI: read → look up → score → report
  config.py       config.ini + keys.ini → Settings (validation, Ukrainian messages)
  input_reader.py IP / CIDR extraction from each line
  places.py       Gazetteer: normalisation, alias lookup, search in free text
  http.py         urllib client: timeout, User-Agent, error kinds
  sources/        one module per data source (+ territory constraint)
  scoring.py      probability model (docs/METHOD.md)
  report.py       CSV / TXT / JSON / console table
```

There is no global mutable state. `Settings`, the `HttpClient` and the `Gazetteer` are
passed explicitly, so tests replace them with fakes.

## Data flow

1. `input_reader.read_input` → list of `InputEntry` (valid, invalid, duplicates merged).
2. `runner.Processor.process` for each entry:
   - private / reserved / invalid entries get a note and no requests;
   - every enabled source is called in order (RIPEstat first; whois text and geofeed use
     the whois data it puts into `LookupContext.shared`);
   - RIPEstat also shares the most specific route object, the aut-num object and the
     organisation object for the whois-text source; one RIPE DB REST search
     (`search.json?query-string=<ip>`) fills the inetnum attributes RIPEstat left out
     (e.g. `geofeed`), the organisation and the route; failures go to `info`;
   - each source returns a `SourceResult` with observations, notes, a short summary and
     `info` (ASN, provider, mobile flag, …); errors never propagate;
   - provider, ASN, inetnum and network type are taken from the results;
   - `scoring.score` computes the oblast and city distributions.
3. `report.write_reports` writes the formats from `[output] formats`.

The GUI runs `runner.run` in a worker thread and receives progress and results through a
`queue.Queue` that the main thread polls with `after()`.

## Adding a source

1. Create `src/ip_geo_locator/sources/<name>.py` with a subclass of `sources.base.Source`:

   ```python
   class MySource(Source):
       name = "my_source"

       def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
           data = self.http.get_json(URL.format(ip=ctx.ip))
           result.raw = data
           oblast = self.gazetteer.find_region(data.get("region"))
           city_key, label = self.gazetteer.city_key_or_unknown(data.get("city"))
           result.observations.append(self.observation(oblast, city_key, city_label=label))
           result.summary = label or self.gazetteer.region_name(oblast)
   ```

   Raise or let `HttpError` propagate; `Source.lookup` turns it into a note.
2. Add the name constant and label to `models.py` (`SOURCE_LABELS`; add it to
   `GEO_SERVICES` if it is a commercial geolocation database).
3. Add `my_source = так` to `[services]` and `my_source_oblast` / `my_source_city` to
   `[model]` in `config.ini`; add the defaults to `config.DEFAULT_RELIABILITY` and the name
   to `SERVICE_NAMES`.
4. Register it in `sources/__init__.py:build_sources`.
5. Save real example answers in `tests/fixtures/` and add tests in `tests/test_sources.py`
   using `FakeHttp`.

Check the current documentation of the service (URL, parameters, JSON fields, limits)
before writing the code.

## Changing source reliability

Users change `[model]` in `config.ini`. Defaults live in `config.DEFAULT_RELIABILITY`; keep
them equal to the values in the shipped `config.ini`. The meaning of the numbers is
described in `docs/METHOD.md`.

## Tests

```
python -m unittest discover -s tests
```

Run from the project root. The tests never use the network: HTTP is replaced by
`tests/helpers.FakeHttp`, PTR by a resolver function. They must pass on Windows and Linux
with Python 3.8+.

## Code style

- PEP 8, lines up to 100 characters, type hints everywhere
  (`from __future__ import annotations`, `typing.List` / `Optional` for 3.8).
- All comments and docstrings in English; user-facing texts (output, errors,
  `config.ini` comments) in Ukrainian.
- `logging` for diagnostics, the level comes from `[output] log_level`.
- Standard library only.
- Git: small meaningful commits, imperative English messages ("Add ip-api source").

## Updating the dictionaries

`data/ua_regions.csv` — `iso_code;name_uk;aliases` (aliases separated by `|`). All 27 units
must be present; add new spellings that services return to `aliases`.

`data/ua_places.csv` — `key;name_uk;oblast_code;aliases`:

- `key` — lower-case official Latin transliteration with `-` instead of spaces (add
  `-<oblast number>` when two places share a name);
- `aliases` — Ukrainian name, official transliteration, old or Russian-based spellings
  (`Chernigov`, `Nezhin`). The official transliteration of `name_uk` and the variant
  without spaces are also added automatically when the file is loaded.

### Extending from the KATOTTH codifier

The official list of settlements is the Codifier of administrative-territorial units and
territories of territorial communities (КАТОТТГ), published by the Ministry of Development
of Communities and Territories as an Excel/CSV file.

1. Download the current codifier and open it in a spreadsheet.
2. Keep rows of category `M` (cities) and, if needed, `T` (urban-type settlements) and `C`
   (villages) for the oblasts you care about.
3. The first level code (`UA05…`, `UA74…`) gives the oblast: take the two digits after `UA`
   and write them as `UA-74`. For the 24 oblasts the numbers match ISO 3166-2:UA; the
   exceptions are Crimea (`UA01` → `UA-43`), Kyiv city (`UA80` → `UA-30`) and Sevastopol
   (`UA85` → `UA-40`).
4. For every row write `key;name_uk;oblast_code;aliases`. The aliases can start with the
   Ukrainian name only; the loader adds the transliteration.
5. Add old spellings that you see in whois/PTR data of local ISPs.
6. Run the tests: `test_places.py` checks that every alias resolves to its own key and that
   every oblast code exists. Avoid short or common-word names (rivers, words like
   "Desna") that would create false matches in whois text.
