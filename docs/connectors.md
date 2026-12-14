# Installation and connectors

Start with [native Java](comsol-editable-native.md) for COMSOL. The Windows installer now defaults to the native environment. All MCP sections below require the optional `.[mcp]` extra or the installer flag `-WithMcp`. MPh-only deployments can install `.[mph]` instead. The legacy PC10 candidate installer includes MPh without MCP.
Install into a new directory and dedicated Python 3.10+ environment. `scripts/install.ps1` creates .venv and installs the complete source editable. A licensed COMSOL installation must already exist. The source directory must remain available after editable installation.

For stdio, configure the client with the absolute `.venv/Scripts/python.exe` path, arguments `-m server.main serve --transport stdio`, and the same runtime checkout as cwd. Add `--expected-version 0.6.6` to the connector arguments to catch a launch from an unexpected runtime. Set `COMSOL_OUTPUT_ROOT` to a writable research directory. Optional `COMSOL_VERSION=6.4` selects a discovered installation. `COMSOL_ROOT` must match that installation, not merely point to another directory. `COMSOL_ALLOW_CODE=1` enables trusted operator code through MCP; it is not required for Inspector and is not a sandbox.

## Client–server and licensing

Interactive agent work should use a **COMSOL Multiphysics Server** session (`comsolmphserver` / Launchers), not **COMSOL Server™** (app deployment). Read `comsol_status` for `standalone`, `host`, and `port`. Same-machine Desktop client + Multiphysics server is allowed on any license type; client and server on **different** computers require a Floating Network License (FNL). See COMSOL KB 1299 and the 6.4 client–server documentation linked from [agentic official alignment](agentic-official-alignment.md).

After connect, resolve tracked model identity before edits. Connectivity smoke: `param_set` / `param_get` round-trip. If MCP is down, restore it rather than automating the Desktop UI. Persist agent step sources and logs under `COMSOL_OUTPUT_ROOT/.../audit/` ([agent-audit-trail](agent-audit-trail.md)).

To install only skill discovery files, run `python scripts/install_skill.py --skills-dir <client-skills-directory>`. It refuses an existing destination. This does not install dependencies or configure a connector. Clients with an Upload Skill feature require that separate action; local copying does not prove visibility.

For HTTP/SSE, use scripts/start-mcp.ps1 with the desired transport. Bind localhost unless external access is explicitly needed. The launcher preserves its local token and refuses conflicting credentials. Use an Authorization: Bearer header and an HTTPS reverse proxy for external transport. Never send tokens in chat. Skill upload, dependency installation, MCP connection, tool discovery and license availability are separate checks.

For recurring or overnight jobs, follow [scheduled connection recovery](scheduled-connection-recovery.md) to verify the registered provider from a scheduled turn and preserve existing jobs across recovery and cutoff. For a `502` from a registered local HTTP endpoint, use the [loopback HTTP 502 check](scheduled-connection-recovery.md#loopback-http-502).

## Submission window and recovery

1. Install the runtime from the version-matched checkout. Point the host connector at that checkout's absolute interpreter and working directory. Check the local interpreter with `python -m server.main --version`. After the host reloads, check the live `paper2simu_version`, `runtime_root`, `python_executable` and `output_root` in `comsol_queue_status`. For HTTP/SSE, use `scripts/start-mcp.ps1 -Transport streamable-http -ExpectedVersion 0.6.3` or specify the existing transport. Retain the original `COMSOL_OUTPUT_ROOT`, transport endpoint and credentials. In Codex, `codex mcp list` verifies the configured connector. The version reported by the live tool verifies what actually started.
2. Before each queued study or case, read `comsol_queue_status.submission_budget`. It reports used, limit and remaining for the active queue and cumulative submissions. `window.remaining_seconds` and `window.expires_at_unix` report the current deadline. `window.expires_soon` flags the final 10% of the window, up to one hour, whenever status is queried. In that interval, record a checkpoint path, the server/model/study identity and accepted job IDs. Save the model to a new checkpoint while the JVM is idle. A status snapshot is advisory. The server rechecks all limits when admitting each job.
3. If a submission returns `SUBMISSION_BUDGET_EXHAUSTED`, read `submission_budget.block_reasons` for every cause. For `ACTIVE_JOB_LIMIT_REACHED`, poll existing jobs. For `TOTAL_SUBMISSION_LIMIT_REACHED`, have the operator review the configured cumulative limit and preserve `job-manifests`. For `SUBMISSION_WINDOW_EXPIRED`, an authorized local operator can open a new window on the live process. A successful COMSOL connection diagnoses connectivity only. When a job already has an ID, consult its status and native error for solver or license failures.
4. To renew the current window, run this in a trusted terminal on the simulation machine using the connector's runtime and the same `COMSOL_OUTPUT_ROOT`. Replace the example ID with the live `runtime_id` from `comsol_queue_status`.

   ```powershell
   .\.venv\Scripts\python.exe -m server.main renew-window --runtime-id "<runtime_id>" --reason "Resume approved diagnostic studies"
   ```

   This local command writes a record under `submission-window-grants/<runtime_id>/` with the OS account, time and reason. The live process reads the grant on the next status or admission call. The new window starts at grant time and uses the configured duration. Verify its grant ID and remaining budget before submitting pending work. A grant applies only to that runtime and leaves the active/cumulative limits and COMSOL connection intact. Use a single owner per output root and keep the local grants with the job journal.
5. To upgrade an already running connector, let active jobs finish and save an explicit model checkpoint before reloading. In COMSOL Desktop keep the Multiphysics server running if prompted. Reopen the MCP session through its host, or gracefully restart the separately launched HTTP/SSE process. Reconnect to the verified Multiphysics endpoint and confirm the model identity. If the new connector lacks the in-memory model handle, load the saved checkpoint with `model_load`. Keep prior job IDs and reconcile `recovery_pending` against saved artifacts and native state before submitting any pending work. A recovered manifest is historical and cannot establish whether its solve finished.

On v0.6.1, use `comsol_execution_capabilities` for the live runtime fingerprint and supported stop scope. Use a stable `operation_id` for each new submission, scoped to the one writer of this output root. After a lost receipt, call `comsol_job_status(operation_id=...)` against the original journal. Existing IDs return their original receipt or report a request conflict; an absent record leaves the operation unknown. Restored jobs retain their original runtime ID when known. Only interrupted or unresolved jobs enter `recovery_pending`; prior terminal states remain historical. See [cross-host comparison](cross-host-capability-contract.md).

Official references are the [MCP lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle), [MCP tool results and errors](https://modelcontextprotocol.io/specification/2025-11-25/server/tools), [Codex MCP setup](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) and [COMSOL 6.4 client/server recovery and preferences](https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/comsol_ref_running.38.20.html). The submission window is configured by Paper2Simu.

## Fluent (official PyFluent MCP)

Fluent is a separate MCP provider and Python environment from the COMSOL skill package. Install and register official `ansys-fluent-mcp` (`ansys/pyfluent-mcp`); this repository does not ship a Fluent connector binary. A licensed local Fluent installation is required for live `connect` / solve tools.

Before launch retries on Windows agent hosts, confirm the **actual launch identity** can write `%APPDATA%\Ansys` (Ansys licensing client dynamic port files) and the configured session-log directory. CodexSandboxOnline write failures with `Unable to write port to ...\AppData\Roaming\Ansys\ansyscl...` are a documented LAB failure mode; listening on an ephemeral ACL port without a writable port file is still BLOCKED. See [Fluent licensing preflight](fluent-licensing-preflight.md). License smoke tests consume seats; read utility output and logs rather than trusting exit code 0 alone. Connection health is not paper-reproduction acceptance.

For a Windows launch that checks out a license and then stalls at compute-node startup, follow [Windows MPI startup preflight](fluent-windows-mpi-preflight.md). Use the installed provider's launch schema and verify the effective Fluent arguments.

For scheduled reproduction enable the persistent case clock and check the actual running fingerprint per [v0.6.1 reliability](runtime-reliability-v0.6.1.md). The old shared JVM still cannot stop an active solve independently.

For the optional Windows isolated batch backend integrated via PR #35, follow [isolated executor deployment and scope](isolated-executor-v0.6.1.md). Do not enable production isolated execution until resource ownership, permissions, matching runtime fingerprint and controlled native tests have been verified. Existing shared JVM hard deadline restrictions remain in effect.

## v0.6.6 candidate route precedence

Native-first route selection is described in [native-first-v066.md](native-first-v066.md). The connector configuration above remains the MCP fallback installation contract; it does not require MCP for separately admitted native execution. Never use an unresolved original job as a reason to launch a replacement.
