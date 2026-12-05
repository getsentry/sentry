from datetime import datetime
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

import pytest
import requests
from requests import HTTPError
from rest_framework.exceptions import ValidationError

from sentry.auth.captcha import (
    DATE_TIME_FORMAT,
    POST_PARAMETER_ACTION,
    POST_PARAMETER_TOKEN,
    CaptchaRequestSerializer,
    CaptchaResponseSerializer,
    get_captcha_request_serializer,
    process_captcha,
)

VERIFY_URL = "https://www.google.com/recaptcha/api/siteverify"
SECRET = "recaptcha_secret"
TOKEN = "recaptcha_token"


class CaptchaTests(TestCase):
    @patch("sentry.auth.captcha.requests.post")
    def test_process_captcha(self, mock_post: MagicMock) -> None:
        request_parameters = {
            POST_PARAMETER_TOKEN: TOKEN,
            POST_PARAMETER_ACTION: "signup",
        }

        response_data_dict = {
            "success": True,
            "score": 0.8,
            "action": "signup",
            "challenge_ts": "2021-12-17T10:27:28-08:00",
            "hostname": "sentry.io",
            "error-codes": [],
        }

        captcha_response: CaptchaResponseSerializer = CaptchaResponseSerializer(
            request_action=request_parameters[POST_PARAMETER_ACTION], data=response_data_dict
        )
        assert captcha_response.is_valid() is True
        assert captcha_response.has_matching_actions() is True

        mock_post.return_value = Mock(
            spec=requests.Response, status_code=200, json=Mock(return_value=response_data_dict)
        )

        request_serializer = get_captcha_request_serializer(
            SECRET,
            request_parameters[POST_PARAMETER_TOKEN],
            request_parameters[POST_PARAMETER_ACTION],
            "127.0.0.1",
        )
        response_serializer: CaptchaResponseSerializer = process_captcha(
            request_serializer, verify_url=VERIFY_URL
        )

        mock_post.assert_called_once_with(
            VERIFY_URL,
            data={
                "secret": SECRET,
                "response": TOKEN,
                "remoteip": "127.0.0.1",
            },
        )

        assert response_serializer.passes_score_threshold(0.7) is True
        assert response_serializer.passes_score_threshold(0.8) is False

        validated_data = response_serializer.validated_data
        assert validated_data["success"] == response_data_dict["success"]
        assert validated_data["score"] == response_data_dict["score"]
        assert validated_data["action"] == response_data_dict["action"]
        assert validated_data["hostname"] == response_data_dict["hostname"]

    @patch("sentry.auth.captcha.requests.post")
    def test_process_captcha_actions_mismatch(self, mock_post: MagicMock) -> None:
        request_parameters = {
            POST_PARAMETER_TOKEN: TOKEN,
            POST_PARAMETER_ACTION: "login",
        }

        response_data_dict = {
            "success": True,
            "score": 0.8,
            "action": "signup",
            "challenge_ts": "2021-12-17T10:27:28-08:00",
            "hostname": "sentry.io",
            "error-codes": [],
        }

        recaptcha_response: CaptchaResponseSerializer = CaptchaResponseSerializer(
            request_action=request_parameters[POST_PARAMETER_ACTION],
            data=response_data_dict,
        )
        assert recaptcha_response.is_valid() is True
        assert recaptcha_response.has_matching_actions() is False
        assert recaptcha_response.passes_score_threshold(0.7) is False

        mock_post.return_value = Mock(
            spec=requests.Response, status_code=200, json=Mock(return_value=response_data_dict)
        )

        request_serializer = get_captcha_request_serializer(
            SECRET,
            request_parameters[POST_PARAMETER_TOKEN],
            request_parameters[POST_PARAMETER_ACTION],
            "127.0.0.1",
        )
        response_serializer: CaptchaResponseSerializer = process_captcha(
            request_serializer, verify_url=VERIFY_URL
        )

        mock_post.assert_called_once_with(
            VERIFY_URL,
            data={
                "secret": SECRET,
                "response": TOKEN,
                "remoteip": "127.0.0.1",
            },
        )

        assert response_serializer.has_matching_actions() is False
        assert response_serializer.passes_score_threshold(0.7) is False

        validated_data = response_serializer.validated_data
        assert validated_data["success"] == response_data_dict["success"]
        assert validated_data["score"] == response_data_dict["score"]
        assert validated_data["action"] == response_data_dict["action"]
        assert validated_data["hostname"] == response_data_dict["hostname"]

    @patch("sentry.auth.captcha.requests.post")
    def test_verify_reponse_500(self, mock_post: MagicMock) -> None:
        request_parameters = {
            POST_PARAMETER_TOKEN: TOKEN,
            POST_PARAMETER_ACTION: "signup",
        }

        mock_post.return_value = Mock(
            spec=requests.Response,
            status_code=500,
            raise_for_status=Mock(side_effect=HTTPError("500 Server Error")),
        )

        request_serializer = get_captcha_request_serializer(
            SECRET,
            request_parameters[POST_PARAMETER_TOKEN],
            request_parameters[POST_PARAMETER_ACTION],
            "127.0.0.1",
        )

        with pytest.raises(HTTPError):
            process_captcha(request_serializer, verify_url=VERIFY_URL)

        mock_post.assert_called_once_with(
            VERIFY_URL,
            data={
                "secret": SECRET,
                "response": TOKEN,
                "remoteip": "127.0.0.1",
            },
        )

    @patch("sentry.auth.captcha.requests.post")
    def test_rejects_non_json_verification_response(self, mock_post: MagicMock) -> None:
        response = requests.Response()
        response.status_code = 200
        response._content = b"<html>Service unavailable</html>"
        mock_post.return_value = response
        request_serializer = get_captcha_request_serializer(SECRET, TOKEN, "signup", "127.0.0.1")

        with pytest.raises(ValidationError, match="invalid JSON"):
            process_captcha(request_serializer, verify_url=VERIFY_URL)


class RequestSerializerTests(TestCase):
    def test_valid(self) -> None:
        data = {
            POST_PARAMETER_ACTION: "login",
            POST_PARAMETER_TOKEN: "recaptcha_token",
            "secret": "recaptcha_secret",
            "remoteip": "123.123.123.123",
        }
        recaptcha_request: CaptchaRequestSerializer = CaptchaRequestSerializer(data=data)
        assert recaptcha_request.is_valid() is True
        assert recaptcha_request.validated_data == data

    def test_invalid_types(self) -> None:
        data = {
            POST_PARAMETER_ACTION: 1,
            POST_PARAMETER_TOKEN: "recaptcha_token",
            "secret": "recaptcha_secret",
            "remoteip": True,
        }
        recaptcha_request: CaptchaRequestSerializer = CaptchaRequestSerializer(data=data)
        assert recaptcha_request.is_valid() is False

    def test_invalid_keys(self) -> None:
        data = {
            "action_bad_key": "login",
            "response": "recaptcha_token",
            "secret": "recaptcha_secret",
            "remoteip": "123.123.123.123",
        }
        recaptcha_request: CaptchaRequestSerializer = CaptchaRequestSerializer(data=data)
        assert recaptcha_request.is_valid() is False


class ResponseSerializerTests(TestCase):
    def test_valid(self) -> None:
        data = {
            "success": True,
            "score": 0,
            "action": "sign-up",
            "challenge_ts": datetime.strptime("2021-12-17T10:27:28-08:00", DATE_TIME_FORMAT),
            "hostname": "sentry.io",
            "error-codes": [],
        }
        recaptcha_response: CaptchaResponseSerializer = CaptchaResponseSerializer(data=data)
        assert recaptcha_response.is_valid() is True
        validated_data = recaptcha_response.validated_data
        assert validated_data["success"] == data["success"]
        assert validated_data["score"] == data["score"]
        assert validated_data["action"] == data["action"]
        assert validated_data["hostname"] == data["hostname"]
        challenge_ts = validated_data["challenge_ts"]
        assert isinstance(challenge_ts, datetime)
        expected_challenge_ts = data["challenge_ts"]
        assert isinstance(expected_challenge_ts, datetime)
        assert challenge_ts.utctimetuple() == expected_challenge_ts.utctimetuple()
        assert validated_data["error-codes"] == []

    def test_valid_string(self) -> None:
        data = {
            "success": "true",
            "score": "1.0",
            "action": "sign-up",
            "challenge_ts": "2021-12-17T10:27:28-08:00",
            "hostname": "sentry.io",
            "error-codes": ["hello", "world"],
        }
        recaptcha_response: CaptchaResponseSerializer = CaptchaResponseSerializer(data=data)
        assert recaptcha_response.is_valid() is True
        validated_data = recaptcha_response.validated_data
        assert validated_data["success"] is True
        assert validated_data["score"] == 1
        assert validated_data["action"] == data["action"]
        assert validated_data["hostname"] == data["hostname"]
        assert (
            validated_data["challenge_ts"].utctimetuple()
            == datetime.strptime("2021-12-17T10:27:28-08:00", DATE_TIME_FORMAT).utctimetuple()
        )
        assert validated_data["error-codes"] == ["hello", "world"]

    def test_valid_no_error_codes(self) -> None:
        data = {
            "success": "true",
            "score": "1.0",
            "action": "sign-up",
            "challenge_ts": "2021-12-17T10:27:28-08:00",
            "hostname": "sentry.io",
        }
        recaptcha_response: CaptchaResponseSerializer = CaptchaResponseSerializer(data=data)
        assert recaptcha_response.is_valid() is True
        validated_data = recaptcha_response.validated_data
        assert validated_data["success"] is True
        assert validated_data["score"] == 1
        assert validated_data["action"] == data["action"]
        assert validated_data["hostname"] == data["hostname"]
        assert (
            validated_data["challenge_ts"].utctimetuple()
            == datetime.strptime("2021-12-17T10:27:28-08:00", DATE_TIME_FORMAT).utctimetuple()
        )
        assert "error-codes" not in validated_data

    def test_invalid_types(self) -> None:
        data = {
            "is_success": "true",
            "scores": "1.0",
            "action": "sign-up",
            "challenge_ts": "2021-12-17T10:27:28-08:00",
            "hostname": "sentry.io",
        }
        recaptcha_response: CaptchaResponseSerializer = CaptchaResponseSerializer(data=data)
        assert recaptcha_response.is_valid() is False

    def test_invalid_keys(self) -> None:
        data = {
            "success": 1,
            "score": "one",
            "action": True,
            "challenge_ts": "2021-12-17T10:27:28-08:00",
            "hostname": "sentry.io",
            "error_codes": ["hello", "world"],
        }
        recaptcha_response: CaptchaResponseSerializer = CaptchaResponseSerializer(data=data)
        assert recaptcha_response.is_valid() is False

    def test_success_false(self) -> None:
        data = {
            "success": False,
            "error-codes": ["missing-input-secret", "invalid-input-response"],
        }
        recaptcha_response: CaptchaResponseSerializer = CaptchaResponseSerializer(
            request_action="signup", data=data
        )
        assert recaptcha_response.is_valid() is True
        assert recaptcha_response.has_matching_actions() is False
        assert recaptcha_response.passes_score_threshold(0.7) is False
