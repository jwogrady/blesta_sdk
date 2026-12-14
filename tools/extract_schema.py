# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Extract a structured JSON schema of the Blesta core API models.

Produces a machine-readable catalog of all API models, methods, parameters,
and return types. Two sources:

- ``--source``: phpDoc docblocks in ``app/models/*.php`` of a Blesta release
  (directory, zip, or zip URL). Use this for Blesta 6.x — the published
  source docs stop at 5.13. Records the release version from its
  ``manifest.json``.
- default: the phpDocumentor-generated HTML at https://source-docs.blesta.com/

Must be run as a module, not as a file path. This module imports
``tools._classify``, and invoking the file directly puts ``tools/`` itself on
``sys.path`` instead of the repo root, so that form fails with
``ModuleNotFoundError: No module named 'tools'``.

Usage::

    uv run python -m tools.extract_schema --source path/to/blesta-6.0.4.zip
    uv run python -m tools.extract_schema
    uv run python -m tools.extract_schema --output schemas/custom.json
    uv run python -m tools.extract_schema --dry-run
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Tag

from tools._classify import INFERENCE_SOURCE, classify_category, infer_http_method
from tools._floor import (
    ExtractionFloorError,
    enforce_model_floor,
    previous_model_count,
)
from tools._release import read_php_class, read_release_version, resolve_release
from tools.extract_plugin_schema import (
    _fetch_bytes,
    parse_class_description,
    parse_php_file,
)

logger = logging.getLogger(__name__)

BASE_URL = "https://source-docs.blesta.com"
MODELS_URL = f"{BASE_URL}/packages/blesta-app-models.html"
DEFAULT_OUTPUT = (
    Path(__file__).resolve().parent.parent
    / "src"
    / "blesta_sdk"
    / "schemas"
    / "blesta_api_schema.json"
)
SCHEMA_VERSION = "2.0.0"

_APP_MODEL_PATTERN = re.compile(r"\bclass\s+\w+\s+extends\s+AppModel\b")


# ---------------------------------------------------------------------------
# Pure parsing functions (no I/O, testable with mocked HTML)
# ---------------------------------------------------------------------------


def parse_model_list(html: str) -> list[dict[str, str]]:
    """Extract model names and URLs from the package listing page.

    :param html: Raw HTML of the blesta-app-models page.
    :return: List of dicts with ``name`` and ``url`` keys.
    """
    soup = BeautifulSoup(html, "lxml")
    content = soup.find("div", class_="phpdocumentor-content")
    if not content:
        logger.warning("Could not find phpdocumentor-content div")
        return []

    models = []
    for a in content.find_all("a"):
        href = a.get("href")
        # bs4 types attribute values as str | list (multi-valued attrs) | None;
        # href is always a single string when present.
        if isinstance(href, str) and "classes/" in href:
            name = a.get_text(strip=True)
            url = f"{BASE_URL}/{href}" if not href.startswith("http") else href
            models.append({"name": name, "url": url})
    return models


def parse_class_page(html: str) -> dict[str, Any]:
    """Extract all public methods from a class documentation page.

    Skips ``__construct`` methods.

    :param html: Raw HTML of a class page.
    :return: Dict mapping method names to their parsed details.
    """
    soup = BeautifulSoup(html, "lxml")
    methods: dict[str, Any] = {}

    articles = soup.find_all(
        "article",
        class_=lambda c: c is not None and "-method" in c and "-public" in c,
    )

    for article in articles:
        h4 = article.find("h4", id=lambda x: x is not None and x.startswith("method_"))
        if not h4:
            continue

        # id is single-valued (bs4 only returns lists for multi-valued attrs
        # such as class), so str() just gives it that type.
        method_id = str(h4["id"])
        method_name = method_id.replace("method_", "", 1)

        if method_name == "__construct":
            continue

        try:
            method_data = _parse_method_article(article, method_name)
            methods[method_name] = method_data
        except Exception:
            logger.warning("Failed to parse method %s", method_name, exc_info=True)

    return methods


def parse_class_summary(html: str) -> str:
    """Extract the class description from a class documentation page.

    phpDocumentor renders the class docblock as a ``phpdocumentor-summary``
    paragraph, followed by an optional ``phpdocumentor-description`` section,
    inside the ``-class`` article.

    :param html: Raw HTML of a class page.
    :return: The class description on one line, or ``""`` if there is none.
    """
    soup = BeautifulSoup(html, "lxml")
    article = soup.find(
        "article", class_=lambda c: c is not None and "-class" in c.split()
    )
    if not isinstance(article, Tag):
        return ""
    parts: list[str] = []
    for node in article.find_all(
        ["p", "section"],
        class_=["phpdocumentor-summary", "phpdocumentor-description"],
        recursive=False,
    ):
        text = " ".join(node.get_text(" ").split())
        if text:
            parts.append(text)
    return " ".join(parts)


def _parse_method_article(article: Tag, method_name: str) -> dict[str, Any]:
    """Parse a single method article element.

    :param article: The ``<article>`` BeautifulSoup tag for the method.
    :param method_name: Name of the method.
    :return: Dict with method details.
    """
    # Description
    summary_p = article.find("p", class_="phpdocumentor-summary")
    description = summary_p.get_text(strip=True) if summary_p else ""

    # Signature
    sig_code = article.find("code", class_="phpdocumentor-signature")
    signature = _extract_signature_text(sig_code) if sig_code else ""

    # Return type from signature
    return_type = ""
    response_span = (
        sig_code.find("span", class_="phpdocumentor-signature__response_type")
        if sig_code
        else None
    )
    if response_span:
        return_type = response_span.get_text(strip=True)

    # Parameters
    params = _parse_params(article, sig_code)

    # Return description (with optional sub-fields)
    return_description, return_fields = _parse_return_description(article)

    entry: dict[str, Any] = {
        "category": classify_category(method_name),
        "description": description,
        "http_method": infer_http_method(method_name),
        "params": params,
        "return_description": return_description,
        "return_type": return_type,
        "signature": signature,
    }

    if return_fields:
        entry["return_fields"] = return_fields

    return entry


def _extract_signature_text(sig_code: Tag) -> str:
    """Build a clean text signature from the code element.

    :param sig_code: The ``<code class="phpdocumentor-signature">`` tag.
    :return: Flattened signature string.
    """
    raw = sig_code.get_text()
    # Collapse whitespace and clean up
    parts = raw.split()
    sig = " ".join(parts)
    # Normalize spacing around punctuation
    for char in ["(", ")", "[", "]", ",", ":", "="]:
        sig = sig.replace(f" {char} ", f" {char} ")
    # Remove double spaces
    while "  " in sig:
        sig = sig.replace("  ", " ")
    return sig.strip()


def _parse_params(article: Tag, sig_code: Tag | None) -> list[dict[str, Any]]:
    """Parse the Parameters section of a method article.

    Uses the signature's bracket notation to determine required vs optional.

    :param article: The method ``<article>`` tag.
    :param sig_code: The signature ``<code>`` tag (for optional detection).
    :return: List of parameter dicts.
    """
    # Build a set of optional param names from the signature brackets
    optional_names: set[str] = set()
    if sig_code:
        for arg_span in sig_code.find_all(
            "span", class_="phpdocumentor-signature__argument"
        ):
            # If the arg_span contains a "[" bracket, it's optional
            text = arg_span.get_text()
            if "[" in text:
                name_span = arg_span.find(
                    "span", class_="phpdocumentor-signature__argument__name"
                )
                if name_span:
                    optional_names.add(name_span.get_text(strip=True).lstrip("$"))

    # Find the Parameters dl
    params_heading = None
    for h5 in article.find_all("h5"):
        if "Parameters" in h5.get_text():
            params_heading = h5
            break

    if not params_heading:
        return []

    dl = params_heading.find_next_sibling("dl", class_="phpdocumentor-argument-list")
    if not dl:
        return []

    params = []
    dts = dl.find_all("dt", class_="phpdocumentor-argument-list__entry")
    dds = dl.find_all("dd", class_="phpdocumentor-argument-list__definition")

    for dt, dd in zip(dts, dds):
        param = _parse_single_param(dt, dd, optional_names)
        if param:
            params.append(param)

    return params


def _parse_single_param(
    dt: Tag, dd: Tag, optional_names: set[str]
) -> dict[str, Any] | None:
    """Parse a single parameter dt/dd pair.

    :param dt: The ``<dt>`` tag.
    :param dd: The ``<dd>`` tag.
    :param optional_names: Set of parameter names known to be optional.
    :return: Parameter dict, or None on failure.
    """
    name_span = dt.find("span", class_="phpdocumentor-signature__argument__name")
    type_span = dt.find("span", class_="phpdocumentor-signature__argument__return-type")

    if not name_span:
        return None

    name = name_span.get_text(strip=True).lstrip("$")
    param_type = type_span.get_text(strip=True) if type_span else ""

    # Default value
    default_span = dt.find(
        "span", class_="phpdocumentor-signature__argument__default-value"
    )
    default = default_span.get_text(strip=True) if default_span else None

    # Description and sub-fields
    desc_section = dd.find("section", class_="phpdocumentor-description")
    param_description, fields = _extract_description_fields(desc_section)

    required = name not in optional_names

    result: dict[str, Any] = {
        "name": name,
        "type": param_type,
        "required": required,
        "default": default,
        "description": param_description,
    }

    if fields:
        result["fields"] = fields

    return result


def _extract_description_fields(
    desc_section: Tag | None,
) -> tuple[str, list[dict[str, str]]]:
    """Extract description text and structured sub-fields from a description section.

    If the section contains a ``<ul>`` with ``<li>`` items, each item is parsed
    as a sub-field (``name description`` split on first whitespace). The summary
    description comes from the ``<p>`` element before the list.

    :param desc_section: A ``<section class="phpdocumentor-description">`` tag,
        or ``None``.
    :return: Tuple of (description_text, list_of_field_dicts).
    """
    if not desc_section:
        return "", []

    ul = desc_section.find("ul")
    if not ul:
        return desc_section.get_text(strip=True), []

    fields: list[dict[str, str]] = []
    for li in ul.find_all("li", recursive=False):
        text = li.get_text(strip=True)
        parts = text.split(None, 1)
        if parts:
            fields.append(
                {
                    "name": parts[0],
                    "description": parts[1] if len(parts) > 1 else "",
                }
            )

    # Summary = first <p> before the <ul>
    p = desc_section.find("p")
    description = p.get_text(strip=True) if p else ""

    return description, fields


def _parse_return_description(
    article: Tag,
) -> tuple[str, list[dict[str, str]]]:
    """Extract the return value description from a method article.

    :param article: The method ``<article>`` tag.
    :return: Tuple of (return_description, return_fields).
    """
    for h5 in article.find_all("h5"):
        if "Return values" in h5.get_text():
            desc = h5.find_next_sibling("section", class_="phpdocumentor-description")
            if desc:
                return _extract_description_fields(desc)
    return "", []


# ---------------------------------------------------------------------------
# I/O layer (orchestration, HTTP fetching, CLI)
# ---------------------------------------------------------------------------


def fetch_with_delay(url: str, session: Any, delay: float = 0.5) -> str:
    """Fetch a URL with a polite delay.

    :param url: URL to fetch.
    :param session: A ``requests.Session`` instance.
    :param delay: Seconds to wait after the request.
    :return: Response text.
    """
    logger.info("Fetching %s", url)
    resp = session.get(url, timeout=30)
    resp.raise_for_status()
    time.sleep(delay)
    return resp.text


def _detect_pagination(methods: dict[str, Any]) -> dict[str, str]:
    """Detect getList/getListCount pagination pairs in a model's methods.

    :param methods: Dict of method names to method data.
    :return: Dict mapping list method names to their count method names.
    """
    pagination: dict[str, str] = {}
    method_names = set(methods.keys())
    for name in method_names:
        count_name = name + "Count"
        if count_name in method_names:
            pagination[name] = count_name
    return dict(sorted(pagination.items()))


def build_schema(
    models_html: str,
    fetch_fn: Any,
) -> dict[str, Any]:
    """Build the full schema from the models listing page.

    :param models_html: HTML of the models listing page.
    :param fetch_fn: Callable that takes a URL and returns HTML text.
    :return: Complete schema dict.
    """
    model_list = parse_model_list(models_html)
    # The listing page always names models, so zero links is a parse failure
    # rather than an empty upstream — the one case that cannot legitimately be
    # empty, and the one parse_model_list() cannot distinguish on its own.
    if not model_list:
        raise ExtractionFloorError(
            f"The models listing page at {MODELS_URL} parsed to zero model "
            "links, so no model page was even fetched. That page always lists "
            "models: an empty result means the response no longer contains a "
            "'phpdocumentor-content' container with 'classes/' links, not that "
            "there is nothing to extract.\n"
            "What to do: fetch that URL and update the selectors in "
            "parse_model_list() in tools/extract_schema.py to match, then "
            "re-run with --dry-run."
        )
    logger.info("Found %d models", len(model_list))

    models: dict[str, Any] = {}

    for model_info in model_list:
        name = model_info["name"]
        url = model_info["url"]
        try:
            class_html = fetch_fn(url)
            methods = parse_class_page(class_html)
            if methods:
                model_entry: dict[str, Any] = {
                    "description": parse_class_summary(class_html),
                    "methods": methods,
                    "url": url,
                }
                pagination = _detect_pagination(methods)
                if pagination:
                    model_entry["pagination"] = pagination
                models[name] = model_entry
                logger.info("  %s: %d methods", name, len(methods))
            else:
                logger.warning("  %s: no public methods found, skipping", name)
        except Exception:
            logger.warning("Failed to fetch/parse %s", name, exc_info=True)

    schema = _assemble_schema(models, "phpdocumentor_html")
    schema["metadata"]["source_url"] = MODELS_URL
    return schema


def build_schema_from_release(root: Path) -> dict[str, Any]:
    """Build the core schema from ``app/models`` in a Blesta release.

    Only classes extending ``AppModel`` are included; this skips the encoded
    ``License`` model and the ``LicenseManager`` library, matching the set of
    models the published source docs list.

    :param root: Blesta root directory (contains ``app/models``).
    :return: Complete schema dict.
    """
    models: dict[str, Any] = {}

    for php_file in sorted((root / "app" / "models").glob("*.php")):
        class_name, php_source = read_php_class(php_file)
        if class_name is None or not _APP_MODEL_PATTERN.search(php_source):
            logger.info("  %s: not an AppModel, skipping", php_file.name)
            continue
        methods = parse_php_file(php_source)
        if not methods:
            logger.warning("  %s: no public methods found, skipping", class_name)
            continue
        model_entry: dict[str, Any] = {
            "description": parse_class_description(php_source),
            "methods": methods,
            "source": f"app/models/{php_file.name}",
        }
        pagination = _detect_pagination(methods)
        if pagination:
            model_entry["pagination"] = pagination
        models[class_name] = model_entry
        logger.info("  %s: %d methods", class_name, len(methods))

    schema = _assemble_schema(models, "release_php_docblocks")
    schema["metadata"]["blesta_version"] = read_release_version(root)
    return schema


def _assemble_schema(models: dict[str, Any], source_type: str) -> dict[str, Any]:
    """Wrap extracted models with schema metadata.

    :param models: Model name -> model entry.
    :param source_type: Where the models were extracted from.
    :return: Complete schema dict.
    """
    return {
        "metadata": {
            "extracted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "inference": {
                "category": {
                    "description": "Inferred from method name prefix patterns",
                    "source": INFERENCE_SOURCE,
                },
                "http_method": {
                    "description": "Inferred from method name prefix patterns",
                    "source": INFERENCE_SOURCE,
                },
            },
            "model_count": len(models),
            "schema_version": SCHEMA_VERSION,
            "source_type": source_type,
            "total_methods": sum(len(m["methods"]) for m in models.values()),
        },
        "models": dict(sorted(models.items())),
    }


def main() -> None:
    """CLI entry point for schema extraction."""
    parser = argparse.ArgumentParser(
        description="Extract Blesta API schema from a release or source docs"
    )
    parser.add_argument(
        "--source",
        help=(
            "Blesta release directory, zip, or zip URL to parse app/models "
            "from. Without it, scrapes source-docs.blesta.com (5.x only)."
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=(
            "Output JSON file path "
            "(default: src/blesta_sdk/schemas/blesta_api_schema.json)"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and print stats without writing the file",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.5,
        help="Delay between HTTP requests in seconds (default: 0.5)",
    )
    parser.add_argument(
        "--allow-shrink",
        action="store_true",
        help=(
            "Accept a model count below the floor set by the previous run "
            "(use only when models were genuinely removed upstream)"
        ),
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    import requests

    session = requests.Session()
    session.headers.update({"User-Agent": "blesta-sdk-schema-extractor/1.0"})

    # The floor runs before the dry-run print and before the write, so a broken
    # extraction can neither be reported as a result nor overwrite the last good
    # schema. Issue #111: this used to be a warning and an exit 0.
    try:
        if args.source:
            source = f"app/models in the Blesta release at {args.source}"
            root = resolve_release(
                args.source, fetch_bytes=lambda u: _fetch_bytes(u, session)
            )
            schema = build_schema_from_release(root)
        else:
            source = MODELS_URL
            models_html = fetch_with_delay(MODELS_URL, session, delay=args.delay)

            def fetch_fn(url: str) -> str:
                return fetch_with_delay(url, session, delay=args.delay)

            schema = build_schema(models_html, fetch_fn)
        enforce_model_floor(
            schema["metadata"]["model_count"],
            source=source,
            output=args.output,
            baseline=previous_model_count(args.output),
            allow_shrink=args.allow_shrink,
        )
    except ExtractionFloorError as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from exc

    logger.info(
        "Schema: %d models, %d total methods",
        schema["metadata"]["model_count"],
        schema["metadata"]["total_methods"],
    )

    if args.dry_run:
        print(
            json.dumps(
                {
                    "metadata": schema["metadata"],
                    "model_names": sorted(schema["models"].keys()),
                },
                indent=2,
            )
        )
        return

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w") as f:
        # Minified: the schema is parsed via json.loads at runtime (whitespace
        # is irrelevant), so drop indentation to keep the bundled file small.
        json.dump(schema, f, separators=(",", ":"), sort_keys=True)

    logger.info("Schema written to %s", args.output)


if __name__ == "__main__":
    main()
