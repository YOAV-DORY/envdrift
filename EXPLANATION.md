# What is envdrift? (plain-English explanation)

## The problem it solves

Almost every project keeps secrets and configuration in a file called `.env`
(database URLs, API keys, feature flags). That file is **never committed** to
git because it holds secrets. Instead, teams commit a safe, blank template
called `.env.example` so teammates know *which* variables they need to fill in.

The trouble: these two files drift apart. A developer adds a new variable to
their own `.env` while building a feature, then forgets to add the blank
version to `.env.example`. Now:

- A teammate pulls the code, runs it, and it **crashes** with a confusing error
  because a variable is missing.
- A deploy to CI/production **fails** because the server never had the new
  secret.
- A new hire spends **half an hour or more** digging through the code trying to
  figure out what configuration the project actually expects.

This happens constantly, and it wastes real time on every team.

## What envdrift does

`envdrift` is a small command-line tool that compares three things and tells
you where they disagree:

1. **Your code** — it reads your source files and finds every place you use an
   environment variable (works with JavaScript/TypeScript, Python, Ruby, Go,
   and PHP).
2. **Your `.env`** — the variables you actually have set locally.
3. **Your `.env.example`** — the template that documents them for the team.

It then flags every mismatch:

- Variables your **code uses** but that are **missing from the template**
  (the most dangerous case — teammates won't know they need them).
- Variables in your **local `.env`** that were never added to the template.
- Variables in your code that **aren't set** in your own `.env`.
- **Dead** variables sitting in the template that nothing uses anymore.

## The three commands

- **`envdrift scan`** — shows you a full, readable report of every mismatch,
  including the exact `file:line` where each variable is used.
- **`envdrift check`** — the same check but built for automation: it exits with
  an error code if anything is wrong, so you can run it in CI or a git hook to
  **block** drift before it reaches your teammates.
- **`envdrift example`** — fixes the template for you. It adds the missing
  variables as blank `KEY=` placeholders. **It never copies your secret
  values**, so nothing sensitive leaks into the committed template.

## Why it's safe and simple

- It's a **single Python file** with **no dependencies** — copy it anywhere and
  run it. Nothing to install.
- It only ever **reads** your code and `.env`; the only file it can write is
  `.env.example` (and only when you run the `example` command).
- Secret values are never printed or copied — only variable *names* are used.

## A 10-second example

```
$ envdrift check .
drift: STRIPE_KEY: used in code (app.js:1) but missing from .env.example
✗ envdrift check failed with 1 issue(s). Run `envdrift example .` to update the template.

$ envdrift example .
✓ updated .env.example with 1 new key: STRIPE_KEY

$ envdrift check .
✓ envdrift check passed
```

That loop — catch the drift, fix the template, confirm it's clean — is the
entire point of the tool.

See [README.md](README.md) for full installation, flags, and CI setup.
