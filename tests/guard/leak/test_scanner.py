from tests.guard.leak.scan import new_seed, scan, scan_tree


def test_scan_finds_planted_value():
    s = new_seed()
    assert scan({"a": "clean", "b": f"x {s} y"}, s) == ["b"]


def test_scan_finds_utf16_case_and_local_part_variants(tmp_path):
    s = new_seed()
    (tmp_path / "log.txt").write_bytes(s.encode("utf-16-le"))
    (tmp_path / "up.txt").write_text(s.upper())
    (tmp_path / "lp.txt").write_text(s.split("@")[0])
    assert {p.name for p in scan_tree(tmp_path, s)} == {"log.txt", "up.txt", "lp.txt"}


def test_scan_tree_recurses_and_reads_binary(tmp_path):
    s = new_seed()
    d = tmp_path / "a" / "b"
    d.mkdir(parents=True)
    (d / "mem.bin").write_bytes(b"\x00\xff" + s.encode() + b"\x00")
    assert [p.name for p in scan_tree(tmp_path, s)] == ["mem.bin"]


def test_scan_clean_tree_and_clean_channels_are_empty(tmp_path):
    s = new_seed()
    (tmp_path / "ok.txt").write_text("<EMAIL_ADDRESS_1>")
    assert scan_tree(tmp_path, s) == [] and scan({"a": b"<EMAIL_ADDRESS_1>"}, s) == []


def test_seeds_are_unique():
    assert len({new_seed() for _ in range(50)}) == 50
