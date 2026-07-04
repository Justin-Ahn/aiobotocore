from __future__ import annotations

import asyncio
import ssl
from concurrent.futures import CancelledError
from typing import TYPE_CHECKING, Any

import botocore
from botocore.awsrequest import AWSPreparedRequest
from botocore.httpsession import (
    MAX_POOL_CONNECTIONS,
    ConnectTimeoutError,
    EndpointConnectionError,
    HTTPClientError,
    ReadTimeoutError,
    create_urllib3_context,
    get_cert_path,
    logger,
)

import aiobotocore.awsrequest
from aiobotocore._endpoint_helpers import _text

from ._constants import DEFAULT_KEEPALIVE_TIMEOUT

try:
    import asks
except ImportError:
    asks = None

if TYPE_CHECKING:
    from ssl import SSLContext


class AsksSession:
    """Experimental `asks`-backed HTTP session.

    Same 8-arg constructor signature as AIOHTTPSession/HttpxSession so
    ``AioConfig.http_session_cls=AsksSession`` is a drop-in swap. asks
    doesn't expose the full range of connection knobs the other backends
    support; unsupported features raise ``NotImplementedError`` at
    construction (matching the HttpxSession pattern for proxies).
    """

    def __init__(
        self,
        verify: bool = True,
        proxies: dict[str, str] | None = None,
        timeout: float | list[float] | tuple[float, float] | None = None,
        max_pool_connections: int = MAX_POOL_CONNECTIONS,
        socket_options: list[Any] | None = None,
        client_cert: str | tuple[str, str] | None = None,
        proxies_config: dict[str, str] | None = None,
        connector_args: dict[str, Any] | None = None,
    ):
        if asks is None:  # pragma: no cover
            raise RuntimeError(
                "Using AsksSession requires asks to be installed"
            )
        if proxies or proxies_config:
            raise NotImplementedError(
                "Proxy support not implemented with asks as backend."
            )
        if socket_options:
            raise NotImplementedError(
                "asks does not expose the underlying socket."
            )

        self._connector_args: dict[str, Any] = connector_args or {
            'keepalive_timeout': DEFAULT_KEEPALIVE_TIMEOUT
        }
        for unsupported in (
            'use_dns_cache',
            'force_close',
            'resolver',
            'socket_factory',
        ):
            if unsupported in self._connector_args:
                raise NotImplementedError(
                    f"{unsupported!r} is not supported with asks as backend."
                )

        self._session: asks.Session | None = None

        if isinstance(timeout, (list, tuple)):
            self._conn_timeout, self._read_timeout = timeout
        else:
            self._conn_timeout = self._read_timeout = timeout

        self._cert_file = None
        self._key_file = None
        if isinstance(client_cert, str):
            self._cert_file = client_cert
        elif isinstance(client_cert, tuple):
            self._cert_file, self._key_file = client_cert
        elif client_cert is not None:
            raise TypeError(f'{client_cert} must be str or tuple[str,str]')

        self._max_pool_connections = max_pool_connections
        self._verify: bool | str | SSLContext = verify
        if verify and 'ssl_context' in self._connector_args:
            self._verify = self._connector_args['ssl_context']

    def _build_ssl_context(self) -> SSLContext:
        ssl_context = create_urllib3_context()
        if self._cert_file:
            ssl_context.load_cert_chain(self._cert_file, self._key_file)
        ca_certs = get_cert_path(self._verify)
        if ca_certs:
            ssl_context.load_verify_locations(ca_certs, None, None)
        return ssl_context

    async def __aenter__(self):
        assert not self._session

        if self._verify is True or isinstance(self._verify, str):
            self._verify = await asyncio.to_thread(self._build_ssl_context)

        self._session = asks.Session(
            connections=self._max_pool_connections,
            ssl_context=self._verify if self._verify else None,
        )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        # asks.Session has no explicit close; drop the reference.
        self._session = None

    async def close(self) -> None:
        await self.__aexit__(None, None, None)

    async def send(
        self, request: AWSPreparedRequest
    ) -> aiobotocore.awsrequest.AioAWSResponse:
        assert self._session is not None
        try:
            headers = {
                k: _text(v, encoding='utf-8')
                for k, v in request.headers.items()
            }
            # https://github.com/boto/botocore/issues/1255
            headers['Accept-Encoding'] = 'identity'

            response = await self._session.request(
                method=request.method,
                url=request.url,
                headers=headers,
                data=request.body,
                timeout=self._read_timeout,
            )

            response_headers = botocore.compat.HTTPHeaders.from_pairs(
                response.headers.items()
            )
            http_response = aiobotocore.awsrequest.AioAWSResponse(
                str(response.url),
                response.status_code,
                response_headers,
                response,
            )
            if not request.stream_output:
                await http_response.content
            return http_response

        except asks.errors.ConnectivityError as e:
            raise EndpointConnectionError(endpoint_url=request.url, error=e)
        except asks.errors.RequestTimeout as e:
            raise ReadTimeoutError(endpoint_url=request.url, error=e)
        except asks.errors.BadHttpResponse as e:
            raise ConnectTimeoutError(endpoint_url=request.url, error=e)
        except ssl.SSLError:
            raise botocore.exceptions.SSLError
        except NotImplementedError:
            raise
        except CancelledError:
            raise
        except Exception as e:
            logger.debug(
                "Exception received when sending asks HTTP request",
                exc_info=True,
            )
            raise HTTPClientError(error=e)
