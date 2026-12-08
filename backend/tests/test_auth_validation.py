import os
import secrets
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from app.schemas.user import RegisterIn


class SigningKeyTests(unittest.TestCase):
    def test_missing_or_public_keys_cannot_sign_or_verify_tokens(self):
        invalid = (None, "", "   ", "please-change-me-in-production", "please-change-me-to-a-long-random-string")
        for key in invalid:
            environment = {} if key is None else {"SECRET_KEY": key}
            with self.subTest(key=key), patch.dict(os.environ, environment, clear=True):
                settings = Settings(_env_file=None)
                with patch("app.core.security.get_settings", return_value=settings):
                    with self.assertRaisesRegex(RuntimeError, "SECRET_KEY"):
                        create_access_token(12)
                    with self.assertRaisesRegex(RuntimeError, "SECRET_KEY"):
                        decode_access_token("")

    def test_custom_key_round_trip_and_rotation(self):
        settings = Settings(SECRET_KEY=secrets.token_hex(32), _env_file=None)
        with patch("app.core.security.get_settings", return_value=settings):
            token = create_access_token(12)
            self.assertEqual(decode_access_token(token), 12)
            settings.SECRET_KEY = secrets.token_hex(32)
            self.assertIsNone(decode_access_token(token))


class RegistrationTests(unittest.TestCase):
    def test_multibyte_password_at_bcrypt_limit(self):
        body = RegisterIn(name="测试", email="test@example.com", password="测" * 24)
        self.assertTrue(verify_password(body.password, hash_password(body.password)))

    def test_multibyte_password_over_bcrypt_limit(self):
        with self.assertRaisesRegex(ValidationError, "72 字节"):
            RegisterIn(name="测试", email="test@example.com", password="测" * 24 + "x")


class DatabaseURLTests(unittest.TestCase):
    def test_compose_credentials_are_url_encoded(self):
        with patch.dict(os.environ, {
            "POSTGRES_HOST": "db", "POSTGRES_USER": "interview", "POSTGRES_DB": "interview",
            "POSTGRES_PASSWORD": "a@b%/c", "DATABASE_URL": "",
        }, clear=True):
            url = make_url(Settings(_env_file=None).DATABASE_URL)
        self.assertEqual(url.drivername, "postgresql+asyncpg")
        self.assertEqual((url.host, url.port, url.database), ("db", 5432, "interview"))
        self.assertEqual((url.username, url.password), ("interview", "a@b%/c"))

    def test_explicit_url_takes_precedence(self):
        explicit = "postgresql+asyncpg://owner:a%40b%25%2Fc@other-db:5454/catalog"
        settings = Settings(_env_file=None, DATABASE_URL=explicit, POSTGRES_HOST="db")
        self.assertEqual(settings.DATABASE_URL, explicit)

    def test_default_local_database_uses_no_password(self):
        with patch.dict(os.environ, {}, clear=True):
            url = make_url(Settings(_env_file=None).DATABASE_URL)
        self.assertEqual((url.host, url.database, url.password), ("localhost", "interview", None))
