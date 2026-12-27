# CUI // SP-CTI
"""squid_port.py moves the LLM egress port make-before-break (rpx-egr-03).

ICDEV follows the published URL file on every LLM call, so the order matters:
the new port must be OPEN before it is published, and the old one may close
only after callers have had time to re-read the file.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools.proxy import squid_port

CONF = """acl localclients src 127.0.0.1/32
http_port 127.0.0.1:3128  # icdev-egress-port
http_access deny all
"""


@pytest.fixture()
def files(tmp_path: Path):
    conf, url = tmp_path / "squid.conf", tmp_path / "egress_url"
    conf.write_text(CONF, encoding="utf-8")
    url.write_text("http://127.0.0.1:3128\n", encoding="utf-8")
    return conf, url


def test_only_the_marked_line_is_parsed_and_rewritten():
    assert squid_port.marked_ports(CONF) == [("127.0.0.1", 3128)]
    both = squid_port.with_ports(CONF, "127.0.0.1", [3128, 3150])
    assert squid_port.marked_ports(both) == [("127.0.0.1", 3128), ("127.0.0.1", 3150)]
    assert both.splitlines()[0] == "acl localclients src 127.0.0.1/32"
    assert both.splitlines()[-1] == "http_access deny all"


def test_an_unmarked_config_is_refused():
    with pytest.raises(LookupError):
        squid_port.with_ports("http_port 3128\n", "127.0.0.1", [3150])


def test_rotation_opens_publishes_drains_then_closes(files, monkeypatch):
    conf, url = files
    events = []
    monkeypatch.setattr(squid_port, "_reconfigure",
                        lambda squid, c: events.append(("reconfigure", [p for _, p in squid_port.marked_ports(c.read_text())],
                                                        url.read_text().strip())))
    monkeypatch.setattr(squid_port, "_wait", lambda h, p, want_open, timeout=15.0: events.append(("wait", p, want_open)) or True)
    monkeypatch.setattr(squid_port.time, "sleep", lambda s: events.append(("drain", s)))
    result = squid_port.set_port(conf, url, 3150, drain=3.0)
    assert events == [
        ("reconfigure", [3128, 3150], "http://127.0.0.1:3128"),  # both open, old still published
        ("wait", 3150, True),
        ("drain", 3.0),                                           # published before the drain
        ("reconfigure", [3150], "http://127.0.0.1:3150"),
        ("wait", 3128, False),
    ]
    assert result == {"old_port": 3128, "new_port": 3150, "url": "http://127.0.0.1:3150", "old_port_closed": True}
    assert squid_port.marked_ports(conf.read_text()) == [("127.0.0.1", 3150)]


def test_a_port_squid_never_opens_restores_the_old_config_and_url(files, monkeypatch):
    conf, url = files
    monkeypatch.setattr(squid_port, "_reconfigure", lambda squid, c: None)
    monkeypatch.setattr(squid_port, "_wait", lambda *a, **k: False)
    with pytest.raises(squid_port.SquidUnavailable):
        squid_port.set_port(conf, url, 3150)
    assert conf.read_text() == CONF
    assert url.read_text().strip() == "http://127.0.0.1:3128"


def test_cli_exit_codes(files, monkeypatch):
    conf, url = files
    assert squid_port.main(["--set", "3128", "--conf", str(conf), "--url-file", str(url)]) == 1
    monkeypatch.setattr(squid_port, "_reconfigure",
                        lambda squid, c: (_ for _ in ()).throw(squid_port.SquidUnavailable("no squid")))
    assert squid_port.main(["--set", "3150", "--conf", str(conf), "--url-file", str(url)]) == 2
    assert conf.read_text() == CONF  # a squid that cannot be driven leaves nothing half-done
