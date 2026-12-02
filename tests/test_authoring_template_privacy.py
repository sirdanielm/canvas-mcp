"""Check which authoring template files ordinary Git staging includes."""

import shutil
import subprocess
from pathlib import Path


def test_staging_keeps_public_templates_and_omits_private_provenance(tmp_path: Path):
    shutil.copyfile(Path(__file__).resolve().parents[1] / ".gitignore", tmp_path / ".gitignore")
    templates = tmp_path / "docs" / "authoring-templates"
    public = templates / "chemistry" / "assignment-body.template.html"
    private = templates / "fdhs-chemistry" / "nested" / "provenance.json"
    for path in (public, private):
        path.parent.mkdir(parents=True)
        path.write_text("fictional fixture", encoding="utf-8")

    empty_excludes = tmp_path / "empty-excludes"
    empty_excludes.touch()
    git = ["git", "-c", f"core.excludesFile={empty_excludes}", "-C", str(tmp_path)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "--", "docs"], check=True)
    staged = subprocess.check_output([*git, "ls-files", "--", "docs"], text=True).splitlines()
    assert staged == [public.relative_to(tmp_path).as_posix()]
