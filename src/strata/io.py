"""Loading jobs from TOML, JSON, dicts and SRIM TRIM.IN files."""

from __future__ import annotations

import json
from pathlib import Path

from .model import Job


def toml_loads(text: str) -> dict:
    """Parse TOML (tomllib on Python 3.11+, the tomli package on 3.10)."""
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10
        import tomli as tomllib
    return tomllib.loads(text)


def load_job(source) -> Job:
    """Load a job from a Job, dict, or file path (.toml, .json, TRIM.IN)."""
    if isinstance(source, Job):
        return source
    if isinstance(source, dict):
        return Job.model_validate(source)
    path = Path(source)
    text = path.read_bytes()
    name = path.name.lower()
    if name.endswith(".toml") or name.endswith(".json"):
        if name.endswith(".toml"):
            data = toml_loads(text.decode("utf-8"))
        else:
            data = json.loads(text.decode("utf-8"))
        if isinstance(data, dict) and "sweep" in data:
            raise ValueError(f"'{path.name}' defines a [sweep]; run it with 'strata batch {path.name}'")
        return Job.model_validate(data)
    if name.endswith(".in") or b"TRIM Calculations" in text[:200]:
        from .trimin import read_trim_in

        return read_trim_in(path)
    raise ValueError(f"Don't know how to read '{path}'. Use .toml, .json or a TRIM.IN file.")


def save_job(job: Job, path) -> None:
    path = Path(path)
    data = job.model_dump(mode="json", exclude_none=True)
    if path.suffix.lower() == ".json":
        path.write_text(json.dumps(data, indent=2))
    else:
        path.write_text(_to_toml(data))


def _toml_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    raise TypeError(type(v))


def _to_toml(data: dict) -> str:
    lines = []
    if "title" in data:
        lines.append(f"title = {_toml_value(data['title'])}\n")
    for section in ("ion", "simulation", "output"):
        if section in data:
            lines.append(f"[{section}]")
            for k, v in data[section].items():
                lines.append(f"{k} = {_toml_value(v)}")
            lines.append("")
    for layer in data.get("target", []):
        lines.append("[[target]]")
        for k, v in layer.items():
            if k != "elements":
                lines.append(f"{k} = {_toml_value(v)}")
        els = ", ".join(
            "{" + ", ".join(f"{k} = {_toml_value(v)}" for k, v in el.items()) + "}" for el in layer["elements"]
        )
        lines.append(f"elements = [{els}]")
        lines.append("")
    return "\n".join(lines) + "\n"
