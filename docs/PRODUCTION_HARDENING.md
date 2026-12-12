# PulseRisk production hardening

## Authentication boundary

Assistant conversation cookies isolate stored conversations by an opaque
session-owner hash. They are **not user authentication**, and they do not
authenticate every API route.

Development mode remains available when `PULSERISK_ENV` is unset or set to
`development`. In production, application startup now fails closed unless
both settings are present:

```text
PULSERISK_ENV=production
PULSERISK_AUTH_MODE=trusted_proxy
PULSERISK_TRUSTED_PROXY_SECRET=<server-only-shared-secret>
```

A trusted reverse proxy must authenticate the user, remove any inbound
caller-supplied `X-PulseRisk-*` headers, and inject:

- `X-PulseRisk-Proxy-Token`: the shared secret configured only on the proxy
  and backend.
- `X-PulseRisk-User`: the authenticated principal.
- `X-PulseRisk-Role`: `admin` for monitoring start/stop operations; otherwise
  `user`.

The backend compares the proxy token in constant time. The health route is
also authenticated in production. Do not expose the backend directly to the
public internet while relying on forwarded identity headers; only the trusted
proxy should be able to reach it.

This is an explicit deployment boundary, not a built-in user/password login
system. Development mode is a documented local-development exception.

## Provider failure policy

Provider errors must retain useful failure categories without revealing
credentials. Retry helpers permit a finite number of attempts for explicitly
transient failures; invalid client requests and authentication errors are not
retried. Production call sites must set a finite timeout and apply retry only
where an operation is safe to repeat.

The evaluation suite covers Ollama input/transport failure in its embedding
tests and deterministic retry/failure-classification policies. It does not
claim live provider availability.

## Operational notes

- Keep Groq credentials backend-only; never prefix them with `VITE_`.
- Keep Ollama local and do not make it a normal CI dependency.
- Do not log authorization headers, proxy secrets, cookies, or raw provider
  request headers.
- The static secret scanner reports file path and finding category only; it
  does not echo secret values and does not scan Git history.
- `evals/reports/` is ignored by Git. Reports may include internal source
  references, so treat them as operational artifacts.
- Current assistant market tools are a fixed allowlist and remain read-only.
  Never route arbitrary LLM-generated SQL, shell commands, or filesystem paths
  into tools.
- The proxy must strip and re-inject identity headers. A backend reachable
  directly by an untrusted client cannot trust user-supplied identity headers.

## Known remaining production risks

- The trusted-proxy boundary depends on correct ingress configuration and
  network isolation.
- There is no built-in end-user identity provider or role-management service.
- Prompt-injection pattern checks are intentionally narrow and are not a
  complete defence; retrieved content remains untrusted data.
- Production evidence integrity requires database-backed cross-table
  verification on real investigation records; the current module provides
  reusable deterministic validators and fixture tests.
- Database outage recovery and worker lifecycle reliability still require
  deployment-level load/failure testing.
- No independently verified market event labels exist yet, so production
  precision/recall cannot be stated.
