import pytest

EMAIL = "nowy@example.com"
PASSWORD = "tajne-haslo"
INVALID = "Kod nieprawidłowy, wygasł lub został wykorzystany"


@pytest.fixture
def registered(client, outbox):
    response = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return outbox[-1].code


def verify(client, code, email=EMAIL):
    return client.post("/api/auth/verify-email", json={"email": email, "code": code})


def login(client, password=PASSWORD):
    return client.post("/api/auth/login", json={"email": EMAIL, "password": password})


def reset(client, code, password="calkiem-nowe"):
    return client.post("/api/auth/reset-password/verify",
                       json={"email": EMAIL, "code": code, "new_password": password})


def wrong(code):
    return f"{(int(code) + 1) % 1_000_000:06d}"


def age_codes(sql, seconds):
    sql("UPDATE otp_codes SET created_at = created_at - INTERVAL %s SECOND", (seconds,))


def test_registration_flow(client, registered, sql):
    assert login(client).status_code == 403
    assert verify(client, registered).status_code == 200
    assert login(client).status_code == 200
    [row] = sql("SELECT state, is_active, password_hash FROM users")
    assert (row["state"], row["is_active"]) == ("uncreated_account", 1)
    assert PASSWORD not in row["password_hash"]


def test_code_is_not_stored_in_plain_text(registered, sql):
    [row] = sql("SELECT code_hash FROM otp_codes")
    assert registered not in row["code_hash"] and len(row["code_hash"]) == 64


@pytest.mark.parametrize("body", [
    {"email": "to-nie-mail", "password": PASSWORD},
    {"email": EMAIL, "password": "krotkie"},
    {"email": EMAIL, "password": "ż" * 37},  # 74 bajty
    {"email": EMAIL},
])
def test_invalid_registration(client, body, outbox, sql):
    assert client.post("/api/auth/register", json=body).status_code == 422
    assert outbox == [] and sql("SELECT id FROM users") == []


def test_duplicate_registration(client, registered, sql):
    body = {"email": EMAIL.upper(), "password": "inne-haslo-123"}
    assert client.post("/api/auth/register", json=body).status_code == 409
    verify(client, registered)
    assert client.post("/api/auth/register", json=body).status_code == 409
    assert login(client).status_code == 200  # hasło nie zostało nadpisane
    assert len(sql("SELECT id FROM users")) == 1


def test_code_works_once(client, registered):
    assert verify(client, registered).status_code == 200
    assert verify(client, registered).status_code == 400


def test_code_locks_after_five_wrong_attempts(client, registered):
    for _ in range(5):
        response = verify(client, wrong(registered))
        assert (response.status_code, response.json()["detail"]) == (400, INVALID)
    assert verify(client, registered).status_code == 400


def test_four_wrong_attempts_still_allow_the_right_code(client, registered):
    for _ in range(4):
        verify(client, wrong(registered))
    assert verify(client, registered).status_code == 200


def test_expired_code(client, registered, sql):
    sql("UPDATE otp_codes SET expires_at = UTC_TIMESTAMP(3) - INTERVAL 1 SECOND")
    assert verify(client, registered).status_code == 400


def test_code_is_bound_to_purpose_and_user(client, registered, make_user):
    assert reset(client, registered).status_code == 400
    other = make_user(active=False)
    assert verify(client, registered, other.email).status_code == 400


def test_new_code_replaces_old_one(client, registered, outbox, sql):
    age_codes(sql, 61)
    client.post("/api/auth/register/new-otp", json={"email": EMAIL})
    assert len(outbox) == 2
    if outbox[1].code != registered:
        assert verify(client, registered).status_code == 400
    assert verify(client, outbox[1].code).status_code == 200


def test_resend_cooldown_and_hourly_limit(client, registered, outbox, sql):
    resend = lambda: client.post("/api/auth/register/new-otp", json={"email": EMAIL})
    assert resend().status_code == 200 and len(outbox) == 1  # za wcześnie
    for _ in range(6):
        age_codes(sql, 61)
        assert resend().status_code == 200
    assert len(outbox) == 5


def test_send_otp_does_not_reveal_accounts(client, user, make_user, sql, outbox):
    banned = make_user()
    sql("UPDATE users SET is_banned = 1 WHERE id = %s", (banned.id,))
    for path in ("/api/auth/reset-password", "/api/auth/register/new-otp"):
        bodies = {client.post(path, json={"email": email}).text
                  for email in (user.email, banned.email, "nieznany@example.com")}
        assert len(bodies) == 1
    assert [mail.to for mail in outbox] == [user.email]  # tylko reset dla aktywnego konta


def test_password_reset(client, registered, outbox, sql, make_user):
    client.post("/api/auth/reset-password", json={"email": EMAIL})
    code = outbox[-1].code
    assert reset(client, code, "krotkie").status_code == 422  # nie zużywa kodu
    assert reset(client, code).status_code == 200
    assert login(client).status_code == 401
    assert login(client, "calkiem-nowe").status_code == 200  # reset potwierdza też e-mail
    assert reset(client, code).status_code == 400


def test_password_reset_logs_out_everywhere(client, make_user, outbox):
    user, other = make_user(email=EMAIL), make_user()
    client.post("/api/auth/reset-password", json={"email": EMAIL})
    assert reset(client, outbox[-1].code).status_code == 200
    assert user.get("/api/user/me").status_code == 401
    assert other.get("/api/user/me").status_code == 200
