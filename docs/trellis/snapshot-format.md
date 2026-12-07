# Metro snapshot format

JSON object with schema "p2s-metro-snapshot/1", label (string), observed_at (ISO 8601 string or null), scope (string; redacted host, build, profile, operation), stations (object keyed by registry ST IDs). Each value has state (one registry state), evidence (nonempty redacted citation for states other than UNKNOWN/NOT_RUN), note (string). Missing stations show UNKNOWN. Imported records are explicitly unverified external assertions. The demo does not infer applicability, dependencies or trust from imported text. Full integration must validate evidence against canonical sources and exact scope before promoting PASS. Never paste private log content, full paths or credentials. The display never sends data to a server.

Example:
```json
{"schema":"p2s-metro-snapshot/1","label":"Unobserved checkout","observed_at":null,"scope":"development; field unobserved","stations":{"ST-013":{"state":"NOT_RUN","evidence":"","note":"No native test performed"}}}
```
