# Recovered ast-grep golden corpus

These six rule tests and six accepted snapshots are preserved byte-for-byte from the recoverable feasibility commit `7f12cfe644fb92b86bfed6d2b9691150c9625f38`. They are product test evidence, not imported commit history.

The corresponding six rules now live in the installable bundle at `src/rubric/bundles/python-default-v1/rules/`. `sgconfig.yml` deliberately tests those product copies against this golden corpus.

Run:

```console
ast-grep test --config tests/golden/astgrep/sgconfig.yml
```

Engine limitations belong in the bundle registry metadata, including ast-grep's lack of alias/name resolution for `os.path` call sites.
