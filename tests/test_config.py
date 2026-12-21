from dataclasses import fields

import pytest

from vsteer.config import KNOWN_KEYS, SETTINGS, Config, ConfigError, Setting, by_section, load, save


def test_missing_file_is_created_with_defaults(tmp_path):
    path = tmp_path / "sub" / "config.toml"
    cfg = load(path)
    assert cfg == Config()
    assert path.exists()
    assert load(path) == Config()


def test_roundtrip(tmp_path):
    path = tmp_path / "config.toml"
    cfg = Config(vs200_address="D3:F7:DD:C8:6A:69", swap=True, pulse_ms=300,
                 device_name='My "Ride"', network_address="192.168.1.140")
    save(cfg, path)
    assert load(path) == cfg


def test_corrupt_file_raises_config_error_with_path(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[steer\npulse_ms = ", encoding="utf-8")
    with pytest.raises(ConfigError) as err:
        load(path)
    assert str(path) in str(err.value)


@pytest.mark.parametrize("value", ["10", "5000", '"fast"', "true"])
def test_pulse_ms_out_of_range_rejected(tmp_path, value):
    path = tmp_path / "config.toml"
    path.write_text(f"[steer]\npulse_ms = {value}\n", encoding="utf-8")
    with pytest.raises(ConfigError) as err:
        load(path)
    assert "steer.pulse_ms" in str(err.value) and str(path) in str(err.value)


def test_swap_must_be_boolean(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[vs200]\nswap = "yes"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="vs200.swap"):
        load(path)


@pytest.mark.parametrize("value", ['"192.168.1.10:36866"', '"192.168.1"', '"lan"'])
def test_network_address_must_be_ipv4(tmp_path, value):
    path = tmp_path / "config.toml"
    path.write_text(f"[network]\naddress = {value}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="network.address"):
        load(path)


def test_valid_network_address_accepted(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[network]\naddress = "192.168.1.140"\n', encoding="utf-8")
    assert load(path).network_address == "192.168.1.140"


@pytest.mark.parametrize("value", ['""', '"' + "x" * 64 + '"'])
def test_device_name_must_fit_mdns(tmp_path, value):
    path = tmp_path / "config.toml"
    path.write_text(f"[zwift]\ndevice_name = {value}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="zwift.device_name"):
        load(path)


def test_section_must_be_a_table(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("steer = 300\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"\[steer\]"):
        load(path)


def test_default_path_uses_the_new_folder(monkeypatch, tmp_path):
    from vsteer.config import default_path

    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert default_path() == tmp_path / "V-Steer" / "config.toml"


def test_update_check_is_on_by_default_and_can_be_turned_off(tmp_path):
    p = tmp_path / "config.toml"
    assert load(p).check_updates is True
    p.write_text("[updates]\ncheck = false\n", encoding="utf-8")
    assert load(p).check_updates is False


def test_saved_config_keeps_the_update_switch(tmp_path):
    p = tmp_path / "config.toml"
    save(Config(check_updates=False), p)
    assert load(p).check_updates is False


@pytest.mark.parametrize("value", ["D3:F7:DD:C8:6A", "D3-F7-DD-C8-6A-69", "D3:F7:DD:C8:6A:6G", "remote"])
def test_vs200_address_must_be_a_bluetooth_address(tmp_path, value):
    """#8: a typo in the address would make V-Steer search forever without saying why."""
    p = tmp_path / "config.toml"
    p.write_text(f'[vs200]\naddress = "{value}"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="vs200.address"):
        load(p)


def test_lowercase_bluetooth_address_is_fine(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[vs200]\naddress = "d3:f7:dd:c8:6a:69"\n', encoding="utf-8")
    assert load(p).vs200_address == "d3:f7:dd:c8:6a:69"


def test_unknown_keys_are_reported(tmp_path, caplog):
    """#8: a typo like pulse_mss must not be ignored silently."""
    import logging

    p = tmp_path / "config.toml"
    p.write_text("[steer]\npulse_mss = 300\n[stear]\npulse_ms = 300\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="vsteer"):
        load(p)
    assert "steer.pulse_mss" in caplog.text and "[stear]" in caplog.text


@pytest.mark.parametrize("name", ["KICKR 🚴 BIKE", 'Valera "V" Bike', "back\\slash"])
def test_any_device_name_survives_save_and_load(tmp_path, name):
    """#8: emoji were written as JSON surrogate pairs that TOML rejects on the next start."""
    p = tmp_path / "config.toml"
    save(Config(device_name=name), p)
    assert load(p).device_name == name


def test_settings_added_in_new_versions_appear_in_an_old_file(tmp_path):
    """#18: an old config.toml gains the new sections, and keeps the user's values."""
    p = tmp_path / "config.toml"
    p.write_text('[vs200]\naddress = "D3:F7:DD:C8:6A:69"\nswap = true\n', encoding="utf-8")
    load(p)
    text = p.read_text(encoding="utf-8")
    assert "[updates]" in text and "check = true" in text
    cfg = load(p)
    assert cfg.vs200_address == "D3:F7:DD:C8:6A:69" and cfg.swap is True


def test_a_complete_file_is_not_rewritten(tmp_path):
    p = tmp_path / "config.toml"
    save(Config(), p)
    p.write_text(p.read_text(encoding="utf-8") + "# my note\n", encoding="utf-8")
    load(p)
    assert "# my note" in p.read_text(encoding="utf-8")


def test_new_settings_are_not_added_while_a_typo_is_in_the_file(tmp_path):
    """Review of #18: the rewrite must not delete the typo the warning just pointed at."""
    p = tmp_path / "config.toml"
    p.write_text("[steer]\npulse_mss = 300\n", encoding="utf-8")
    load(p)
    assert "pulse_mss = 300" in p.read_text(encoding="utf-8")


def test_a_crash_while_saving_keeps_the_old_file(tmp_path, monkeypatch):
    """Review of #18: the config is now rewritten on start, so a half-written file must not replace it."""
    from pathlib import Path

    p = tmp_path / "config.toml"
    p.write_text('[vs200]\naddress = "D3:F7:DD:C8:6A:69"\n', encoding="utf-8")
    real_write_text = Path.write_text

    def crash_midway(self, data, *args, **kwargs):
        real_write_text(self, data[:10], *args, **kwargs)
        raise OSError("power cut")

    monkeypatch.setattr(Path, "write_text", crash_midway)
    with pytest.raises(OSError):
        save(Config(swap=True), p)
    monkeypatch.undo()
    assert load(p).vs200_address == "D3:F7:DD:C8:6A:69"


def test_a_broken_file_error_says_how_to_recover(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[zwift]\ndevice_name = "broken\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="delete"):
        load(p)


def test_every_setting_is_written_read_and_known(tmp_path):
    """#22: one table; a setting can't be in the file but missing from load() or the key checks."""
    p = tmp_path / "config.toml"
    save(Config(), p)
    text = p.read_text(encoding="utf-8")
    for s in SETTINGS:
        section = text.split(f"[{s.section}]\n", 1)[1].split("\n\n", 1)[0]
        assert f"{s.key} = " in section
        assert s.key in KNOWN_KEYS[s.section]
    assert {f.name for f in fields(Config)} == {s.field for s in SETTINGS}


def test_saved_file_matches_the_old_template(tmp_path):
    """Existing defaults and comments keep the v0.2.1 template alongside new settings."""
    p = tmp_path / "config.toml"
    save(Config(), p)
    old = (
        '[vs200]\naddress = ""   # filled on first run\nswap = false               # false: + = right, - = left\n\n'
        "[steer]\npulse_ms = 200       # how long one tap holds the D-pad (50..2000)\n\n"
        '[zwift]\ndevice_name = "KICKR BIKE PRO 1337"\n\n'
        "[mywhoosh]\ndirect = false  # enable OpenBikeControl over the network\n\n"
        '[network]\naddress = ""   # empty = auto\n\n'
        "[updates]\ncheck = true        # look for a new version on GitHub at start\n"
    )

    def squeeze(text):
        return [" ".join(line.split()) for line in text.splitlines()]
    assert squeeze(p.read_text(encoding="utf-8")) == squeeze(old)


def test_settings_of_one_section_need_not_be_adjacent():
    """Review of #41: a setting appended later to an existing section joins it, once."""
    settings = (Setting("vs200", "address", "vs200_address"), Setting("steer", "pulse_ms", "pulse_ms"),
                Setting("vs200", "swap", "swap"))
    grouped = by_section(settings)
    assert list(grouped) == ["vs200", "steer"]
    assert [s.key for s in grouped["vs200"]] == ["address", "swap"]
