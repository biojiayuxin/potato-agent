"""Exercise the repository's own Hermes Lite loader with a private HERMES_HOME."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1]
HERMES = SKILL.parents[2] / "hermes-lite"


@unittest.skipUnless((HERMES / "tools/skills_tool.py").exists(), "run from the Potato Agent repository")
class TestHermes(unittest.TestCase):
    def test_skill_discovery_and_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / ".hermes"
            category = SKILL.parent.name
            target = home / "skills" / category / SKILL.name
            shutil.copytree(SKILL, target)
            # Import in a new process so the test cannot reuse the user's cached skill registry.
            command = """
import json
from agent.prompt_builder import build_skills_system_prompt
from tools.skills_tool import skill_view, skills_list

name = "transcriptome_analysis"
doc = json.loads(skill_view(name))
files = ["scripts/Snakefile", "scripts/prepDE.py3", "scripts/config.yaml", "scripts/run_deseq2.R"]
for paths in doc["linked_files"].values():
    files.extend(paths)
print(json.dumps({
    "index": json.loads(skills_list())["skills"],
    "discoverable": name in build_skills_system_prompt(),
    "skill": doc,
    "files": {path: json.loads(skill_view(name, file_path=path))["content"] for path in files},
}))
"""
            proc = subprocess.run([sys.executable, "-B", "-c", command], cwd=HERMES,
                                  env=dict(os.environ, HOME=tmp, HERMES_HOME=str(home)),
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            doc = result["skill"]
            self.assertTrue(result["discoverable"])
            self.assertIn((SKILL.name, category), [(s["name"], s["category"]) for s in result["index"]])
            self.assertEqual(doc["readiness_status"], "available")
            self.assertEqual(Path(doc["skill_dir"]), target)
            self.assertIn(str(target / "scripts/rnaseq.py"), doc["content"])
            self.assertNotIn("$" + "{HERMES_SKILL_DIR}", doc["content"])
            self.assertIn("scripts/rnaseq.py", doc["linked_files"]["scripts"])
            self.assertEqual(set(doc["linked_files"]["references"]),
                             {f"references/{p.name}" for p in (SKILL / "references").glob("*.md")})
            for name, content in result["files"].items():
                self.assertEqual(content, (SKILL / name).read_text())
