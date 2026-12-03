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


def write_job_dict(path, data: dict, sweep: dict = None) -> None:
    """Write a job dict (as edited, e.g. with 'auto' thickness) and an optional sweep as TOML or JSON."""
    path = Path(path)
    data = {k: v for k, v in data.items() if k != "sweep"}
    if path.suffix.lower() == ".json":
        if sweep:
            data["sweep"] = sweep
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return
    text = _to_toml(data)
    if sweep:
        params = dict(sweep.get("parameters") or {})
        params.update({k: v for k, v in sweep.items() if k not in ("parameters", "combine", "name")})
        if params:
            text += "[sweep]\n"
            for k, v in params.items():
                text += f"{json.dumps(k)} = {_toml_value(v)}\n"
            if sweep.get("combine", "product") != "product":
                text += f'combine = "{sweep["combine"]}"\n'
            if sweep.get("name"):
                text += f"name = {json.dumps(sweep['name'])}\n"
    path.write_text(text, encoding="utf-8")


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
    for key in ("title", "notes", "tags"):
        if data.get(key) not in (None, "", []):
            lines.append(f"{key} = {_toml_value(data[key])}")
    if lines:
        lines.append("")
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
