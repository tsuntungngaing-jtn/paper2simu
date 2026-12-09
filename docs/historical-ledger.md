# Historical job reconciliation ledger

A clearance covers one unresolved, uncoordinated legacy manifest in one enrolled output root. It can lift that manifest’s resource block while the original job remains historical. The original submission counts once toward the cumulative submission cap in every participating output root. Clearance consumes no active job slot. A coordinated claim, an ambiguous operation, another unresolved job, Case Clock, native solve status and scientific acceptance retain their own checks.

## Local administration

Use the existing v0.6.1 coordination database on its original host and filesystem. Stop new submissions during the configuration change. Inventory every participating client and root, and back up the original database and evidence through the deployment’s supported procedure. Enroll authorized roots using the existing coordination provisioning procedure. Unregistered clients require separate isolation.

1. Configure the same absolute `PAPER2SIMU_COORDINATION_DB` and the same `PAPER2SIMU_RESOURCE_ID` for all participants. Configure `PAPER2SIMU_RECONCILIATION_TRUST` with the absolute canonical path to the local authority policy. Keep the canonical policy path, coordination database and sibling receipt database outside every enrolled writable output root. Initialization, append and admission check this separation, including roots enrolled after initialization, and reject files with multiple hard links. Before deployment inspect the effective Windows ACLs or POSIX ownership and permissions on these files and all parent directories. Only authorized deployment identities may replace, rename, or relink protected files. Give participating service identities the database access required by coordination and read-only access to the policy and receipts. Pin these assignments in the deployment configuration. Path checks alone cannot validate inherited ACLs or protect a process running with administrator privileges. Runtime service accounts require read access to the policy, receipts, manifests and original evidence. Protect evidence against concurrent external modification.
2. Run `python -m server.historical_ledger init` once from the authorized local administration environment. Initialization validates the original database and creates a sibling file ending in `.historical.sqlite3` with exclusive creation. It binds the canonical coordination path, device/file identity, local host, resource ID and trust-policy path. A moved or replaced database requires a separate reviewed migration.
3. Obtain the independent review and resource administrator signatures over the supported statement and the exact review. Keep private signing keys outside both Runtime and MCP. Run `python -m server.historical_ledger append ABSOLUTE_MANIFEST_PATH PACKET_JSON` locally. The packet must verify against the deployment policy. Replaying the exact receipt returns its original digest. A conflicting receipt for the same manifest or job blocks.
4. Configure participating v0.6.2 Runtime processes with the same trust path and reload them through their supported lifecycle. Every new reservation verifies the stored packets, original files, current signer authorizations and all enrolled histories under the coordination lock. An unreadable sidecar or revoked key blocks admission. A claim already held by a coordinated job still requires the original native-stop proof. MCP has no historical clearance command.

## Rollback and limitations

For an advisory Recovery Memory readback, use the same deployment environment and run
`python -m scripts.recovery_memory historical-status ABSOLUTE_MANIFEST_PATH`.
A null statement means there is no matching verified receipt. An invalid store or
changed evidence causes the command to fail. This diagnostic does not grant admission.

For a configuration rollback remove the trust setting from participating Runtimes and reload them after accounting for any active jobs. v0.6.1 can reopen its original database without conversion. The legacy historical manifest again blocks admission. Preserve the sidecar with both approvals and the original source evidence. Re-enabling the same sidecar requires all evidence, its original database identity and the configured trust policy to validate again.

SQL triggers reject updates and deletes. SQLite and local administrator-controlled ACLs are part of the trusted computing base. A local privileged administrator can alter files, so retain protected independent backups. Local boot evidence applies only to a proved local process and the specified boot boundary. Remote jobs, uncertain placement and missing approvals remain blocked.


## DT-020 standing local recovery (candidate)

The signed historical ledger remains a special path, not the mandatory
normal local recovery mechanism. For an already-authorized protected
baseline native host, current-resource-admission/3 reuses the existing
resource disposition, Windows boot/process/service/task observation,
Coordinator reservation and RunAudit. No signing service is involved.
The original uncoordinated manifest is never changed or relaunched.
Only an eligible old case with confirmed local-only provenance, exact
original manifest bytes, an earlier execution chronology and an original
job ID included in the frozen historical submission count can be passed.
The previous result remains LOST_UNVERIFIED, scientific status UNVERIFIED,
and historical budget UNCHANGED. Current-case clock reconciliation, active
Coordinator claims, mixed/remote execution and unsupported history remain
held. Strict /2 project authority is not weakened.

### Controlled upgrade

1. Stop new work using the supported deployment procedure; preserve the
   original Coordinator, clocks, protected evidence and signed sidecars.
   Keep the existing resource ID and enrolled roots. Inventory actual
   history and cumulative counts; do not replace a missing ledger or
   invent a job ID. Do not copy a live SQLite domain between hosts.
2. Use the existing exclusive resource disposition mechanism. An actual
   resource administrator can approve one standing policy per protected
   local resource; /3 has the same fields as /1 plus origin_directory.
   This must be an existing protected canonical directory outside all
   output roots, with protected parent and files. The existing records
   list is retained for compatible exact associations. The directory
   contains JSON objects of the same shape as each records entry:
   {"manifest":{"path":"ABSOLUTE_ORIGINAL_MANIFEST","sha256":"..."},
    "origin":{"path":"ABSOLUTE_PROTECTED_ORIGIN","sha256":"..."}}.
   Import only verifiable original associations from existing protected
   provenance; missing origin evidence is not authorization. A trusted
   host may retain these associations as part of its ordinary provenance
   collection; do not manufacture them from a writable manifest. The
   original counted_job_ids must include the historical job IDs and the
   frozen historical_submission_count must not decrease. No signature is
   required per admitted association. Duplicate and conflicting entries
   fail closed. Existing valid signed receipts take priority over duplicate
   automatic admission; keep them and their original trust configured.
3. Deploy the exact reviewed candidate source/package revision consistently
   to every participating host, using the existing release builder and
   protected interpreter. Record package/source and interpreter hashes,
   local host/SID, local resource/domain identity and policy digest.
   Re-register the protected source-pinned policy once per actual resource
   owner only when its source or resource authorization changes; preserve
   original case, clocks, operation IDs, budgets, and submission limits.
   Do not replace or widen a /1 or /2 approval implicitly. Ordinary callers
   use the existing registered fixed host action, not an elevated generic
   MCP method. Do not share a policy, SQLite database, or SID between PCs.
   Keep the signed path available for special cases; no new signer or service.
4. Before cutover, run exact-head CI and isolated local reboot regressions,
   check negative scope and resource controls, and verify actual local
   deployment fingerprint and original budget. A synthetic OS observation
   is not commercial solver or Windows ACL validation. Rollback: stop new
   submissions, restore the pinned previous executable and previously
   approved policy; retain all historical artifacts and the original DB.
   Old unresolved records may block again, by design.

This candidate does not automatically settle an interrupted coordinated
native clock, produce missing provenance, renew an expired authorization,
or claim a completed result. The ordinary unprivileged Runtime/isolated
MCP historical path is unchanged. Existing signed recovery and real
scientific review are preserved. No site deployment is implied.


### Existing release and terminal-commit replay

The ordinary Runtime may consume an exact already released shared-job
Coordinator row for a different identified case instead of demanding
a new signed receipt merely because the original manifest restores as
recovery_pending. The manifest remains historical; original submission
count and subsequent normal admission, resource checks and case budget
are unchanged. This is not a release of an active claim.

The strict case cycle can complete a lost final Coordinator release if
its original normal reserve/start/end/terminal events are already
authenticated and the protected original summary binds the exact owned
terminal proof and reopened artifacts. It uses the original verifier
and original claim; no separate recovery packet is required for this
already-settled fact. This does not settle a missing start/end/terminal,
authorize replay of a native operation, or produce missing provenance.
