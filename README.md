# frkl-versions

Check upstream releases and revise the pins in a local repository. The CLI leaves deployment, commits and pushes to the operator. Python 3.10+ is required. Git sources use the system Git executable and existing credentials.

## Quick start

From the checkout run `uv run frkl-versions --help`. To use the CLI in other repositories, run `uv tool install .` here. In the repository that owns the pins, create a trusted `versions.yml`.

```yaml
dependencies:
  netbird:
    release: netbirdio/netbird
    file: defaults.yml
    keys: [netbird_server_version, netbird_server_proxy_version]
  crowdsec-web:
    release: TheDuffman85/crowdsec-web-ui
    file: defaults.yml
    keys: [netbird_server_crowdsec_web_ui_version]
  mash:
    git: https://github.com/mother-of-all-self-hosting/mash-playbook.git
    branch: main
    file: service/mash-ref
```

The example assumes the files and pins exist. A single dependency updates its targets together. A shared `group` name couples distinct dependencies. An unresolved member blocks the whole group.

```sh
frkl-versions check
frkl-versions plan --json
frkl-versions hold netbird --reason "Waiting for proxy compatibility"
frkl-versions update --dry-run
frkl-versions unhold netbird
frkl-versions update netbird
frkl-versions update --exclude mash
git diff
```

Check and plan use the same read-only resolver. Both report configured, available and selected values, the owner, holds, major changes and affected files. Every invocation resolves sources again, so a moving branch can change between preview and update. Review the final diff. A general update includes eligible major releases. Check release compatibility and image availability separately.

Use `--config PATH` to select another manifest. Includes and local targets are relative to its directory. Set `include: service/versions.yml` or provide a list of files. Duplicate names and repeated includes fail. Track `.versions-holds.yml` in Git when present. The last unhold removes it. A hold prevents the updater from changing the configured value. It does not prevent manual edits.

## Scopes

A manifest can declare a top-level `scope` such as `baseline` or `service`. A scope selects the dependencies declared directly in that file. Included manifests declare their own scopes. Use `frkl-versions check baseline` or `frkl-versions plan service` to limit the operation. Scopes cannot share names with dependencies. Holds and explicit overrides take individual dependency names. A targeted inherited check reads its parent pin and skips unrelated siblings unless their defaults could change.

## Sources and ownership

GitHub `release` uses the public latest release endpoint and removes a leading v. Git `tags: true` selects the highest stable tag accepted by Python packaging.version. Use `prefix` to filter tags and `strip_prefix` to remove a literal prefix. For a branch, the file receives its full commit hash. `tags_env` names an environment variable holding the remote URL for Git tags. Prefer SSH or a credential helper. Keep credentials out of manifests.

`pypi` names a project on PyPI. It selects the highest stable version with at least one non-yanked file and ignores pre-releases, development releases and releases whose files were all yanked. Lookups use the public JSON simple index, so they need neither Git nor an installed package. A failed lookup or a project without an eligible release leaves the dependency unresolved. It never falls back to Git tags. Pair `pypi` with `readonly: true` to report a pin that another repository owns.

```yaml
dependencies:
  frkl-versions:
    pypi: frkl-versions
    targets:
      - file: template/.just/versions.just
        pattern: '^cli_version := "(?P<version>[0-9.]+)"$'
```

An owner label describes responsibility. Set `readonly: true` to report an external pin without changing it. The CLI cannot infer ownership from a generated file. Use explicit declarations for custom sources.

```yaml
dependencies:
  collection:
    git: git@example.org:team/collection.git
    tags: true
    targets:
      - file: service.just
        pattern: '^core_services_ref := "(?P<version>[^"]+)"$'
  netbird:
    inherits: collection
    release: netbirdio/netbird
    file: roles/netbird_server/defaults/main.yml
    keys: [netbird_server_version, netbird_server_proxy_version]
    overrides: inventory/group_vars/all/service.yml
```

The CLI fetches current and proposed collection revisions into a temporary bare Git repository. The inherited file path points into each revision. Only declared keys are inspected. The CLI supports one level of inheritance. It treats upstream YAML as data.

General updates keep inherited defaults. Use `frkl-versions update netbird --override` to choose an independent upstream release in the project-owned override file. A hold blocks indirect changes. Matching unheld overrides retire automatically. If a new default passes an older override the CLI keeps that override for review.

## Grafana dashboards

A customized copy of a Grafana.com dashboard records the upstream revision it was based on. Declare the dashboard ID and that revision in the manifest. Only an `owner` may be added.

```yaml
dependencies:
  node-exporter-full:
    grafana: 1860
    revision: 46
    owner: monitoring
```

`check` reports the recorded and the latest published revision. A newer upstream revision shows the action `review` and links to the dashboard on grafana.com. These dependencies are always read-only. `update` never touches the dashboard JSON or the recorded revision. Merge the upstream changes yourself, then raise `revision` in the manifest. The revision is separate from the `version` and `schemaVersion` fields of the dashboard JSON, which the CLI never reads. Dashboards without a declared ID are ignored. A failed lookup is reported as unresolved.

## Limits and failure behaviour

- YAML targets are simple top-level scalars. A text pattern must match exactly once and capture the version in a named group. A file without a selector must contain a single version or revision. Use trusted configuration only.
- Updates prepare file content in isolation and check for stale inputs. A failure during resolution prevents writes by default. Use `--allow-partial` to apply independent resolved groups. Unresolved updates still exit nonzero. JSON includes `failed`, `applied`, `files` and per-dependency results for resolved plans.
- Local file replacement is atomic per file. The updater attempts rollback on ordinary write errors. It cannot guarantee recovery after power loss, concurrent edits or failure of rollback itself.
- Automatic discovery, registries other than PyPI, Nix lock updates, security scanning and live host inspection are outside this release.

## Development

Run `uv run pytest` and `uv run ruff check src tests`. The [prototype comparison](prototype/README.md) records why the native implementation replaced Updatecli. The CLI does not require the prototype or its external tools.

Licensed under [Apache-2.0](LICENSES/Apache-2.0.txt).
