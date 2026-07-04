import types

import pytest

from aiobotocore import askssession
from aiobotocore.askssession import AsksSession


@pytest.fixture(autouse=True)
def _fake_asks(monkeypatch):
    """`asks` is a soft dep; stub it so constructor validation runs."""
    fake = types.SimpleNamespace(
        Session=lambda **kw: object(),
        errors=types.SimpleNamespace(),
    )
    monkeypatch.setattr(askssession, 'asks', fake)


def test_asks_rejects_proxies():
    with pytest.raises(NotImplementedError, match="Proxy support"):
        AsksSession(proxies={'http': 'http://proxy:8080'})


def test_asks_rejects_proxies_config():
    with pytest.raises(NotImplementedError, match="Proxy support"):
        AsksSession(proxies_config={'proxy_ca_bundle': '/tmp/ca'})


def test_asks_rejects_socket_options():
    with pytest.raises(NotImplementedError, match="socket"):
        AsksSession(socket_options=[(1, 2, 3)])


@pytest.mark.parametrize(
    'connector_arg',
    ['use_dns_cache', 'force_close', 'resolver', 'socket_factory'],
)
def test_asks_rejects_unsupported_connector_args(connector_arg):
    with pytest.raises(NotImplementedError, match=connector_arg):
        AsksSession(connector_args={connector_arg: 'anything'})


def test_asks_accepts_timeout_tuple():
    s = AsksSession(timeout=(2.0, 5.0))
    assert s._conn_timeout == 2.0
    assert s._read_timeout == 5.0


def test_asks_accepts_timeout_scalar():
    s = AsksSession(timeout=3.0)
    assert s._conn_timeout == 3.0
    assert s._read_timeout == 3.0


def test_asks_client_cert_tuple():
    s = AsksSession(client_cert=('/tmp/cert.pem', '/tmp/key.pem'))
    assert s._cert_file == '/tmp/cert.pem'
    assert s._key_file == '/tmp/key.pem'


def test_asks_client_cert_rejects_bad_type():
    with pytest.raises(TypeError):
        AsksSession(client_cert=object())
