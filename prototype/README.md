# Throwaway version management trial

Can Updatecli save work once the wrapper enforces ownership, preserves formatting and recovers from failed writes? The integration works. For these four cases the wrapper already computes the exact desired bytes to verify Updatecli. Compare a native writer before committing to the production backend.

## Run

Install uv and put Updatecli 0.127.0 on PATH. From the project root run the offline snapshot with the following command. The first run may download PyYAML.

```sh
uv run --script prototype/trial.py
```

For live data, set FRKL_CORE_URL to a readable private Git remote with numeric release tags. This mode also needs Git, curl and network access.

```sh
uv run --script prototype/trial.py --live
```

The trial reads its own trusted declarations and creates synthetic files in disposable directories. It never writes to the source repositories. The combined fixture represents several owners for test purposes. Its service.just deliberately starts at 0.2.0 to exercise a change. The real VM config already pins 0.3.0.

## Results from the trial

| Source | Observed selection |
| --- | --- |
| [NetBird](https://github.com/netbirdio/netbird/releases/tag/v0.85.1) | 0.85.1 for the paired fixture |
| [CrowdSec Web UI](https://github.com/TheDuffman85/crowdsec-web-ui/releases/tag/2026.12.8) | 2026.12.8 |
| Private collection | 0.3.0 |
| [MASH main](https://github.com/mother-of-all-self-hosting/mash-playbook/commit/e70e307fe76fe31004ae3850543b19f4a8111a51) | e70e307fe76fe31004ae3850543b19f4a8111a51 |

The direct Updatecli GitHub source hit a rate limit and scheduled an hour-long wait. Its private SSH source required an SSH agent unavailable in this environment. The MASH branch source worked. The trial therefore uses GitHub's latest release API and native Git with timeouts for discovery. The MASH branch moved between probes, which illustrates why plans need to capture immutable revisions.

Both snapshot and live runs passed the grouped edit, held group, unhold, byte-for-byte output comparison, repeat run, failing backend and simulated write failure checks. The in-memory consumer simulation checked inherited changes, indirect holds, matching override retirement, held overrides, older overrides and a split group. An actual collection metadata loader remains untested.

## Boundaries

The prototype checks three-part numeric versions and full Git hashes, using fixture-specific file shapes. It does not check Docker image publication, release compatibility or migration instructions. The inheritance simulation is separate from applying edits. The rollback test covers ordinary exceptions after a write, with no crash recovery or concurrent-writer guarantees. There is no production CLI, arbitrary manifest support, deployment or publishing.

The intended interface uses versions.yml with explicit includes and a tracked .versions-holds.yml created on the first hold. The standalone tool should work independently of the VM template, Nix, Ansible and just.

## Native comparison

Run the native trial with uv alone. Add the comparison flag when Updatecli is available. The live option works with either command and uses the same prerequisites described above.

```sh
uv run --script prototype/native.py
uv run --script prototype/native.py --compare
```

The two trials share discovery, planning, validation, staging, rollback and the inheritance simulation. Each writer independently edits the staged files. The Python writer uses PyYAML source positions to replace only the scalar contents and anchored matches for the just assignment and raw SHA.

Snapshot and live comparisons produced identical plans and identical bytes for all three files, both with the hold and after release. Both rejected missing, duplicate and inconsistent group pins and preserved the original files after staging and write failures. A separate snapshot check using a copy of the complete NetBird role defaults also matched.

For these fixtures the native writer took 23 lines against 48 for the Updatecli adapter, including fault injection and excluding shared code. The comparison used one set of upstream results per run. It measures the cost of editing files only. Native Git and curl still handle live discovery.

Prefer the native writer for this scope. Double-quoted top-level YAML pins, the specific just assignment and the single SHA are the only supported shapes. Registry discovery, general YAML edits, Nix lock updates and automatic dependency discovery remain untested. Keep the production decision open until review.
