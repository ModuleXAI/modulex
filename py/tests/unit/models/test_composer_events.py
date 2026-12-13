"""Tests for composer event schemas (Phase 0 wire contract)."""
import pytest
from pydantic import ValidationError

from app.models.composer_events import (
    SingleChoiceRequest,
    MultiChoiceRequest,
    YesNoRequest,
    FreeTextRequest,
    CredentialRequest,
    ChoiceOption,
    CredentialAuthOption,
    SingleChoiceResponse,
    MultiChoiceResponse,
    YesNoResponse,
    FreeTextResponse,
    CredentialAddedResponse,
    CredentialFailedResponse,
    SkippedResponse,
    ComposerUserInputRequestEvent,
    ComposerResumeRequest,
    parse_user_input_request,
    parse_user_input_response,
)


class TestSingleChoiceRequest:
    def test_minimal_valid(self):
        req = SingleChoiceRequest(
            request_id="req-1",
            message="Pick one",
            options=[ChoiceOption(value="a", label="A")],
        )
        assert req.kind == "single_choice"
        assert req.required is True
        assert req.allow_free_text is False

    def test_kind_is_literal(self):
        with pytest.raises(ValidationError):
            SingleChoiceRequest(
                request_id="x",
                message="m",
                options=[ChoiceOption(value="a", label="A")],
                kind="multi_choice",  # type: ignore
            )

    def test_requires_at_least_one_option(self):
        with pytest.raises(ValidationError):
            SingleChoiceRequest(request_id="x", message="m", options=[])


class TestMultiChoiceRequest:
    def test_min_max_selections_optional(self):
        req = MultiChoiceRequest(
            request_id="r",
            message="m",
            options=[ChoiceOption(value="a", label="A"), ChoiceOption(value="b", label="B")],
        )
        assert req.min_selections == 0
        assert req.max_selections is None


class TestYesNoRequest:
    def test_default_labels(self):
        """Phase 1a Task 1.2: defaults are English ("Yes"/"No"); the FE
        handles per-user localization of rendered button text."""
        req = YesNoRequest(request_id="r", message="m")
        assert req.yes_label == "Yes"
        assert req.no_label == "No"


class TestFreeTextRequest:
    def test_multiline_default_false(self):
        req = FreeTextRequest(request_id="r", message="m")
        assert req.multiline is False
        assert req.min_length == 0


class TestCredentialRequest:
    def test_requires_auth_options(self):
        with pytest.raises(ValidationError):
            CredentialRequest(
                request_id="r",
                message="m",
                integration_name="slack",
                integration_display_name="Slack",
                auth_options=[],
            )

    def test_oauth_option(self):
        req = CredentialRequest(
            request_id="r",
            message="m",
            integration_name="slack",
            integration_display_name="Slack",
            auth_options=[
                CredentialAuthOption(
                    auth_type="oauth2",
                    display_name="Connect with Slack",
                    oauth_initiate_endpoint="/credentials/oauth2/initiate",
                )
            ],
        )
        assert req.auth_options[0].auth_type == "oauth2"


class TestEventEnvelope:
    def test_envelope_carries_single_choice(self):
        inner = SingleChoiceRequest(
            request_id="r",
            message="m",
            options=[ChoiceOption(value="a", label="A")],
        )
        env = ComposerUserInputRequestEvent(data=inner)
        assert env.type == "user_input_request"
        serialized = env.model_dump()
        assert serialized["data"]["kind"] == "single_choice"


class TestResponses:
    def test_single_choice_response(self):
        r = SingleChoiceResponse(selected_value="a")
        assert r.kind == "single_choice"

    def test_credential_failed_required_fields(self):
        with pytest.raises(ValidationError):
            CredentialFailedResponse(
                integration_name="slack",
                auth_type="oauth2",
                # missing error_code and error_message
            )

    def test_credential_failed_full(self):
        r = CredentialFailedResponse(
            integration_name="slack",
            auth_type="oauth2",
            error_code="oauth_denied",
            error_message="User denied",
        )
        assert r.retryable is True

    def test_skipped_minimal(self):
        r = SkippedResponse()
        assert r.kind == "skipped"
        assert r.reason is None


class TestDiscriminatedUnionParsing:
    def test_parse_request_picks_correct_type(self):
        payload = {
            "kind": "yes_no",
            "request_id": "r",
            "message": "ok?",
        }
        parsed = parse_user_input_request(payload)
        assert isinstance(parsed, YesNoRequest)

    def test_parse_request_unknown_kind_raises(self):
        with pytest.raises(ValidationError):
            parse_user_input_request({"kind": "telepathy", "request_id": "r", "message": "m"})

    def test_parse_response_picks_correct_type(self):
        payload = {"kind": "yes_no", "answer": True}
        parsed = parse_user_input_response(payload)
        assert isinstance(parsed, YesNoResponse)
        assert parsed.answer is True


class TestResumeRequest:
    def test_resume_request_validates_inner_response(self):
        req = ComposerResumeRequest(
            request_id="r",
            response={"kind": "yes_no", "answer": True},  # type: ignore
        )
        assert isinstance(req.response, YesNoResponse)
        # llm field is optional (default None) so this case is valid
        assert req.llm is None

    def test_resume_request_with_llm_dict(self):
        req = ComposerResumeRequest(
            request_id="r",
            response={"kind": "yes_no", "answer": True},  # type: ignore
            llm={
                "integration_name": "anthropic",
                "provider_id": "anthropic",
                "model_id": "claude-sonnet-4-5",
            },
        )
        assert req.llm is not None
        assert req.llm["integration_name"] == "anthropic"
