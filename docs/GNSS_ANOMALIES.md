# GNSS Anomalies (experimental)

Open **Status → GNSS Anomalies** as an administrator. Derived historical
diagnostics use the existing Meshtastic position packet history in SQLite
(read-only). There are no changes to packet routing, the node map, RF, MQTT,
or ACK handling. The report uses completed UTC calendar days, omitting
today and yesterday, and is limited to 30 days and 250,000 input rows.

A valid position observation is comparable only if a preceding baseline
exists within 24 hours, and a jump of at least 50 km at an implied speed above
1,200 km/h is flagged. A flagged observation is not promoted to the baseline.
After 24 hours without a usable baseline the next observation starts a new
one. Counts are reception observations, not unique packets. Spoofing is a
hypothesis, not a verified diagnosis; stale MQTT observations, identity
collisions, coordinate rounding and timestamp uncertainty can produce false
positives or negatives. A node with no previously observed position cannot
be classified. Reports are limited by existing packet retention.

The map shows only approximately 11 km grid cells (center within 10 km of earlier reported coordinates) of **corroborated previous reported regions**
aggregated across the period, with at least two distinct sources per cell (experimental threshold).
No individual identifiers or precise coordinates are returned by the API.

An origin needs two nearby observations (within 20 km, at least 60 seconds
apart). A return after an implausible jump can corroborate the earlier
reported region retrospectively within the analysis window. A plausible
relocation or stale baseline starts a new unconfirmed region. If a jump
has no corroborated previous region, it remains in the anomaly count
but is excluded from the map. Confirmed regions below the distinct-source
threshold are also counted separately. Corroboration does not prove the
earlier reported region is the device's real location.

**Last Detected** lists up to 30 qualifying previous reported regions by most recent UTC
day, with observation counts and the nearest populated place to each cell's
center. Selecting an entry focuses the corresponding aggregate area on the
map and opens the same detail popup as clicking the map cell. The popup shows
period observation count, distinct-source count, share of all suspected
observations and daily counts (UTC). Daily counts are shown only for days
with at least two distinct sources in that cell; observations below this
threshold are counted together without day-level details. No individual
source IDs, precise positions, exact timestamps or jump endpoints are shown.
The country is the catalogued country of the nearest listed place,
not a boundary lookup or the device's true whereabouts.

Place names are resolved entirely offline from the bundled Natural Earth
1:10m populated places simple data (public domain, 7,342 records). The
compact catalog contains names, country labels and public city coordinates.
Source: https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-populated-places/
Source GeoJSON blob: 4da9c6b27b5cd41d7c930ea9cd0c1f84548b65fb.
No anomaly coordinates are submitted to a geocoding service.
