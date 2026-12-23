# Inspect COMSOL history before freezing a case

Use this local read-only command on authorized author artifacts. Keep output private. Model actions can include filenames, confidential parameters and arbitrary text. Never run an action or send the transcript to a provider. Use reviewed excerpts with original SHA-256 and XML line numbers.

~~~sh
python scripts/native_history.py first.mph second.mph > private-history.json
~~~

The command reads only the root dmodel.xml member in memory. It does not start COMSOL, extract files, change a ledger or submit a job. The API is server.mph_history.inspect_history(paths). Its report has diagnostic scope only. Each source records file and XML digests. Source indices follow argument order.

Each snapshot references the entire ordered action prefix through one compute, evaluation or export event. Identical prefixes share one entry and list all origins. Keys hash length-prefixed UTF-8 action text after XML decoding and trimming. Matching prefixes indicate shared history. A differing prefix does not establish independence.

~~~python
from server.mph_history import inspect_history

report = inspect_history(["first.mph", "second.mph"])
for key, event in report["snapshots"].items():
    if event["kind"] != "compute":
        continue
    source = report["sources"][event["origins"][0]["source"]]
    for row in source["actions"][:event["through"]]:
        if row.get("method") in {"active", "set", "setIndex", "named", "rename", "remove"}:
            print(row["line"], row["target"], row["args"])
~~~

For each candidate run, trace geometry activation, mesh, selection membership, parameter renames, inlet speed, material expressions and numerical operators in order. Check changes between compute and evaluation separately. Record whether velocity is a mean of speed or a mean axial component and distinguish domain pressure range from boundary-mean pressure drop. Look for result table removal and export. Compare the frozen score, historical formula and other diagnostics separately. If definitions conflict, retain the frozen contract and report the conflict for review.

This is an action trace, not an interpreter of defaults, selections or solver outcomes. A recorded sweep or setResult cannot establish that a point converged or appeared in a publication. Missing or opaque commands require review. Preserve original submission times, acceptance rules and independent reopen requirements.

Limits per call include eight regular MPH files, 128 MiB per archive, 16 MiB per XML member, 32 MiB total XML and 512 recognized events. DTDs, ambiguous root entries, encrypted members and unsupported compression fail closed. No raw author attachment or generated report belongs in a public commit.
