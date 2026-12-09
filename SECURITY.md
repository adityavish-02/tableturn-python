# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in TableTurn, please report it privately to the repository maintainer before opening a public issue.

## Production Security Expectations

- Set `JWT_SECRET_KEY` via environment variables (minimum 256-bit random hex string); startup fails if unset or using a placeholder.
- Set `ENVIRONMENT=production` and `SEED_DEMO_USERS=false` in production environments.
- Set `CORS_ORIGINS` to explicit HTTPS frontend origins (never `*` in production).
- Keep rate limiting enabled (`RATE_LIMIT_PER_MINUTE`) on `/auth/login`, `/auth/refresh`, `/guest/{code}`, and `/stream/guest/{code}`.
