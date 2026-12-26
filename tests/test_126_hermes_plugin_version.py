"""The Hermes plugin states one version: ``__version__`` in its package equals ``plugin.yaml``'s.

The Hermes catalog review of the 1.25.1 re-pin found them apart (0.2.0 against 0.3.3).
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

PLUGIN = Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "plugin" / "strata"


def test_the_package_version_equals_plugin_yaml() -> None:
    manifest = yaml.safe_load((PLUGIN / "plugin.yaml").read_text(encoding="utf-8"))
    source = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    (found,) = re.findall(r'^__version__ = "([^"]+)"$', source, flags=re.M)
    assert found == str(manifest["version"])
