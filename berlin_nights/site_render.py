"""Render the landing site and its nginx config from /etc/berlin-nights/site.env.

    python -m berlin_nights.site_render check  <env>                  # validate, print domain
    python -m berlin_nights.site_render value  <env> KEY              # print one value
    python -m berlin_nights.site_render site   <env> <src> <out>      # site/*.html|css -> out
    python -m berlin_nights.site_render nginx  <env> <tpl> <out>      # nginx template -> out

Placeholders are ${UPPER_CASE}. HTML pages get HTML-escaped values; nginx
configs only get the validated domain. Personal details (Impressum) live only
in the server's site.env, never in git.
"""
from __future__ import annotations

import html
import re
import shutil
import sys
from datetime import date
from pathlib import Path

PLACEHOLDER = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")
DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9](-?[a-z0-9])*\.)+[a-z]{2,63}$")
REQUIRED = ["SITE_DOMAIN", "SITE_NAME", "CHANNEL_URL", "MEMBERS_URL", "LETSENCRYPT_EMAIL",
            "HOSTING_PROVIDER", "IMPRESSUM_NAME", "IMPRESSUM_STREET", "IMPRESSUM_CITY", "CONTACT_EMAIL"]
OPTIONAL = ["IMPRESSUM_PHONE_LINE", "IMPRESSUM_VAT_LINE"]
EXAMPLE_VALUES = {"Vorname Nachname", "Straße 1", "https://t.me/your_channel",
                  "https://t.me/your_gatekeeper_bot?start=site", "you@example.com"}


class SiteError(ValueError):
    pass


def parse_env(text: str) -> dict[str, str]:
    values = {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise SiteError(f"line {n}: expected KEY=value")
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def validate(values: dict[str, str]) -> dict[str, str]:
    errors = [f"{k} is empty" for k in REQUIRED if not values.get(k)]
    domain = values.get("SITE_DOMAIN", "").lower().removeprefix("www.")
    if domain and not DOMAIN.match(domain):
        errors.append(f"SITE_DOMAIN '{domain}' is not a domain like example.com")
    for k in ("CHANNEL_URL", "MEMBERS_URL"):
        if values.get(k) and not values[k].startswith("https://t.me/"):
            errors.append(f"{k} must start with https://t.me/")
    for k in ("LETSENCRYPT_EMAIL", "CONTACT_EMAIL"):
        if values.get(k) and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", values[k]):
            errors.append(f"{k} is not an e-mail address")
    left = sorted(k for k in REQUIRED if values.get(k) in EXAMPLE_VALUES)
    if left:
        errors.append("still the example value: " + ", ".join(left))
    if errors:
        raise SiteError("site.env: " + "; ".join(errors))
    out = {k: values.get(k, "") for k in REQUIRED + OPTIONAL}
    out["SITE_DOMAIN"] = domain
    today = date.today()
    out["YEAR"], out["UPDATED"] = str(today.year), today.isoformat()
    return out


def render(template: str, values: dict[str, str], *, escape: bool) -> str:
    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key not in values:
            raise SiteError(f"unknown placeholder ${{{key}}}")
        return html.escape(values[key], quote=True) if escape else values[key]
    return PLACEHOLDER.sub(sub, template)


def load(env_path: str) -> dict[str, str]:
    return validate(parse_env(Path(env_path).read_text(encoding="utf-8")))


def render_site(values: dict[str, str], src: Path, out: Path) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for f in sorted(src.iterdir()):
        if f.suffix == ".html":
            target = out / f.name
            target.write_text(render(f.read_text(encoding="utf-8"), values, escape=True), encoding="utf-8")
        elif f.suffix in {".css", ".svg", ".png", ".ico", ".webp", ".txt"}:
            target = out / f.name
            shutil.copyfile(f, target)
        else:
            continue
        target.chmod(0o644)
        written.append(f.name)
    return written


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    try:
        cmd, env = args[0], args[1]
        values = load(env)
        if cmd == "check":
            print(values["SITE_DOMAIN"])
        elif cmd == "value":
            print(values[args[2]])
        elif cmd == "site":
            print("rendered: " + ", ".join(render_site(values, Path(args[2]), Path(args[3]))))
        elif cmd == "nginx":
            domain_only = {"SITE_DOMAIN": values["SITE_DOMAIN"]}
            Path(args[3]).write_text(render(Path(args[2]).read_text(), domain_only, escape=False))
        else:
            raise IndexError
    except IndexError:
        print(__doc__, file=sys.stderr)
        return 2
    except (SiteError, OSError, KeyError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
