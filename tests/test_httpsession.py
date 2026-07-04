import socket

import botocore
import pytest

from aiobotocore.httpsession import (
    AIOHTTPSession,
    _make_socket_options_factory,
)
from aiobotocore.httpxsession import HttpxSession


async def test_cannot_create_client_sessions_outside_context(session):
    s3_client_context = session.create_client(
        's3',
        'us-west-2',
        aws_secret_access_key="xxx",
        aws_access_key_id="xxx",
    )

    async with s3_client_context as s3_client:
        pass

    with pytest.raises(
        botocore.exceptions.HTTPClientError,
        match="'NoneType' object has no attribute 'get'",
    ):
        await s3_client.list_buckets()


async def test_ssl_context_built_off_loop_on_first_request(mocker):
    # Regression for #1469: AIOHTTPSession._build_ssl_context (which calls
    # blocking SSL/file APIs) must run via asyncio.to_thread, not on the loop.
    to_thread = mocker.patch(
        'aiobotocore.httpsession.asyncio.to_thread',
        wraps=__import__('asyncio').to_thread,
    )
    async with AIOHTTPSession() as http:
        await http._get_session(proxy_url=None)
        # First call: SSL build dispatched to a thread.
        to_thread.assert_called_once()
        first_arg = to_thread.call_args.args[0]
        assert first_arg.__name__ == '_build_ssl_context'

        # Second call: cached connector, no additional thread dispatch.
        await http._get_session(proxy_url=None)
        to_thread.assert_called_once()


def test_socket_options_factory_applies_options():
    addr_info = (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('127.0.0.1', 0))
    options = [
        (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1),
        (socket.IPPROTO_TCP, socket.TCP_NODELAY, 1),
    ]
    factory = _make_socket_options_factory(None, options)
    sock = factory(addr_info)
    try:
        # Some kernels return implementation-defined values for boolean opts;
        # just assert truthiness rather than equality with the input.
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
        assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)
    finally:
        sock.close()


def test_socket_options_factory_composes_with_base_factory():
    addr_info = (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('127.0.0.1', 0))
    calls = []

    def base(info):
        calls.append(info)
        return socket.socket(info[0], info[1], info[2])

    factory = _make_socket_options_factory(
        base, [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
    )
    sock = factory(addr_info)
    try:
        assert calls == [addr_info]
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
    finally:
        sock.close()


def test_socket_options_factory_closes_socket_on_setsockopt_failure():
    addr_info = (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('127.0.0.1', 0))
    # An unsupported option level triggers OSError from setsockopt.
    bad_options = [(socket.SOL_SOCKET, -1, 1)]
    factory = _make_socket_options_factory(None, bad_options)
    with pytest.raises(OSError):
        factory(addr_info)


async def test_socket_options_wired_into_connector(mocker):
    tcp_connector = mocker.patch(
        'aiobotocore.httpsession.aiohttp.TCPConnector'
    )
    opts = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
    async with AIOHTTPSession(socket_options=opts) as http:
        await http._get_session(proxy_url=None)
    tcp_connector.assert_called_once()
    kwargs = tcp_connector.call_args.kwargs
    assert 'socket_factory' in kwargs
    assert callable(kwargs['socket_factory'])


async def test_no_socket_factory_when_no_socket_options(mocker):
    tcp_connector = mocker.patch(
        'aiobotocore.httpsession.aiohttp.TCPConnector'
    )
    async with AIOHTTPSession() as http:
        await http._get_session(proxy_url=None)
    tcp_connector.assert_called_once()
    assert 'socket_factory' not in tcp_connector.call_args.kwargs


async def test_httpx_transport_receives_socket_options(mocker):
    transport = mocker.patch(
        'aiobotocore.httpxsession.httpx.AsyncHTTPTransport'
    )
    opts = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
    async with HttpxSession(socket_options=opts):
        pass
    transport.assert_called_once()
    assert transport.call_args.kwargs['socket_options'] == opts


async def test_httpx_no_transport_when_no_socket_options(mocker):
    transport = mocker.patch(
        'aiobotocore.httpxsession.httpx.AsyncHTTPTransport'
    )
    async with HttpxSession():
        pass
    transport.assert_not_called()
