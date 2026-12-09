---
name: insecure-defaults
description: Audit AutoIntel code or config for insecure defaults - fallback secrets, default credentials, fail-open switches, weak crypto, permissive access (CORS, file modes), and debug/error leakage. Use when reviewing backend config, auth, deployment manifests, or before a release.
---

# Insecure defaults audit

Adapted from Trail of Bits' `insecure-defaults` plugin
(https://github.com/trailofbits/skills, CC-BY-SA-4.0, upstream commit in
`references/.upstream-sha`). Only the reference corpus is vendored; the
multi-agent pipeline is not.

## Categories

Read the corpus for each category before judging it. Each file gives
**Report when** / **Skip when** rules and vulnerable/secure pairs.

| Category | Corpus |
|---|---|
| Fallback secrets | [references/fallback-secrets.md](references/fallback-secrets.md) |
| Default credentials | [references/default-credentials.md](references/default-credentials.md) |
| Fail-open switches | [references/fail-open-security.md](references/fail-open-security.md) |
| Weak crypto | [references/weak-crypto.md](references/weak-crypto.md) |
| Permissive access | [references/permissive-access.md](references/permissive-access.md) |
| Debug leakage | [references/debug-features.md](references/debug-features.md) |

## Method

1. **Sweep** each category with grep. For AutoIntel the config wrapper is
   `backend/utils/config.py` (pydantic-settings): every field with a literal
   default is a *configurable* candidate. Also check `render.yaml`,
   `backend/.env.example`, `backend/main.py`, and `mobile/lib/services/`.
2. **Verify** each candidate and stop at the first step that refutes it:
   1. Is the file reachable in production?
   2. Does the insecure value actually run (configurable: does it fail secure
      instead? unconditional: this step cannot refute)?
   3. Is the value actually insecure?
   4. Does it reach a security decision? Cite the sink (file:line).
   5. Does deployment (`render.yaml`) always supply the variable? That lowers
      severity, it does not refute.
   An incomplete trace means refuted: do not report it.
3. **Report** each surviving finding with file:line, the sink, the severity, and a fix
   that fails secure (crashing at startup beats running with a known value).
