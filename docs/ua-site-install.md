# Strict local site installation and recovery (F00, DT-020)

Skill copy and Python installation do not register a strict host. There is
now an explicit one-time elevated Windows installer that consumes actual
administrator-owned site inputs. It does not grant resource or scientific
authority, create accounts, migrate an unknown baseline history, or run a
solver. Ordinary project intake and execution require no repeated installer.

## Initial installation

The retained `ua-site-install/1` JSON is a private, protected local site
configuration, not a project approval. Supply the actual local host ID,
administrator SID, loaded source fingerprint, existing protected
`manifest_root` and `layout_root`, and `services` entries. Each service entry
has `kind`, `task_name`, `service_sid`, `executable_sha256`, `dynamic_role` and
exactly one of:

- `action`: `executable` (absolute installed path), `arguments` (array of the
  existing fixed CLI arguments), `logon` (`PASSWORD` or `S4U`), and `boot`
  (boolean). The installer constructs the actual task definition. Dynamic
  roles are demand-started with the existing exact parameter placeholders;
  they cannot have a boot trigger. Networked role providers cannot use S4U.
- `definition`: `{path,sha256}` of an existing protected reviewed XML task
  definition, for restoration. The installer does not infer missing task
  definitions from a failed query, or reuse another site's account.

The site administrator selects actual separately enrolled account identities,
protected directories, original resource/node trust and service configuration
references. For password-logon accounts, the local elevated installer uses a
non-echoing prompt; never place credentials in JSON, arguments, logs or chat.
The installer does not create these identities, keys or trust itself. S4U is
only appropriate to local services with no network or encrypted-file needs.

Run the normal installer with `-StrictSiteRequest` and
`-StrictSiteRequestSha256`, or from the actual installed candidate interpreter:

    python -I -m server.ua_site_provision --request <protected-site-json> --sha256 <actual-sha256>

It creates missing scheduler folder/tasks using create-only registration,
verifies exact readback and publishes the existing `ua-enrolled-service-layout/1`
format. An existing conflicting definition is not overwritten. Lost responses
are reconciled by rerunning the same original request. It also records the
original manifest directory in the machine registry. Registration does not
prove process readiness or scientific isolation. Start/readback through the
existing enrolled-service and project-intake entries remains necessary.

For a previously commissioned host that already has its actual protected
manifest publication root, the minimal registration is:

    python -I -m server.ua_host_entry --register-site-locator <actual-protected-manifest-root>

`HKLM\SOFTWARE\Paper2Simu\StrictHost` stores only discovery metadata. On
scoped Scheduler absence the ordinary strict entry reads this durable locator
before legacy process hints, and still authenticates original manifest and
project bindings. A pre-inventory Scheduler backend failure also permits use
of this durable locator, but never a process-only hint; access denial,
ambiguity and incompatible bindings remain blocking. Registration is
idempotent for identical input; conflicts and malformed state are not bypassed.
CLI failure retains the original Scheduler query stage and HRESULTs, and
distinguishes missing durable/process locator configuration from the absence
of a case in a known publication directory. A missing locator is not proof
that the original manifest was never published. No automatic re-enrollment,
new grant or clock creation follows from these diagnostics.

## Evidence and remaining scope

Controlled Windows API tests use real installer, locator writer, layout
publisher and enrolled-service consumer, replacing only OS/ACL boundaries.
The production-composition tests continue from actual signed project and
manifest producers through strict discovery and controlled vendor execution.
Neither constitutes a fresh Windows account/credential setup, live isolation
observer, legacy task migration or field/native acceptance. Unknown original
history remains UNKNOWN; never create a replacement clock or grant to force
progress. No PC10 or PC9 cutover is authorized by these tests.
