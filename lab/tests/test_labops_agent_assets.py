"""Static checks for the station-side Pi agent prompt assets.

These tests keep the skill frontmatter loadable and the shadow invariants from
drifting.  They do not test a host process; the host is not implemented yet.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parents[1] / "labops" / "agent"
SKILL_DIR = AGENT_DIR / ".agents" / "skills" / "labops-shadow"
SKILL_FILE = SKILL_DIR / "SKILL.md"

NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TEXT_SUFFIXES = {".md", ".json", ".example"}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _frontmatter(text: str) -> dict:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise AssertionError("SKILL.md must start with a YAML frontmatter block")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration as exc:
        raise AssertionError("SKILL.md frontmatter is not closed") from exc
    data = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise AssertionError(f"invalid frontmatter line: {line!r}")
        key, value = line.split(":", 1)
        data[key.strip()] = value.strip()
    return data


class SkillFormatTest(unittest.TestCase):
    def test_skill_frontmatter_is_pi_compatible(self):
        data = _frontmatter(_read(SKILL_FILE))
        name = data.get("name", "")
        description = data.get("description", "")
        self.assertRegex(name, NAME_RE)
        self.assertLessEqual(len(name), 64)
        self.assertTrue(description)
        self.assertLessEqual(len(description), 1024)
        self.assertIn("labops", description.lower())
        self.assertIn("t3", description.lower())

    def test_skill_references_exist(self):
        text = _read(SKILL_FILE)
        self.assertTrue((SKILL_DIR / "references" / "tiers.md").is_file())
        for match in re.finditer(r"`(references/[^`]+)`", text):
            self.assertTrue((SKILL_DIR / match.group(1)).is_file())

    def test_skill_has_no_raw_shell_instructions(self):
        lowered = _read(SKILL_FILE).lower()
        self.assertIn("no raw shell", lowered)
        self.assertIn("executed", lowered)
        for forbidden in ("subprocess.run", "start-process", "invoke-expression"):
            self.assertNotIn(forbidden, lowered)


class ContractTest(unittest.TestCase):
    def test_system_contract_covers_shadow_invariants(self):
        lowered = re.sub(r"\s+", " ", _read(AGENT_DIR / "SYSTEM.md").lower())
        for phrase in (
            "controlled execution",
            "no raw shell",
            "t3 hard-deny list is final",
            "untrusted data",
            "labops_exec",
            "executed` is true only",
            "tool_error",
            "never claim an execution succeeded",
        ):
            self.assertIn(phrase, lowered)

    def test_agents_context_has_station_facts(self):
        lowered = _read(AGENT_DIR / "AGENTS.md").lower()
        for phrase in (
            "session 0",
            "interactive",
            "lab-mcp",
            "models.json",
            "controlled execution",
            "no raw shell",
            "no gui automation",
        ):
            self.assertIn(phrase, lowered)


class ConfigTest(unittest.TestCase):
    def test_models_example_is_station_local(self):
        data = json.loads(_read(AGENT_DIR / "models.example.json"))
        providers = data["providers"]
        self.assertTrue(providers)
        for provider in providers.values():
            self.assertEqual(provider["api"], "openai-completions")
            self.assertTrue(provider["baseUrl"].startswith("http://127.0.0.1:"))
            self.assertTrue(provider["apiKey"].startswith("$"))
            self.assertTrue(provider["models"])

    def test_env_example_has_no_real_secrets(self):
        text = _read(AGENT_DIR / "agent.env.example")
        lines = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
        self.assertTrue(lines)
        for line in lines:
            self.assertIn("=", line)
            key, value = line.split("=", 1)
            self.assertTrue(key)
            self.assertNotRegex(value, r"^sk-[A-Za-z0-9]{8,}$")
        lowered = text.lower()
        self.assertNotIn("data and code", lowered)
        self.assertNotRegex(text, r"[A-Za-z]:\\+Users\\+")


class PrivacyTest(unittest.TestCase):
    def test_agent_assets_have_no_private_paths(self):
        patterns = (
            r"[A-Za-z]:\\+Users\\+(?!Public\b|Default\b)[A-Za-z]",
            r"Data and cod[e]",
            r"\bDESKTOP-[A-Z0-9]{4,}\b",
            r"(?<!\d)10\.\d{1,3}\.\d{1,3}\.\d{1,3}(?!\d)",
            r"(?<!\d)192\.168\.\d{1,3}\.\d{1,3}(?!\d)",
            r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+",
        )
        for path in AGENT_DIR.rglob("*"):
            if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
                continue
            if path.suffix == ".example" and path.name != "agent.env.example":
                continue
            text = _read(path)
            for pattern in patterns:
                self.assertIsNone(
                    re.search(pattern, text),
                    f"private pattern {pattern} in {path.relative_to(AGENT_DIR)}",
                )

    def test_relative_links_resolve(self):
        for path in AGENT_DIR.rglob("*.md"):
            text = _read(path)
            for match in re.finditer(r"\]\(([^)]+)\)", text):
                raw = match.group(1).strip().split(" ")[0].split("#")[0]
                if not raw or raw.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target = (path.parent / raw.replace("\\", "/")).resolve()
                self.assertTrue(target.exists(), f"missing link {raw} in {path.name}")


if __name__ == "__main__":
    unittest.main()
