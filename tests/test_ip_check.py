import pytest
import requests

from torproxy.ip_check import ProxyCheckError, ProxyCheckTimeout, fetch_exit_ip


class FakeResponse:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error

    def raise_for_status(self):
        if self.error:
            raise self.error

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, response=None):
        self.response = response or FakeResponse({"ip": "198.51.100.8"})
        self.trust_env = True
        self.calls = []

    def get(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.response

    def close(self):
        pass


def test_requires_an_explicit_proxy_before_network_access():
    called = []
    with pytest.raises(ProxyCheckError, match="direct requests are disabled"):
        fetch_exit_ip("", session_factory=lambda: called.append(True))
    assert not called


def test_uses_explicit_proxy_for_http_and_https_without_redirect_fallback():
    session = FakeSession()
    address = fetch_exit_ip("http://127.0.0.1:8888", session_factory=lambda: session)
    assert address == "198.51.100.8"
    assert session.trust_env is False
    _, kwargs = session.calls[0]
    assert kwargs["proxies"] == {"http": "http://127.0.0.1:8888", "https": "http://127.0.0.1:8888"}
    assert kwargs["allow_redirects"] is False


def test_invalid_ip_response_is_not_reported_as_verified():
    session = FakeSession(FakeResponse({"ip": "not-an-ip"}))
    with pytest.raises(ProxyCheckError, match="invalid IP"):
        fetch_exit_ip("http://127.0.0.1:8888", session_factory=lambda: session)


def test_proxy_timeout_retries_once_only_through_the_same_explicit_proxy():
    session = FakeSession(FakeResponse(error=requests.ReadTimeout("timeout")))
    with pytest.raises(ProxyCheckTimeout, match="timed out after 2 attempts"):
        fetch_exit_ip("http://127.0.0.1:8888", session_factory=lambda: session)

    assert len(session.calls) == 2
    for _args, kwargs in session.calls:
        assert kwargs["proxies"] == {
            "http": "http://127.0.0.1:8888",
            "https": "http://127.0.0.1:8888",
        }
        assert kwargs["allow_redirects"] is False
    assert session.trust_env is False


def test_transient_proxy_timeout_recovers_on_the_second_attempt():
    class SequenceSession(FakeSession):
        def __init__(self):
            super().__init__()
            self.responses = [
                requests.ReadTimeout("first request timed out"),
                FakeResponse({"ip": "198.51.100.9"}),
            ]

        def get(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

    session = SequenceSession()
    assert fetch_exit_ip(
        "http://127.0.0.1:8888", session_factory=lambda: session
    ) == "198.51.100.9"
    assert len(session.calls) == 2


def test_worker_reports_expected_proxy_timeout_without_unexpected_traceback(caplog):
    from ui_.worker.worker import Worker

    def fail_with_timeout():
        raise ProxyCheckTimeout("The proxied IP-check request timed out after 2 attempts.")

    worker = Worker(fail_with_timeout)
    errors = []
    worker.signals.error.connect(errors.append)

    with caplog.at_level("WARNING"):
        worker.run()

    assert errors == [
        "ProxyCheckTimeout: The proxied IP-check request timed out after 2 attempts."
    ]
    assert "Background proxy verification failed" in caplog.text
    assert "Traceback" not in caplog.text
