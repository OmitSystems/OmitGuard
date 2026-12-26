from tests.guard.leak.registry import load_host_probes


def pytest_generate_tests(metafunc):
    if "probe" in metafunc.fixturenames:
        probes = load_host_probes().values()
        metafunc.parametrize("probe", probes, ids=[p.name for p in probes])
