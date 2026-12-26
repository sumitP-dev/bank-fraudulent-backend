import stat

from scripts.create_env import add_missing


def test_creates_a_private_file_with_random_secrets(tmp_path):
    example, target = tmp_path / "example", tmp_path / "env"
    example.write_text("# note\nPORT=1\nSECRET=CHANGE_ME\nOTHER=CHANGE_ME\n")
    assert add_missing(example, target) == ["PORT", "SECRET", "OTHER"]
    values = dict(line.split("=", 1) for line in target.read_text().splitlines())
    assert values["PORT"] == "1"
    assert "CHANGE_ME" not in values.values() and values["SECRET"] != values["OTHER"]
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_adds_only_missing_settings_and_keeps_existing_values(tmp_path):
    example, target = tmp_path / "example", tmp_path / "env"
    example.write_text("SECRET=CHANGE_ME\nNEW=2\n")
    target.write_text("SECRET=mine")
    assert add_missing(example, target) == ["NEW"]
    assert target.read_text() == "SECRET=mine\nNEW=2\n"
    assert add_missing(example, target) == []
