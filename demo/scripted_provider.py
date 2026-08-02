"""Deterministic demo provider: intentionally incomplete once, then repaired."""

from __future__ import annotations

import json
import sys


def main() -> None:
    request = json.load(sys.stdin)
    identifier = request["rule_id"]
    severity = request["severity"]
    if request["attempt"] == 1:
        matcher = {
            "all": [
                {"pattern": "requests.get($$$ARGS)"},
                {
                    "not": {
                        "has": {
                            "stopBy": "end",
                            "kind": "keyword_argument",
                            "regex": "^timeout\\s*=",
                        }
                    }
                },
            ]
        }
        limitation = "Attempt 1 only covers requests.get; engine feedback should expose the missing POST case."
    else:
        feedback = request.get("feedback")
        if not isinstance(feedback, dict) or feedback.get("kind") != "engine-test-failure":
            raise SystemExit("expected structured ast-grep failure feedback before repair")
        matcher = {
            "all": [
                {
                    "any": [
                        {"pattern": "requests.get($$$ARGS)"},
                        {"pattern": "requests.post($$$ARGS)"},
                    ]
                },
                {
                    "not": {
                        "has": {
                            "stopBy": "end",
                            "kind": "keyword_argument",
                            "regex": "^timeout\\s*=",
                        }
                    }
                },
            ]
        }
        limitation = (
            "Covers direct requests.get and requests.post calls. ast-grep does not resolve aliases "
            "or infer requests.Session method identities."
        )
    response = {
        "schema_version": 1,
        "provider": {"name": "rubric-scripted-demo", "model": "deterministic-repair-v1"},
        "candidate": {
            "id": identifier,
            "language": "Python",
            "severity": severity,
            "message": "Direct requests calls require an explicit timeout",
            "remediation": request["remediation"],
            "engine_limitation": limitation,
            "rule": matcher,
        },
    }
    json.dump(response, sys.stdout, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
