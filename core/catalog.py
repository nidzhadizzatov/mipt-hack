import json
from pathlib import Path

from core.models import Program

CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "programs.json"


def load_programs() -> list[Program]:
    programs = [Program.model_validate(row) for row in json.loads(CATALOG_PATH.read_text("utf-8"))]
    ids = [p.id for p in programs]
    if len(ids) != len(set(ids)):
        raise ValueError("Program ids must be unique")
    return programs
