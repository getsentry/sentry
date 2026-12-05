from typing import Any

import requests
from rest_framework import serializers

DATE_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S%z"
POST_PARAMETER_ACTION = "captcha_action"
POST_PARAMETER_TOKEN = "captcha_token"


class CaptchaRequestSerializer(serializers.Serializer):
    captcha_action = serializers.CharField()
    captcha_token = serializers.CharField()
    secret = serializers.CharField()
    remoteip = serializers.CharField()


class CaptchaResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    score = serializers.FloatField(min_value=0.0, max_value=1.0, required=False)
    action = serializers.CharField(required=False)
    challenge_ts = serializers.DateTimeField(input_formats=[DATE_TIME_FORMAT], required=False)
    hostname = serializers.CharField(required=False)
    # error-codes field added in __init__ method below because of hyphen in keyword

    def __init__(self, request_action: str | None = None, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.request_action = request_action
        # add error-codes field (with hyphen instead of underscore)
        self.fields.update(
            {"error-codes": serializers.ListField(child=serializers.CharField(), required=False)}
        )

    def has_matching_actions(self) -> bool:
        return (
            self.request_action is not None
            and self.validated_data.get("action") == self.request_action
        )

    def passes_score_threshold(self, threshold: float) -> bool:
        if not self.validated_data["success"]:
            return False

        score = self.validated_data.get("score")
        if score is None:
            raise ValueError("reCAPTCHA verification succeeded without a score")

        return score > threshold and self.has_matching_actions()


def process_captcha(
    request_serializer: CaptchaRequestSerializer, *, verify_url: str
) -> CaptchaResponseSerializer:
    request_validated_data = request_serializer.validated_data
    response: requests.Response = requests.post(
        verify_url,
        data={
            "secret": request_validated_data["secret"],
            "response": request_validated_data["captcha_token"],
            "remoteip": request_validated_data["remoteip"],
        },
    )

    if response.status_code != 200:
        response.raise_for_status()

    try:
        response_data = response.json()
    except requests.exceptions.JSONDecodeError as error:
        raise serializers.ValidationError("reCAPTCHA returned an invalid JSON response.") from error

    response_serializer: CaptchaResponseSerializer = CaptchaResponseSerializer(
        request_validated_data["captcha_action"],
        data=response_data,
    )
    response_serializer.is_valid(raise_exception=True)
    return response_serializer


def get_captcha_request_serializer(
    secret: object, captcha_token: object, captcha_action: object, remoteip: object
) -> CaptchaRequestSerializer:
    request_serializer: CaptchaRequestSerializer = CaptchaRequestSerializer(
        data={
            "secret": secret,
            "captcha_token": captcha_token,
            "captcha_action": captcha_action,
            "remoteip": remoteip,
        }
    )
    request_serializer.is_valid(raise_exception=True)
    return request_serializer
