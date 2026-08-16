import httpx

from app.inference import InferenceError
from app.pipeline import _is_transient_inference_error


def test_connection_and_gateway_failures_are_retryable() -> None:
    request = httpx.Request("POST", "http://127.0.0.1:8001/v1/classify")
    assert _is_transient_inference_error(httpx.ConnectError("offline", request=request))
    assert _is_transient_inference_error(httpx.ReadTimeout("slow", request=request))
    assert _is_transient_inference_error(InferenceError("Classifier API returned HTTP 503"))


def test_schema_errors_are_not_retried_as_connections() -> None:
    assert not _is_transient_inference_error(InferenceError("Classifier returned 16 probabilities; expected 17"))
