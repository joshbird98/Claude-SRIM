import json

from click.testing import CliRunner

from strata.cli import main, parse_formula


def test_parse_formula():
    assert parse_formula("Al2O3") == {"Al": 2.0, "O": 3.0}
    assert parse_formula("Si") == {"Si": 1.0}


def test_new_and_run_json(tmp_path):
    r = CliRunner()
    job = tmp_path / "j.toml"
    res = r.invoke(main, ["new", "-i", "P", "-e", "100", "-t", "Si", "-n", "300", "-o", str(job)])
    assert res.exit_code == 0, res.output
    out = tmp_path / "out"
    res = r.invoke(main, ["run", str(job), "--json", "-q", "-o", str(out), "-f", "json,csv"])
    assert res.exit_code == 0, res.output
    s = json.loads(res.output)
    assert s["ions"] == 300 and s["projected_range_A"] > 0
    assert (out / "summary.json").is_file()


def test_schema_and_stopping():
    r = CliRunner()
    res = r.invoke(main, ["schema"])
    assert res.exit_code == 0 and '"Job"' in res.output or '"title"' in res.output
    res = r.invoke(main, ["stopping", "B", "Si", "--json", "--points", "5"])
    d = json.loads(res.output)
    assert len(d["table"]) == 5


def test_bad_job_file_gives_exit_code_1(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text("[ion]\nspecies='Xx'\nenergy_keV=10\n")
    res = CliRunner().invoke(main, ["run", str(bad), "-q"])
    assert res.exit_code == 1
