# Security checks (2026-12-08T03:11:21+00:00, https://localhost:8443)

20 of 20 checks pass.

| Area | Check | Observed | Result |
| --- | --- | --- | --- |
| TLS | tls1.2 refused | refused | pass |
| TLS | tls1.3 accepted | accepted (TLSv1.3, Cipher is TLS_AES_256_GCM_SHA384) | pass |
| Headers | strict-transport-security present | max-age=31536000 | pass |
| Headers | content-security-policy present | default-src 'self'; script-src 'self'; style-src 'self' 'sha | pass |
| Headers | x-content-type-options present | nosniff | pass |
| Headers | x-frame-options present | DENY | pass |
| Headers | referrer-policy present | no-referrer | pass |
| Headers | server version not disclosed | nginx | pass |
| Access | no session: unit list refused | 401 | pass |
| Session | cookie flags HttpOnly, Secure, SameSite=Strict | HttpOnly, Secure, SameSite=Strict | pass |
| Session | state change without CSRF token refused | 403 | pass |
| Sign-in | 30 rapid sign-in attempts are rate-limited (60/min, burst 10) | 29 of 30 answered 429 | pass |
| Database | API role without a unit scope sees no unit rows (forced RLS) | 0, 0 | pass |
| Database | tables with forced row-level security | 16 | pass |
| Repository | pip-audit (backend) | No known vulnerabilities found | pass |
| Repository | pip-audit (forecast) | No known vulnerabilities found | pass |
| Repository | pnpm audit (production dependencies) | No known vulnerabilities found | pass |
| Repository | secret scan of tracked files | secret scan passed: 359 tracked files, 8 patterns, no findings | pass |
| Repository | container network plan (F.3) | network check passed: 17 networks, 14 services | pass |
| Network | internal containers cannot reach the internet | 5 pass, 0 fail | pass |
