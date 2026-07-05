#!/usr/bin/env python3
"""envdrift — audit the triangle between your code, .env, and .env.example.

Scans source files for environment-variable reads (JS/TS, Python, Ruby, Go,
PHP), parses your dotenv files, and reports drift between what the code needs,
what your local .env provides, and what .env.example documents.

Zero dependencies. Python 3.9+.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

__version__ = "1.0.0"

# Directories never worth scanning.
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "vendor", "venv", ".venv",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
    "dist", "build", "target", "out", "coverage", ".next", ".nuxt",
    ".cache", ".idea", ".vscode", ".terraform", "bower_components",
}

# Vars provided by the runtime/OS/CI rather than a project .env file.
DEFAULT_IGNORE = {
    "PATH", "HOME", "PWD", "SHELL", "USER", "USERNAME", "LANG", "LC_ALL",
    "TERM", "TMPDIR", "TEMP", "TMP", "HOSTNAME", "EDITOR", "CI",
    "NODE_ENV", "PYTHONPATH", "VIRTUAL_ENV", "GOPATH", "GOROOT",
    # Vite built-ins exposed on import.meta.env
    "MODE", "DEV", "PROD", "SSR", "BASE_URL",
}

EXAMPLE_CANDIDATES = [".env.example", ".env.sample", ".env.template", ".env.dist"]

MAX_FILE_BYTES = 2 * 1024 * 1024

_NAME = r"[A-Za-z_][A-Za-z0-9_]*"

# extension -> list of regexes whose first group captures the variable name
PATTERNS = {
    "js": [
        re.compile(rf"process\.env\.({_NAME})"),
        re.compile(rf"process\.env\[\s*['\"]({_NAME})['\"]\s*\]"),
        re.compile(rf"import\.meta\.env\.({_NAME})"),
        re.compile(rf"import\.meta\.env\[\s*['\"]({_NAME})['\"]\s*\]"),
    ],
    "py": [
        re.compile(rf"os\.environ\[\s*['\"]({_NAME})['\"]\s*\]"),
        re.compile(rf"os\.environ\.get\(\s*['\"]({_NAME})['\"]"),
        re.compile(rf"os\.environ\.setdefault\(\s*['\"]({_NAME})['\"]"),
        re.compile(rf"os\.getenv\(\s*['\"]({_NAME})['\"]"),
    ],
    "rb": [
        re.compile(rf"ENV\[\s*['\"]({_NAME})['\"]\s*\]"),
        re.compile(rf"ENV\.fetch\(\s*['\"]({_NAME})['\"]"),
    ],
    "go": [
        re.compile(rf"os\.Getenv\(\s*\"({_NAME})\""),
        re.compile(rf"os\.LookupEnv\(\s*\"({_NAME})\""),
    ],
    "php": [
        re.compile(rf"getenv\(\s*['\"]({_NAME})['\"]"),
        re.compile(rf"\$_ENV\[\s*['\"]({_NAME})['\"]\s*\]"),
    ],
}

EXT_TO_LANG = {
    ".js": "js", ".jsx": "js", ".ts": "js", ".tsx": "js", ".mjs": "js",
    ".cjs": "js", ".vue": "js", ".svelte": "js",
    ".py": "py",
    ".rb": "rb", ".rake": "rb",
    ".go": "go",
    ".php": "php",
}

ENV_LINE = re.compile(rf"^(?:export\s+)?({_NAME})\s*=\s*(.*)$")


class Palette:
    def __init__(self, enabled):
        def code(c):
            return c if enabled else ""
        self.red = code("\033[31m")
        self.green = code("\033[32m")
        self.yellow = code("\033[33m")
        self.cyan = code("\033[36m")
        self.dim = code("\033[2m")
        self.bold = code("\033[1m")
        self.reset = code("\033[0m")


def color_enabled(args):
    if args.no_color or os.environ.get("NO_COLOR"):
        return False
    return sys.stdout.isatty()


class UsageError(Exception):
    """Bad invocation or unreadable input; maps to exit code 2."""


def parse_env_file(path):
    """Parse a dotenv file. Returns (ordered dict of key->value, warnings)."""
    keys = {}
    warnings = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise UsageError(f"cannot read {path}: {exc.strerror or exc}")
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = ENV_LINE.match(line)
        if not match:
            warnings.append(f"{path.name}:{lineno}: skipped malformed line: {raw.strip()!r}")
            continue
        key, value = match.group(1), match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        else:
            # strip trailing inline comment on unquoted values
            value = value.split(" #", 1)[0].strip()
        if key in keys:
            warnings.append(f"{path.name}:{lineno}: duplicate key {key} (later value wins)")
        keys[key] = value
    return keys, warnings


def is_binary(path):
    try:
        with open(path, "rb") as fh:
            return b"\0" in fh.read(8192)
    except OSError:
        return True


def iter_source_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".git"))
        for name in sorted(filenames):
            ext = Path(name).suffix.lower()
            if ext not in EXT_TO_LANG:
                continue
            path = Path(dirpath) / name
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            if is_binary(path):
                continue
            yield path, EXT_TO_LANG[ext]


def scan_code(root):
    """Return dict var -> list of 'relpath:lineno' locations."""
    usages = {}
    for path, lang in iter_source_files(root):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = path.relative_to(root)
        for lineno, line in enumerate(text.splitlines(), 1):
            for pattern in PATTERNS[lang]:
                for match in pattern.finditer(line):
                    usages.setdefault(match.group(1), []).append(f"{rel}:{lineno}")
    return usages


def find_example_file(root, override):
    if override:
        return root / override
    for name in EXAMPLE_CANDIDATES:
        candidate = root / name
        if candidate.is_file():
            return candidate
    return root / EXAMPLE_CANDIDATES[0]


def compute_drift(root, args):
    """Gather usages, env keys, example keys, and derive drift buckets."""
    ignored = DEFAULT_IGNORE | set(args.ignore or [])
    usages = scan_code(root)
    used = {k: v for k, v in usages.items() if k not in ignored}

    env_path = root / args.env
    example_path = find_example_file(root, args.example)
    warnings = []

    env_keys, env_exists = {}, env_path.is_file()
    if env_exists:
        env_keys, w = parse_env_file(env_path)
        warnings.extend(w)
    example_keys, example_exists = {}, example_path.is_file()
    if example_exists:
        example_keys, w = parse_env_file(example_path)
        warnings.extend(w)

    env_set = {k for k in env_keys if k not in ignored}
    example_set = {k for k in example_keys if k not in ignored}
    used_set = set(used)

    return {
        "root": root,
        "usages": used,
        "env_path": env_path,
        "env_exists": env_exists,
        "env_keys": env_set,
        "example_path": example_path,
        "example_exists": example_exists,
        "example_keys": example_set,
        "warnings": warnings,
        "issues": {
            "code_not_in_example": sorted(used_set - example_set),
            "env_not_in_example": sorted(env_set - example_set - used_set),
            "code_not_in_env": sorted(used_set - env_set) if env_exists else [],
            "dead_in_example": sorted(example_set - used_set - env_set),
            "env_unused_in_code": sorted(env_set - used_set),
        },
    }


def format_locations(usages, var, limit=3):
    locs = usages.get(var, [])
    shown = ", ".join(locs[:limit])
    extra = len(locs) - limit
    if extra > 0:
        shown += f" (+{extra} more)"
    return shown


def print_report(drift, pal):
    issues = drift["issues"]
    usages = drift["usages"]

    print(f"{pal.bold}envdrift report{pal.reset} — {drift['root']}")
    env_note = drift["env_path"].name if drift["env_exists"] else f"{drift['env_path'].name} (not found)"
    example_note = drift["example_path"].name if drift["example_exists"] else f"{drift['example_path'].name} (not found)"
    print(f"{pal.dim}code vars: {len(usages)}   env file: {env_note}   example file: {example_note}{pal.reset}\n")

    def section(title, color, vars_, detail):
        if not vars_:
            return
        print(f"{color}{pal.bold}{title} ({len(vars_)}){pal.reset}")
        for var in vars_:
            print(f"  {color}{var}{pal.reset}  {pal.dim}{detail(var)}{pal.reset}")
        print()

    section("Used in code but missing from example", pal.red,
            issues["code_not_in_example"], lambda v: format_locations(usages, v))
    section("In .env but missing from example", pal.red,
            issues["env_not_in_example"], lambda v: "defined locally, undocumented")
    section("Used in code but missing from .env", pal.yellow,
            issues["code_not_in_env"], lambda v: format_locations(usages, v))
    section("In example but unused (dead)", pal.yellow,
            issues["dead_in_example"], lambda v: "not read by code, not in .env")
    section("In .env but never read by code", pal.cyan,
            issues["env_unused_in_code"], lambda v: "informational")

    for warning in drift["warnings"]:
        print(f"{pal.yellow}warning:{pal.reset} {warning}")
    if drift["warnings"]:
        print()

    if not any(issues[k] for k in ("code_not_in_example", "env_not_in_example",
                                   "code_not_in_env", "dead_in_example")):
        print(f"{pal.green}✓ no drift detected{pal.reset}")


def cmd_scan(drift, args, pal):
    if args.json:
        payload = {
            "root": str(drift["root"]),
            "code_vars": {k: v for k, v in sorted(drift["usages"].items())},
            "env_file": str(drift["env_path"]) if drift["env_exists"] else None,
            "example_file": str(drift["example_path"]) if drift["example_exists"] else None,
            "issues": drift["issues"],
            "warnings": drift["warnings"],
        }
        print(json.dumps(payload, indent=2))
    else:
        print_report(drift, pal)
    return 0


def cmd_check(drift, args, pal):
    issues = drift["issues"]
    failures = []
    for var in issues["code_not_in_example"]:
        failures.append(f"{var}: used in code ({format_locations(drift['usages'], var, 1)}) "
                        f"but missing from {drift['example_path'].name}")
    for var in issues["env_not_in_example"]:
        failures.append(f"{var}: present in {drift['env_path'].name} but missing from "
                        f"{drift['example_path'].name}")
    if not args.allow_dead:
        for var in issues["dead_in_example"]:
            failures.append(f"{var}: listed in {drift['example_path'].name} but unused "
                            f"(pass --allow-dead to permit)")

    for var in issues["code_not_in_env"]:
        print(f"{pal.yellow}warning:{pal.reset} {var}: used in code but not set in "
              f"{drift['env_path'].name}")
    for warning in drift["warnings"]:
        print(f"{pal.yellow}warning:{pal.reset} {warning}")

    if failures:
        for failure in failures:
            print(f"{pal.red}drift:{pal.reset} {failure}")
        print(f"\n{pal.red}✗ envdrift check failed with {len(failures)} issue(s).{pal.reset} "
              f"Run `envdrift example {drift['root']}` to update the template.")
        return 1
    print(f"{pal.green}✓ envdrift check passed{pal.reset}")
    return 0


def cmd_example(drift, args, pal):
    example_path = drift["example_path"]
    to_add = sorted((set(drift["usages"]) | drift["env_keys"]) - drift["example_keys"])

    existing = ""
    if drift["example_exists"]:
        existing = example_path.read_text(encoding="utf-8", errors="replace")

    if not to_add:
        print(f"{pal.green}✓ {example_path.name} already documents every variable{pal.reset}")
        if drift["issues"]["dead_in_example"]:
            dead = ", ".join(drift["issues"]["dead_in_example"])
            print(f"{pal.yellow}note:{pal.reset} unused entries you may want to delete: {dead}")
        return 0

    block_lines = ["# --- added by envdrift (fill in placeholder values) ---"]
    block_lines += [f"{var}=" for var in to_add]
    block = "\n".join(block_lines) + "\n"

    if existing and not existing.endswith("\n"):
        existing += "\n"
    content = existing + ("\n" if existing else "") + block

    if args.dry_run:
        print(f"{pal.bold}--- {example_path.name} (dry run) ---{pal.reset}")
        print(content, end="")
        return 0

    try:
        example_path.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise UsageError(f"cannot write {example_path}: {exc.strerror or exc}")

    verb = "updated" if drift["example_exists"] else "created"
    print(f"{pal.green}✓ {verb} {example_path.name}{pal.reset} with {len(to_add)} new "
          f"key(s): {', '.join(to_add)}")
    if drift["issues"]["dead_in_example"]:
        dead = ", ".join(drift["issues"]["dead_in_example"])
        print(f"{pal.yellow}note:{pal.reset} unused entries you may want to delete: {dead}")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="envdrift",
        description="Detect drift between code, .env, and .env.example.",
    )
    parser.add_argument("--version", action="version", version=f"envdrift {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("path", nargs="?", default=".", help="project root (default: .)")
        p.add_argument("--env", default=".env", metavar="FILE",
                       help="env file name relative to root (default: .env)")
        p.add_argument("--example", default=None, metavar="FILE",
                       help="example file name (default: auto-detect "
                            + "/".join(EXAMPLE_CANDIDATES) + ")")
        p.add_argument("--ignore", action="append", metavar="VAR", default=[],
                       help="variable to ignore (repeatable)")
        p.add_argument("--no-color", action="store_true", help="disable colored output")

    p_scan = sub.add_parser("scan", help="print a full drift report")
    common(p_scan)
    p_scan.add_argument("--json", action="store_true", help="machine-readable output")
    p_scan.set_defaults(func=cmd_scan)

    p_check = sub.add_parser("check", help="CI mode: exit 1 if drift is found")
    common(p_check)
    p_check.add_argument("--allow-dead", action="store_true",
                         help="do not fail on unused example entries")
    p_check.set_defaults(func=cmd_check)

    p_example = sub.add_parser("example", help="create or update the example file")
    common(p_example)
    p_example.add_argument("--dry-run", action="store_true",
                           help="print the result instead of writing it")
    p_example.set_defaults(func=cmd_example)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    pal = Palette(color_enabled(args))
    try:
        root = Path(args.path).resolve()
        if not root.is_dir():
            raise UsageError(f"not a directory: {args.path}")
        drift = compute_drift(root, args)
        return args.func(drift, args, pal)
    except UsageError as exc:
        print(f"{pal.red}error:{pal.reset} {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
