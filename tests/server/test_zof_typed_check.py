"""A typed revision gets directions to recorded verification, never advice."""

import pytest

from zof_neutral.server.zof_speaker import typed_check_notice

SHA = "c16fda4566e0573085302756564145045d842924"


@pytest.mark.parametrize(
    "text",
    [
        f"@zof verify this {SHA}",
        "@Zof, check ed1bba8",
        "@zof please retest 17e7659 now",
        f"verify this {SHA} @zof",
    ],
)
def test_typed_revision_without_verifier_says_it_is_not_set_up(text, monkeypatch):
    monkeypatch.delenv("ZOF_VERIFICATION_URL", raising=False)
    notice = typed_check_notice(text)
    assert notice is not None and notice.startswith("Commit verification isn't set up")


def test_typed_revision_with_verifier_points_to_the_posted_link(monkeypatch):
    monkeypatch.setenv("ZOF_VERIFICATION_URL", "https://verify.example.test")
    monkeypatch.setenv("ZOF_VERIFICATION_TOKEN", "fixture-token")
    assert typed_check_notice(f"@zof verify this {SHA}", "acme/payments") == (
        "Zof verifies a posted commit, not a typed ID. Post the full commit link from "
        "github.com/acme/payments, choose Reply on that message and send @Zof, check this."
    )
    # A room with no bound repository still gets the posted-link direction, not advice.
    assert typed_check_notice(f"verify this {SHA} @zof") == (
        "Zof verifies a posted commit, not a typed ID. Post the full commit link, "
        "choose Reply on that message and send @Zof, check this."
    )


@pytest.mark.parametrize(
    "text",
    [
        "@zof check whether retries are safe",
        "@zof how would you verify a lost bank reply?",
        "@zof check the defaced banner",
        "@zof what changed in 1a2b3c4?",
    ],
)
def test_questions_keep_the_advice_path(text):
    assert typed_check_notice(text) is None
