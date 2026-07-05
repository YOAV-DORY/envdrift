# envdrift

**Stop losing time to missing environment variables.**

Teams constantly add new env vars to their local `.env` and forget to update
`.env.example`. Teammates then hit cryptic runtime crashes, CI deploys fail on
missing secrets, and new hires burn hours reverse-engineering which variables
a project actually needs. Runtime validators (Zod, Joi, pydantic) only catch
this at startup — they don't keep your documentation honest.

`envdrift` audits the full triangle in one pass:

- **your code** — every env-var read in JS/TS, Python, Ruby, Go, and PHP
- **your `.env`** — what's actually set locally
- **your `.env.example`** — what's documented for the team

and reports every mismatch: undocumented vars, unset vars, and dead template
entries. It can also fix the template for you, without ever leaking a secret
value.

## Prerequisites

- Python 3.9+ (standard library only — no pip installs)

## Installation

It's a single file. Copy it anywhere on your `PATH`:

```sh
cp envdrift.py /usr/local/bin/envdrift
chmod +x /usr/local/bin/envdrift
```

Or run it in place: `python3 envdrift.py <command>`.

## Usage

### `envdrift scan [path]` — full drift report

```
$ envdrift scan .
envdrift report — /work/webapp
code vars: 6   env file: .env   example file: .env.example

Used in code but missing from example (3)
  LOG_LEVEL      legacy.php:2, worker.py:4
  SENTRY_DSN     main.go:9
  VITE_API_BASE  app.js:4

In .env but missing from example (1)
  SECRET_TOKEN   defined locally, undocumented

In example but unused (dead) (1)
  OLD_FEATURE_FLAG  not read by code, not in .env
```

Add `--json` for machine-readable output.

### `envdrift check [path]` — CI / pre-push gate

Exits `1` if drift is found, `0` when clean, `2` on usage errors.

```
$ envdrift check .
drift: SENTRY_DSN: used in code (main.go:9) but missing from .env.example
✗ envdrift check failed with 1 issue(s). Run `envdrift example .` to update the template.
```

Flags: `--allow-dead` (don't fail on unused template entries),
`--ignore VAR` (repeatable).

### `envdrift example [path]` — fix the template

Creates or updates `.env.example` from code usage plus your `.env` keys.
Existing lines, comments, and ordering are preserved; new keys are appended as
empty `KEY=` placeholders — **secret values are never copied**.

```
$ envdrift example .
✓ updated .env.example with 4 new key(s): LOG_LEVEL, SECRET_TOKEN, SENTRY_DSN, VITE_API_BASE
```

Use `--dry-run` to preview without writing.

### Common options

| Flag | Meaning |
| --- | --- |
| `--env FILE` | env file name (default `.env`) |
| `--example FILE` | template name (default: auto-detects `.env.example`, `.env.sample`, `.env.template`, `.env.dist`) |
| `--ignore VAR` | skip a variable (repeatable) |
| `--no-color` | plain output (also honors `NO_COLOR`) |

Runtime-provided vars (`PATH`, `HOME`, `NODE_ENV`, `CI`, Vite's `MODE`/`DEV`/`PROD`, …)
are ignored by default so they don't pollute the report.

## What it detects in code

| Language | Patterns |
| --- | --- |
| JS/TS/Vue/Svelte | `process.env.X`, `process.env["X"]`, `import.meta.env.X` |
| Python | `os.environ["X"]`, `os.environ.get("X")`, `os.getenv("X")`, `os.environ.setdefault("X", …)` |
| Ruby | `ENV["X"]`, `ENV.fetch("X")` |
| Go | `os.Getenv("X")`, `os.LookupEnv("X")` |
| PHP | `getenv('X')`, `$_ENV['X']` |

`node_modules`, `.git`, `venv`, `dist`, `build`, and other vendor/output
directories are skipped automatically, as are binary and >2 MB files.

## CI integration

GitHub Actions:

```yaml
- name: Check env documentation drift
  run: python3 envdrift.py check . --allow-dead
```

Git pre-push hook (`.git/hooks/pre-push`):

```sh
#!/bin/sh
exec python3 envdrift.py check .
```

Note: in CI there is usually no `.env` file — that's fine. `envdrift` skips
`.env` comparisons when the file is absent and still validates code against
`.env.example`.

## Development

```sh
python3 -m unittest discover -s tests   # 14 tests, <1s
```
