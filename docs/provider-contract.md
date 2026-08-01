# Command provider contract (v1)

Rubric's authoring provider is any local executable configured as explicit argv:

```toml
[provider]
name = "my-agent-bridge"
argv = ["my-agent", "rubric-rule", "--json"]
timeout_seconds = 30
```

Rubric calls that argv directly with no shell. The process receives one UTF-8 JSON object on stdin and must emit one UTF-8 JSON object on stdout. Input is capped at 256 KiB, stdout at 1 MiB, stderr at 64 KiB, timeout at 120 seconds, and the compile loop at five attempts. Provider stderr is neither shown nor stored because it may contain secrets. Nonzero exits, timeouts, oversized output, malformed JSON, and schema violations become bounded attempt failures.

## Request

The v1 request has `task = "propose_ast_grep_rule"`, attempt counters, stable `rule_id`, the one house-rule `statement`, `language = "python"`, requested severity/remediation, optional bounded context, declared positive/negative examples, and nullable structured feedback from the previous provider-contract or ast-grep test failure. It contains no other repository source and no environment dump.

Positive examples are code that must produce no finding. Negative examples are code that must produce at least one finding. The provider should use feedback to repair its prior candidate, not weaken or remove declared examples.

## Response

```json
{
  "schema_version": 1,
  "provider": {
    "name": "my-agent-bridge",
    "model": "model-or-agent-version"
  },
  "candidate": {
    "id": "require-requests-timeout",
    "language": "Python",
    "severity": "error",
    "message": "Direct requests calls require an explicit timeout",
    "remediation": "Pass timeout= explicitly.",
    "engine_limitation": "Direct calls only; aliases are not resolved.",
    "rule": {
      "pattern": "requests.get($$$ARGS)"
    }
  }
}
```

`provider.model` and `candidate.engine_limitation` may be omitted. All other shown fields are required. `candidate.rule` is the ast-grep matcher object only; Rubric supplies and validates the rule ID, Python language, severity, and message wrapper before running the engine test harness. Unknown fields are rejected so provider drift is visible rather than silently accepted.

Every normalized attempt, validation result, provider/model identity when supplied, timestamp, and engine version is written beneath `.rubric/candidates/<id>/`. Only a candidate whose entire declared corpus passes becomes `ready-for-review`; only `rubric rules approve <id>` copies it into the active, Git-reviewable `.rubric/rules/` registry.
