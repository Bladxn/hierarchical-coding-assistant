import pytest

from swarm.providers.retry import call_with_retries


class TransientError(Exception):
    pass


class StatusError(Exception):
    def __init__(self, status_code: int):
        super().__init__(f"status {status_code}")
        self.status_code = status_code


def make_flaky(failures: list[Exception], value: str = "ok"):
    attempts = []

    def fn():
        attempts.append(1)
        if failures:
            raise failures.pop(0)
        return value

    return fn, attempts


def test_succeeds_after_transient_failures():
    fn, attempts = make_flaky([TransientError(), TransientError()])
    sleeps: list[float] = []
    result = call_with_retries(
        fn, retryable=(TransientError,), sleep=sleeps.append, rng=lambda: 1.0
    )
    assert result == "ok"
    assert len(attempts) == 3
    # full backoff with rng pinned to 1.0: base * 2**attempt
    assert sleeps == [1.0, 2.0]


def test_status_code_fallback_is_retryable():
    fn, attempts = make_flaky([StatusError(429), StatusError(529)])
    result = call_with_retries(fn, sleep=lambda _: None, rng=lambda: 0.5)
    assert result == "ok"
    assert len(attempts) == 3


def test_non_retryable_raises_immediately():
    fn, attempts = make_flaky([ValueError("bad schema")])
    with pytest.raises(ValueError):
        call_with_retries(fn, retryable=(TransientError,), sleep=lambda _: None)
    assert len(attempts) == 1


def test_non_retryable_status_raises_immediately():
    fn, attempts = make_flaky([StatusError(401)])
    with pytest.raises(StatusError):
        call_with_retries(fn, sleep=lambda _: None)
    assert len(attempts) == 1


def test_exhaustion_raises_last_error():
    fn, attempts = make_flaky([TransientError("a"), TransientError("b"), TransientError("c")])
    with pytest.raises(TransientError, match="c"):
        call_with_retries(
            fn, retryable=(TransientError,), max_attempts=3, sleep=lambda _: None
        )
    assert len(attempts) == 3


def test_delay_is_capped():
    fn, _ = make_flaky([TransientError()] * 5)
    sleeps: list[float] = []
    with pytest.raises(TransientError):
        call_with_retries(
            fn,
            retryable=(TransientError,),
            max_attempts=6,
            base_delay=10.0,
            max_delay=15.0,
            sleep=sleeps.append,
            rng=lambda: 1.0,
        )
    assert max(sleeps) == 15.0


def test_zero_attempts_rejected():
    with pytest.raises(ValueError):
        call_with_retries(lambda: 1, max_attempts=0)
