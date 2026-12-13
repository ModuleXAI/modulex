"""The shipped catalog must have a loadable implementation for every declared tool."""
from importlib.metadata import entry_points
from pathlib import Path
import tomllib

from app.integrations import package_loader


def test_all_bundled_actions_are_installed():
    project = Path(__file__).resolve().parents[3] / "integrations/pyproject.toml"
    expected = tomllib.loads(project.read_text())["project"]["entry-points"]["modulex.tools"]
    installed = {entry.name: entry for entry in entry_points(group="modulex.tools")}
    assert set(installed) == set(expected)
    package_loader.reset_cache()
    discovered = package_loader.discover_package_integrations()
    assert set(discovered) == set(expected)
    for name, path in expected.items():
        assert installed[name].value == path
        provider = installed[name].load()
        actions = [item.name for item in provider.manifest.actions]
        actual = [tool.name for tool in provider.TOOLS]
        assert sorted(actual) == sorted(actions), name
        assert len(actual) == len(set(actual)), name
        assert sorted(row["name"] for row in discovered[name]["actions"]) == sorted(actions), name
