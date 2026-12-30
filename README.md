# CICDER

The CI/CD Exposure Registry is an independent, open, tool-agnostic registry of verified CI/CD security exposures. Its records describe affected systems, the evidence for their impact, and remediation where known. CICDER assigns its own identifiers and has no CVE Numbering Authority status or equivalent recognition. CVE and GHSA aliases are optional.

A **potential exposure** is a plausible weakness awaiting verification. A **verified exposure** has evidence that a security boundary can be crossed under stated conditions. An **actual incident** requires evidence that a security event occurred. A record describes potential downstream exposure and independently confirmed downstream impact in separate fields.

- [Contribute a record](CONTRIBUTING.md) or [report an unpublished vulnerability privately](SECURITY.md).
- [Read the record schema](schema/exposure.schema.json), [taxonomy](schema/taxonomy.md), [governance](GOVERNANCE.md), and [assignment policy](policies/assignment.md).
- [Configure publication and releases](policies/publication-operations.md).

## Published exposures

Browse the [exposure records](exposures/) by year. The first records were published on December 30, 2026.

| CICDER ID | Affected repository |
| --- | --- |
| [CICDER-2026-0001](exposures/2026/CICDER-2026-0001.json) | [dknowles2/pydrawise](https://github.com/dknowles2/pydrawise) |
| [CICDER-2026-0002](exposures/2026/CICDER-2026-0002.json) | [dknowles2/pyschlage](https://github.com/dknowles2/pyschlage) |

Each record links to its evidence and remediation. For a reproducible copy, use a Git commit permalink. Hosted registry snapshots will be listed in [GitHub Releases](https://github.com/cicder/cicder/releases) when snapshot publishing is enabled.

## Licensing

The exposure database, schemas, specifications, policies and documentation are licensed under [Creative Commons Attribution 4.0 International](LICENSE). Software, scripts, validators, tests, Actions workflows and supporting tooling are licensed under [MIT](LICENSE-CODE). The original text of a referenced third-party advisory, source file or other material remains subject to its own terms. Cite the applicable CICDER record or snapshot and preserve the relevant credits when reusing the data.
