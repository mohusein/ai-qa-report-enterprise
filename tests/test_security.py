from security import (
    create_password_hash, create_session_token, mask_phone,
    verify_password, verify_session_token,
)


def test_password_hash_round_trip():
    encoded = create_password_hash("strong password")
    assert verify_password("strong password", encoded)
    assert not verify_password("wrong", encoded)


def test_phone_masking():
    assert mask_phone("5551234567") == "***-***-4567"


def test_signed_session_round_trip():
    token = create_session_token("admin", "test-secret", 60)
    assert verify_session_token(token, "test-secret") == "admin"
    assert verify_session_token(token, "wrong-secret") is None
    assert verify_session_token(token, "") is None
