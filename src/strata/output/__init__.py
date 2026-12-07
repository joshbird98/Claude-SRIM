"""Output writers."""

from __future__ import annotations

from pathlib import Path


def write_outputs(res, outdir, formats=("srim", "csv", "json"), fluence_cm2=None) -> list:
    """Write the requested formats into ``outdir``; returns the file names written."""
    from . import srim_format, tables

    if getattr(res, "is_molecular", False):
        from .molecular import write_outputs as write_molecular

        return write_molecular(res, outdir, formats, fluence_cm2)
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    if "json" in formats:
        tables.write_json(res, out / "summary.json", fluence_cm2)
        written.append("summary.json")
    if "csv" in formats:
        written += tables.write_csv(res, out, fluence_cm2)
    if "srim" in formats:
        written += [f"srim/{f}" for f in srim_format.write_all(res, out / "srim")]
    if "xlsx" in formats:
        tables.write_xlsx(res, out / "results.xlsx", fluence_cm2)
        written.append("results.xlsx")
    if "hdf5" in formats:
        tables.write_hdf5(res, out / "results.h5", fluence_cm2)
        written.append("results.h5")
    if "raw" in formats:
        from ..library import RAW, save_raw

        save_raw(res, out / RAW)
        written.append(RAW)
    # always keep the exact job that produced these results
    from ..io import save_job

    save_job(res.job, out / "job.toml")
    written.append("job.toml")
    if "report" in formats:
        from ..report import write_run_report

        write_run_report(res, out / "report.html", fluence_cm2, files=written)
        written.append("report.html")
    return written
