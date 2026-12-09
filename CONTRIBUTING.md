# Contributing to TableTurn Backend

## Development Workflow

1. Create a Python 3.12+ virtual environment and install dependencies:
   ```bash
   python -m venv .venv
   pip install -r requirements-dev.txt
   ```
2. Copy `.env.example` to `.env`, generate a strong `JWT_SECRET_KEY`, and set local demo passwords.
3. Run quality checks and tests before committing:
   ```bash
   ruff check tableturn tests
   mypy tableturn
   pytest -v
   ```
4. Use Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`, `ci:`).
5. Never commit `.env`, `*.db`, real credentials, or JWT secrets.
