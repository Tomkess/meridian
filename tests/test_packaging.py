"""Packaging invariants (FEAT-012).

These guard the release flow's assumptions. Breaking one of them does not fail
any other test — it fails a release, quietly, later.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement

REPO_ROOT = Path(__file__).resolve().parents[1]

# FEAT-031: what `meridian[docs]` adds. None of it may reach a plain install.
_DOCUMENT_STACK = {"docling", "docling-core", "docling-ibm-models", "docling-parse", "ocrmac", "torch"}


@pytest.fixture(scope="module")
def pyproject() -> dict:
    with open(REPO_ROOT / "pyproject.toml", "rb") as f:
        return tomllib.load(f)


class TestVersionSingleSource:
    def test_version_is_static_in_pyproject(self, pyproject: dict) -> None:
        """`uv version` refuses to operate on a dynamic version.

        This was learned the hard way: resolving the version from
        meridian/__init__.py made `uv version --bump` fail outright.
        """
        assert "version" in pyproject["project"]
        assert "version" not in pyproject["project"].get("dynamic", [])

    def test_package_version_matches_pyproject(self, pyproject: dict) -> None:
        from meridian import __version__

        assert __version__ == pyproject["project"]["version"], (
            "meridian.__version__ disagrees with pyproject.toml — the package is "
            "probably installed from a different source tree than this checkout"
        )

    def test_version_module_holds_no_release_literal(self) -> None:
        """The version must not be hardcoded in two places again.

        The `0.0.0+dev` sentinel is allowed — it is the source-tree fallback for
        when the package was never installed, not a second source of truth.
        """
        import re

        source = (REPO_ROOT / "meridian" / "__init__.py").read_text()
        assert "importlib.metadata" in source

        literals = set(re.findall(r'__version__\s*=\s*"([^"]+)"', source))
        assert literals <= {"0.0.0+dev"}, (
            f"real version literal(s) in meridian/__init__.py: {literals - {'0.0.0+dev'}}"
        )


class TestDependencyGroups:
    def test_dev_tooling_is_a_dependency_group(self, pyproject: dict) -> None:
        """Dev tools belong in [dependency-groups], not in the installable extras."""
        groups = pyproject.get("dependency-groups", {})
        assert "dev" in groups
        assert "dev" not in pyproject["project"].get("optional-dependencies", {})

    def test_rerank_stays_a_real_extra(self, pyproject: dict) -> None:
        """`meridian[rerank]` is a user-facing install option, not dev tooling."""
        extras = pyproject["project"].get("optional-dependencies", {})
        assert "rerank" in extras

    def test_docs_is_a_real_extra(self, pyproject: dict) -> None:
        """FEAT-031: `meridian[docs]` installs docling, ocrmac on macOS and onnxruntime elsewhere."""
        extras = pyproject["project"].get("optional-dependencies", {})
        assert "docs" in extras
        reqs = {Requirement(spec).name: Requirement(spec) for spec in extras["docs"]}
        assert {"docling", "ocrmac", "onnxruntime"} <= set(reqs)
        ocrmac = reqs["ocrmac"].marker
        assert ocrmac is not None, "ocrmac is macOS-only (Apple Vision) and needs a platform marker"
        assert ocrmac.evaluate({"sys_platform": "darwin"})
        assert not ocrmac.evaluate({"sys_platform": "linux"})
        onnx = reqs["onnxruntime"].marker
        assert onnx is not None, "onnxruntime is for RapidOCR off macOS and needs a platform marker"
        assert onnx.evaluate({"sys_platform": "linux"})
        assert not onnx.evaluate({"sys_platform": "darwin"})

    def test_document_stack_stays_out_of_the_core_install(self, pyproject: dict) -> None:
        """docling pulls torch and model downloads; a plain install must not."""
        core = {Requirement(spec).name for spec in pyproject["project"]["dependencies"]}
        assert not core & _DOCUMENT_STACK, f"moved into core dependencies: {core & _DOCUMENT_STACK}"

    def test_dev_group_covers_the_release_gate(self, pyproject: dict) -> None:
        names = " ".join(pyproject["dependency-groups"]["dev"])
        for tool in ("pytest", "ruff", "mypy"):
            assert tool in names, f"{tool} missing — scripts/release.sh runs it"


class TestLockfile:
    def test_lockfile_is_tracked(self) -> None:
        assert (REPO_ROOT / "uv.lock").exists(), (
            "uv.lock must be committed — the release gate runs `uv run --locked`"
        )

    def test_release_script_uses_the_locked_environment(self) -> None:
        """A gate that runs on an ambient interpreter is not a gate.

        CI cannot run on this repo, so scripts/release.sh is the only
        verification there is; it must not test against whatever Python
        happens to be first on PATH.
        """
        script = (REPO_ROOT / "scripts" / "release.sh").read_text()
        assert "uv run --locked python -m pytest" in script
        assert "uv lock --check" in script

    def test_default_install_pulls_no_document_stack(self) -> None:
        """`uv sync` without extras must resolve to no docling, ocrmac or torch.

        Walks meridian's locked base dependencies (following any `pkg[extra]`
        edges, ignoring markers so the check errs strict) and asserts the
        document stack is unreachable without `--extra docs`.
        """
        with open(REPO_ROOT / "uv.lock", "rb") as f:
            packages = {p["name"]: p for p in tomllib.load(f)["package"]}

        def edges(pkg: dict, extras: list[str]) -> list[dict]:
            deps = list(pkg.get("dependencies", []))
            for extra in extras:
                deps += pkg.get("optional-dependencies", {}).get(extra, [])
            return deps

        seen: set[str] = set()
        stack = edges(packages["meridian"], [])
        while stack:
            dep = stack.pop()
            name = dep["name"]
            key = name + "[" + ",".join(sorted(dep.get("extra", []))) + "]"
            if key in seen:
                continue
            seen.add(key)
            stack += edges(packages[name], dep.get("extra", []))

        reachable = {k.split("[")[0] for k in seen}
        assert not reachable & _DOCUMENT_STACK, (
            f"default install reaches {sorted(reachable & _DOCUMENT_STACK)}; "
            "docling belongs behind the `docs` extra"
        )


class TestSurfaceStaysCut:
    """FEAT-014 removed vendor coupling and four low-value skills.

    These guard the deletions: each is the kind of thing that creeps back in
    without anyone deciding to bring it back.
    """

    def test_databricks_module_is_gone(self) -> None:
        assert not (REPO_ROOT / "meridian" / "databricks.py").exists()

    def test_no_databricks_references_in_source(self) -> None:
        import re

        offenders = []
        for path in (REPO_ROOT / "meridian").rglob("*.py"):
            if re.search(r"databricks", path.read_text(), re.IGNORECASE):
                offenders.append(path.name)
        assert not offenders, f"Databricks references remain in: {offenders}"

    def test_deleted_skills_stay_deleted(self) -> None:
        bundled = REPO_ROOT / "meridian" / "skills" / "commands"
        dogfood = REPO_ROOT / ".claude" / "commands" / "meridian"
        for name in ("plan.md", "challenge.md", "roadmap.md", "connect-dots.md"):
            assert not (bundled / name).exists(), f"{name} came back in the package"
            assert not (dogfood / name).exists(), f"{name} came back in .claude"

    def test_help_is_generated_not_hand_written(self) -> None:
        """The 309-line manual drifted — link-job/unlink-job were undiscoverable.

        Deriving the listing from `app.registered_commands` makes that
        impossible, so assert the derivation rather than the output.
        """
        source = (REPO_ROOT / "meridian" / "cli.py").read_text()
        assert "app.registered_commands" in source


class TestReportTemplateShips:
    """FEAT-028 AC9. A template missing from package-data is invisible here and
    fails only once installed, which is the worst time to find out."""

    def test_template_is_declared_in_package_data(self, pyproject: dict) -> None:
        patterns = pyproject["tool"]["setuptools"]["package-data"]["meridian"]
        assert any(
            p in ("templates/*.tmpl", "templates/report.html.tmpl") for p in patterns
        ), f"report template not covered by package-data: {patterns}"

    def test_template_is_a_member_of_the_built_wheel(self, tmp_path: Path) -> None:
        """Builds a real wheel and looks inside it.

        A skip here would defeat the purpose — the whole failure mode is that
        nothing in the source tree notices — so this falls back through the
        builders the project actually has rather than skipping on the first
        one that is missing. `uv` is how this repo builds; `python -m build` is
        the fallback for an environment that only has that.
        """
        import shutil
        import subprocess
        import sys
        import zipfile

        candidates: list[list[str]] = []
        if shutil.which("uv"):
            candidates.append(["uv", "build", "--wheel", "--out-dir", str(tmp_path)])
        candidates.append(
            [sys.executable, "-m", "build", "--wheel", "--outdir", str(tmp_path)]
        )

        failures = []
        for cmd in candidates:
            proc = subprocess.run(
                cmd, cwd=REPO_ROOT, capture_output=True, text=True
            )
            if proc.returncode == 0:
                break
            failures.append(f"{cmd[0]}: {proc.stderr[-200:]}")
        else:
            pytest.fail("could not build a wheel with any builder: " + " | ".join(failures))

        wheels = list(tmp_path.glob("*.whl"))
        assert wheels, "no wheel produced"
        with zipfile.ZipFile(wheels[0]) as zf:
            names = zf.namelist()
        assert "meridian/templates/report.html.tmpl" in names, (
            f"template missing from wheel; got {[n for n in names if 'templates' in n]}"
        )

    def test_template_resolves_through_importlib_resources(self) -> None:
        """Asserts the lookup the code actually performs. A
        `Path(__file__)`-relative one passes in the source tree and fails in a
        wheel, so the mechanism is the thing worth pinning."""
        from meridian import report

        source = (REPO_ROOT / "meridian" / "report.py").read_text()
        assert "importlib.resources" in source
        assert report.PAYLOAD_START in report.load_template()
