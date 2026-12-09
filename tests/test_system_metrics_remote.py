"""Known-answer and malformed-input tests for the remote metrics parsers."""

import pytest

from ashyterm.utils import system_metrics as sm


def _remote_text(**fields: str) -> str:
    body = "\n".join(f"{key}={value}" for key, value in fields.items())
    return (
        f"noise before\n{sm._BEGIN_SENTINEL}\n{body}\n{sm._END_SENTINEL}\nnoise after"
    )


_NET1 = "eth0: 1000 0 0 0 0 0 0 0 5000 0 0 0 0 0 0 0;"
_NET2 = "eth0: 3000 0 0 0 0 0 0 0 9000 0 0 0 0 0 0 0;"


def test_parse_remote_output_known_answer():
    metrics = sm.parse_remote_output(
        _remote_text(
            os='"Debian GNU/Linux 12"',
            kernel="6.1.0",
            host="web01",
            arch="x86_64",
            cores="4",
            stat1="cpu  100 0 100 800 0 0 0 0",
            stat2="cpu  200 0 200 1600 0 0 0 0",
            net1=_NET1,
            net2=_NET2,
            sleep="2",
            memtotal="1000",
            memavail="250",
            swaptotal="400",
            swapfree="100",
            load="0.50 0.25 0.10 1/100 123",
            disk="/dev/sda1 1000 500 500 50% /",
            uptime="3661.5",
        )
    )

    assert metrics.os_name == "Debian GNU/Linux 12"
    assert (metrics.hostname, metrics.kernel, metrics.cores) == ("web01", "6.1.0", 4)
    assert metrics.cpu_percent == pytest.approx(20.0)
    assert (metrics.mem_used, metrics.mem_total) == (750 * 1024, 1000 * 1024)
    assert (metrics.swap_used, metrics.swap_total) == (300 * 1024, 400 * 1024)
    assert metrics.load == (0.5, 0.25, 0.1)
    assert (metrics.disk_percent, metrics.disk_mount) == (50.0, "/")
    assert metrics.uptime_seconds == 3661
    assert metrics.net_rx_bps == pytest.approx(1000.0)
    assert metrics.net_tx_bps == pytest.approx(2000.0)


def test_top_processes_uses_cpu_delta_and_ranks():
    before = {1: ("busy", 100, 10), 2: ("idle", 50, 400)}
    after = {1: ("busy", 300, 10), 2: ("idle", 50, 400), 3: ("fresh", 20, 5)}
    total, by_cpu, by_mem = sm.top_processes(
        before, after, seconds=2.0, clk_tck=100, page_size=4096, mem_total=4096 * 1000
    )

    assert total == 3
    assert [p.name for p in by_cpu] == ["busy", "fresh", "idle"]
    assert by_cpu[0].cpu == pytest.approx(100.0)  # 200 ticks / (100 * 2 s)
    assert by_cpu[1].cpu == pytest.approx(10.0)  # new pid counts from zero
    assert [p.name for p in by_mem][0] == "idle"
    assert by_mem[0].mem == pytest.approx(40.0)


def test_top_processes_ignores_helper_commands_and_pid_reuse():
    before = {1: ("worker", 500, 1)}
    after = {1: ("worker", 20, 1), 2: ("awk", 999, 1)}  # ticks fell: pid reused
    _total, by_cpu, _by_mem = sm.top_processes(
        before, after, seconds=1.0, clk_tck=100, page_size=4096, mem_total=1
    )
    assert [p.name for p in by_cpu] == ["worker"]
    assert by_cpu[0].cpu == pytest.approx(20.0)


def test_parse_df_disks_filters_and_converts():
    text = (
        "Filesystem 1024-blocks Used Available Capacity Mounted on;"
        "/dev/sda1 1000 500 500 50% /;"
        "/dev/loop0 100 100 0 100% /snap/core;"
        "tmpfs 10 1 9 10% /run;"
        "/dev/sda1 1000 500 500 50% /again;"
        "/dev/sdb1 2000 1800 200 90% /mnt/data disk;"
    )
    disks = sm.parse_df_disks(text)
    assert [(d.mount, d.percent, d.size) for d in disks] == [
        ("/", 50.0, 1000 * 1024),
        ("/mnt/data disk", 90.0, 2000 * 1024),
    ]


@pytest.mark.parametrize(
    "bad",
    ["1e400", "nan", "inf", "-5", "", "abc", "12abc"],
)
def test_malformed_numbers_become_none(bad):
    assert sm._to_int(bad) is None
    metrics = sm.parse_remote_output(
        _remote_text(host="h", memtotal=bad, memavail=bad, uptime=bad, cores=bad)
    )
    assert metrics.mem_total is None
    assert metrics.uptime_seconds is None
    assert metrics.cores is None


@pytest.mark.parametrize(
    "line",
    [
        "/dev/sda1 abc 500 500 50% /",
        "/dev/sda1 1000 500 500 nan% /",
        "/dev/sda1 1e400 500 500 50% /",
        "/dev/sda1 1000 500",
        ";;;",
    ],
)
def test_malformed_df_lines_are_skipped(line):
    assert sm.parse_df_disks(line) == ()


@pytest.mark.parametrize("text", ["", "no sentinel here", f"{sm._BEGIN_SENTINEL}\n"])
def test_unrecognised_output_is_unavailable(text):
    with pytest.raises(sm.MetricsUnavailable):
        sm.parse_remote_output(text)
