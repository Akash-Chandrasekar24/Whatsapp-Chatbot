from dataclasses import dataclass
from pathlib import Path

SKILLS_DIR = Path(__file__).parent / "skills"


@dataclass(frozen=True)
class Skill:
    name: str
    tools: frozenset[str]  # the skill is shown to the model only if all of these tools are available
    instructions: str


def _parse(path: Path) -> Skill:
    """Read one skill file: a small header (name, tools) between '---' lines, then the instructions."""
    _, header, body = path.read_text(encoding="utf-8").split("---", 2)
    fields = dict(line.split(":", 1) for line in header.strip().splitlines())
    tools = frozenset(t.strip() for t in fields["tools"].split(","))
    return Skill(name=fields["name"].strip(), tools=tools, instructions=body.strip())


SKILLS = [_parse(path) for path in sorted(SKILLS_DIR.glob("*.md"))]


def active_instructions(available_tools: set[str]) -> list[str]:
    """Instructions of the skills whose tools are all available to this employee right now."""
    return [skill.instructions for skill in SKILLS if skill.tools <= available_tools]


def inactive_skills(available_tools: set[str]) -> dict[str, set[str]]:
    """Skill name -> the tools it is missing. For logging, so a wrong tool name is easy to spot."""
    return {s.name: set(s.tools - available_tools) for s in SKILLS if not s.tools <= available_tools}
