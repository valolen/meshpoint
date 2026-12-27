# GNSS Anomalies (experimental)

Open **Status → GNSS Anomalies** as an administrator. Derived historical
diagnostics use the existing Meshtastic position packet history in SQLite
(read-only). There are no changes to packet routing, the node map, RF, MQTT,
or ACK handling. The report uses completed Kyiv calendar days, omitting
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

The map shows only approximately 11 km grid cells (center within 10 km of the reported coordinates) of **reported anomalous coordinates**
aggregated across the period, with at least two distinct sources per cell (experimental threshold).
No individual identifiers or precise coordinates are returned by the API.

Optionally download the historical Kyiv City daily CSV from
https://air-alert-stat.com/en/open-data (date and alert_seconds columns),
choose it in the GUI and click **Import archive**. The import replaces
the prior archive with validated historical daily durations, saved locally
beside the packet database as gnss-alert-daily.csv. Current/recent days are
ignored. Missing dates are unknown, not zero. Daily juxtaposition does not
establish a causal connection with GNSS anomalies. No live alert service or
automatic fetching is provided.
