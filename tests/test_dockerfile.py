"""The image must be able to import every provider the API can be told to use.

A provider that works locally and not in the image is the worst kind of green: the tests import the
package from the development environment, where the optional extra happens to be installed. On
2026-12-12 the deployed app answered 503 ("provider 'azure' needs langchain-openai: uv sync --extra
openai") for exactly this reason — the Dockerfile synced `serve` and not `openai`.
"""

from __future__ import annotations

import re

import pytest

from tests.conftest import ROOT

DOCKERFILE = ROOT / "Dockerfile"
PYPROJECT = ROOT / "pyproject.toml"

# An extra that a runtime provider needs, and the module that proves it is installed.
PROVIDER_EXTRAS = {"openai": "langchain_openai"}


def dockerfile() -> str:
    return DOCKERFILE.read_text(encoding="utf-8")


def extras_in_pyproject() -> set[str]:
    text = PYPROJECT.read_text(encoding="utf-8")
    return set(re.findall(r"^([a-z][a-z0-9-]*) = \[", text, flags=re.MULTILINE))


def test_every_provider_extra_is_synced_in_the_image() -> None:
    text = dockerfile()
    synced = set(re.findall(r"--extra ([a-z][a-z0-9-]*)", text))
    available = extras_in_pyproject()
    for extra in PROVIDER_EXTRAS:
        assert extra in available, (
            f"pyproject no longer declares the {extra!r} extra, but a provider depends on it"
        )
        assert extra in synced, (
            f"the image does not install the {extra!r} extra, so that provider cannot start "
            f"in production even though it works locally; add --extra {extra} to the uv sync line"
        )


def test_the_image_imports_the_provider_module_at_build_time() -> None:
    """The build must fail rather than ship an image that cannot construct its provider."""
    text = dockerfile()
    assert PROVIDER_EXTRAS["openai"] in text, (
        "the Dockerfile should import langchain_openai during the build, so a missing extra "
        "fails the build instead of the first generated request"
    )


@pytest.mark.parametrize("extra", sorted(PROVIDER_EXTRAS))
def test_the_extra_names_a_module_a_provider_imports(extra: str) -> None:
    module = PROVIDER_EXTRAS[extra]
    sources = "\n".join(
        path.read_text(encoding="utf-8") for path in (ROOT / "src" / "regcite").glob("*.py")
    )
    assert f"import {module}" in sources or f"from {module}" in sources, (
        f"{module} is not imported by any provider module; the extra may be stale"
    )
