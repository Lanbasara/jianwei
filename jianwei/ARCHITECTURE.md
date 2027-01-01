# Jianwei architecture

Jianwei is one release bundle for Claude Code, Codex, and DSH. The hosts install
the same product capabilities and shared runtime; small host-specific files only
adapt discovery and registration.

## Source layers

### Product capabilities

`skills/` contains the six investment skills defined by
[ADR 0004](../docs/adr/0004-investment-decisions.md) and one setup skill.
Their frontmatter supplies
the host catalog. The builder checks all discoverable SKILL.md paths against
the declared inventory. Each entry states the default reading and writing
boundaries in its body. [ADR 0005](../docs/adr/0005-result-lifecycle.md)
defines how results are used. An answer stays in its conversation. There
is no research workspace, dossier, index, or implicit retrieval stage.
Revisiting a particular forecast or instruction requires a specific purpose.
The host owns conversation retention and access control. It must restrict
files, memory, search and previous messages to enforce independent inquiry.

[ADR 0006](../docs/adr/0006-setup-and-holdings.md) separates installation
from user-requested account maintenance. A pure update reaches the shared
snapshot instructions directly through the trade entry and stops there.
Only the account step of a portfolio decision uses the authorized balance.

All six investment entries link to the shared [investment principles](references/principles.md)
as described in [ADR 0007](../docs/adr/0007-investment-principles.md).
Each skill applies them to its own decision. Setup and pure account updates
require no investment analysis.

The independent Tanyuan component is built from the sibling `tanyuan/` tree.
The assembler maps its skill resources to `tools/tanyuan/`, renaming its
SKILL.md to GUIDE.md and bin/ty to bin/ty-upstream. The component manifest
retains upstream paths and hashes. Distribution checks verify the mapped bytes.

### Shared runtime

`runtime/` provides the Tanyuan launcher and a standard-library portfolio
calculator. The calculator reads bounded JSON from stdin, writes results to
stdout and has no credentials, storage or network dependencies. It computes
holdings, gaps and period attribution from the opening snapshot and declared
fills before applying hypothetical orders. Receipt identifiers only detect
duplicates within a batch. The caller verifies the source and as-of time.
The calculator cannot authenticate or place trades.

The snapshot helper uses directory descriptors under the current authorized
root, a directory lock, a base revision and atomic publication. It finds only
`holdings/YYYY-MM-DD/portfolio.md` and merges confirmed absolute observations
by account, item and field. The read-only `read` command uses the same parser
as updates. Its [versioned rows](references/portfolio-snapshot.md#只读查询)
refer to lines in the exact bytes hashed for the revision. The host authorizes
the working directory and keeps the result private. The helper cannot
interpret images or identify executions.
No database, shadow copy or automatic research retrieval is involved.

Tanyuan uses a prepared interpreter directly. Bare `ty env` and `setup.py`
diagnose readiness offline. Both use the same runtime for explicit interpreter,
configuration and install requests. The launcher binds cache and credential paths even without saved
configuration, disabling the standalone tool's workspace lookup. The data
cache is never an investment journal.

### Host adapters

`adapters/<host>/` contains only the files needed to expose the common product
to that host:

- `claude/` defines the Claude Code compatibility manifest.
- `codex/` defines the Codex compatibility manifest.
- `dsh/` defines the package metadata, Cordis patch, and skill registrar.

JSON templates use exact `$TOKEN` values supplied by the builder. Adapters may
describe identity, paths, compatibility, and registration. Product behavior,
credentials, network access, and copies of skill instructions belong elsewhere.
The DSH template uses `$FILES`, derived from approved assembly outputs; it does
not maintain a separate hand-written resource list.

## Assembly interface

`distribution.json` declares the product identity, ordered skill set, shared
file mappings, and adapter outputs. `VERSION` is the only Jianwei version source.
The builder validates those inputs, builds Tanyuan, copies Jianwei-owned skills
and runtime files, renders adapters, and generates `host/catalog.json` and
`manifest.json`.

The release layout remains host-native rather than exposing the source layers:

```text
plugin.json
.claude-plugin/plugin.json
.codex-plugin/plugin.json
package.json
cordis.patch.yml
host/{dsh.mjs,catalog.json}
scripts/{runtime.py,setup.py,holdings.py,rebalance.py}
skills/{expectations,tape,selection,valuation,timing,trade,setup}/SKILL.md
references/{principles,methods,sources,rebalance,portfolio-snapshot}.md
tools/tanyuan/{GUIDE.md,bin/ty,bin/ty-upstream,requirements.txt,...}
README.md INSTALL.md
```

The repository-root `plugin/` directory contains the reviewed, tracked release
tree. Build into a new temporary directory rather than editing or overwriting
`plugin/` in place. Run the offline checks against that fresh output, compare it
with `plugin/`, and replace the tracked tree only after the fresh output passes.
The release-shaped files at the repository root temporarily preserve the
v0.1.1 installation layout and are not assembly inputs.

## Invariants

1. Claude Code, Codex, and DSH expose the same assembled skills.
2. Skill text and shared runtime behavior do not vary by host.
3. Host adapters contain no `SKILL.md` or data/research implementation.
4. Release inputs are explicit allowlists; development, QA, report, cache, and
   credential files do not enter the bundle.
5. Generated manifests agree on product identity and version.
6. Packaging preserves the entire approved payload: identical file paths,
   bytes, and permissions. A resource present in the build but absent after
   package-manager filtering is a failed release contract. New resources enter
   through the assembly inputs; host adapters inherit that inventory.

Verify these invariants with:

```bash
# Point this at Python 3.10+ with the exact versions in tanyuan/requirements.txt.
export JIANWEI_TEST_PYTHON=/absolute/path/to/prepared/python
PYTHONDONTWRITEBYTECODE=1 "$JIANWEI_TEST_PYTHON" -m unittest discover -s qa/jianwei -v
"$JIANWEI_TEST_PYTHON" qa/run.py --suite build-contract
```

The build contract compares a fresh build with `plugin/`, runs an offline
`npm pack` with lifecycle scripts disabled, verifies and unpacks its exact
payload, then runs DSH registration against that unpacked directory. This
checks the package-manager filtering seam used by DSH; it does not claim to
test a live host session or model instruction-following. It runs in both the
pull-request and release gates and requires local Node.js and npm.
