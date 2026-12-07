# Install the development workspace

The tested release is `@mindfoldhq/trellis@0.6.17`. The CLI declares AGPL-3.0-only. Review upstream terms for distribution of generated tooling. Node 18.17 or newer, a package manager, Git and Python are developer tools. [Upstream release](https://github.com/mindfold-ai/Trellis/releases/tag/v0.6.17) · [Upstream license](https://github.com/mindfold-ai/Trellis/blob/v0.6.17/LICENSE)

Install the exact package under a separate local prefix. This example uses npm. PC10 used an isolated pnpm package with the exact version and lifecycle scripts disabled.

```sh
npm install --prefix ../trellis-tools --ignore-scripts --save-exact @mindfoldhq/trellis@0.6.17
node ../trellis-tools/node_modules/@mindfoldhq/trellis/bin/trellis.js init --help
```

Run the CLI with `init --codex -u <developer> --skip-existing --yes --no-monorepo` first in a scratch project, inspect its outputs, then in the isolated project checkout. Preserve existing project instructions, agent TOMLs and Git attributes. Review hook commands and generated project agent-depth settings. Automatic hooks use the local Codex trust procedure. The verified recovery method can read files directly. Preserve user settings and production installations.

The upstream Python helpers manage tasks and journals. Set `session_auto_commit: false` in `.trellis/config.yaml` for review before staging. Link `docs/trellis/development-workflow.md` and `docs/trellis/progress-report.md` from `.trellis/workflow.md`. Restore private historical tasks, journal and evidence references from the retained migration package or approved workspace. Keep runtime evidence and original identities in their authoritative stores.

## Restore private project history

Start from the checked-out development revision containing this workflow and its authored specification index. Initialize Trellis as a developer with a distinct local identity. Keep the private files `restore_trellis_handoff.py` and `Trellis-Development-Handoff.zip` together. Check their SHA-256 digests against the private delivery manifest. From the checkout, run the following command with the actual private report path.

```sh
python <private-report-directory>/restore_trellis_handoff.py .
python .trellis/scripts/task.py list
```

The restore checks every archive digest and existing destination before copying missing records. An existing different record needs local reconciliation. After restoration, find the matching DT by title or original case and inspect its PRD, linked incident, and the prior developer’s journal under `.trellis/workspace/`. Resume that task using the official task helper. Keep private handoff contents outside public staging.
