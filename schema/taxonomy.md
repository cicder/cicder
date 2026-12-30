# CICDER taxonomy 1.0.0

Categories describe the exposure mechanism. Choose all that apply.

| Category | Scope |
| --- | --- |
| `identity-and-access` | Authentication, authorization, roles and trust relationships |
| `secrets` | Handling or exposure of credentials and other sensitive values |
| `pipeline-execution` | Control of build or deployment execution, runners or jobs |
| `dependency-integrity` | Trust and selection of dependencies and build inputs |
| `artifact-integrity` | Integrity and verification of outputs, artifacts and provenance |
| `configuration` | Insecure settings, isolation or policy configuration |
| `visibility` | Missing or compromised monitoring, audit or detection controls |
| `other` | Eligible mechanisms outside the listed categories |

Use canonical `CWE-N` identifiers and `CICD-SEC-1` through `CICD-SEC-10` where applicable. Keep upstream identifiers distinct from CICDER's categories. [MITRE CWE](https://cwe.mitre.org/) · [OWASP Top 10 CI/CD Security Risks](https://owasp.org/projects/top-10-cicd-security-risks)

Severity ratings are `unknown`, `none`, `low`, `medium`, `high`, or `critical`. Assess the demonstrated impact in context. If reporting CVSS, include both the versioned vector and the score from 0 to 10. [FIRST CVSS](https://www.first.org/cvss/)
