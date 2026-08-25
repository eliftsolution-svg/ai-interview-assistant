"""Unit tests for Grok subscription discovery, token parsing, and login args."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import subscription_auth as sa


class GrokAuthParsingTests(unittest.TestCase):
    def test_first_token_from_auth_xai_oidc_entry(self):
        auth = {
            "https://auth.x.ai::grok-cli-client": {
                "key": "a" * 40,
                "refresh_token": "r" * 40,
                "expires_at": "2099-01-01T00:00:00Z",
            }
        }
        self.assertEqual(sa._first_token_string(auth), "a" * 40)
        entry = sa._best_grok_entry(auth)
        self.assertIsNotNone(entry)
        self.assertEqual(sa._grok_client_id(entry[0], entry[1]), "grok-cli-client")

    def test_prefers_session_over_api_key_scope(self):
        auth = {
            "xai::api_key": {"key": "xai-" + ("b" * 36)},
            "https://auth.x.ai::abc": {
                "key": "sess_" + ("c" * 36),
                "refresh_token": "r" * 40,
            },
        }
        token = sa._first_token_string(auth)
        self.assertTrue(token.startswith("sess_"))

    def test_legacy_accounts_xai_sign_in_key(self):
        auth = {
            "https://accounts.x.ai/sign-in": {
                "key": "legacy_" + ("d" * 36),
            }
        }
        self.assertTrue(sa._first_token_string(auth).startswith("legacy_"))

    def test_empty_auth_not_linked(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(sa, "HOME", tmp), mock.patch.object(
                sa, "SUBSCRIPTIONS_FILE", os.path.join(tmp, "subscriptions.json")
            ), mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("XAI_API_KEY", None)
                os.environ.pop("GROK_API_KEY", None)
                status = sa.get_provider_status("grok")
                self.assertFalse(status.linked)

    def test_linked_when_auth_json_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            grok_dir = os.path.join(tmp, ".grok")
            os.makedirs(grok_dir)
            auth_path = os.path.join(grok_dir, "auth.json")
            with open(auth_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "https://auth.x.ai::client123": {
                            "key": "tok_" + ("e" * 40),
                            "refresh_token": "ref_" + ("f" * 40),
                            "expires_at": "2099-06-01T00:00:00Z",
                        }
                    },
                    f,
                )
            with mock.patch.object(sa, "HOME", tmp), mock.patch.object(
                sa, "SUBSCRIPTIONS_FILE", os.path.join(tmp, "subscriptions.json")
            ), mock.patch.dict(os.environ, {"GROK_HOME": grok_dir}, clear=False):
                os.environ.pop("XAI_API_KEY", None)
                os.environ.pop("GROK_API_KEY", None)
                status = sa.get_provider_status("grok")
                self.assertTrue(status.linked)
                token = sa.get_grok_access_token(refresh=False)
                self.assertTrue(token.startswith("tok_"))


class GrokCliDiscoveryTests(unittest.TestCase):
    def test_which_finds_grok_under_grok_home_bin(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = os.path.join(tmp, "bin")
            os.makedirs(bin_dir)
            grok_path = os.path.join(bin_dir, "grok")
            with open(grok_path, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n")
            os.chmod(grok_path, 0o755)
            with mock.patch.object(sa, "HOME", tmp), mock.patch.dict(
                os.environ, {"GROK_HOME": tmp, "PATH": ""}, clear=False
            ), mock.patch("shutil.which", return_value=None):
                found = sa._which("grok")
                self.assertEqual(found, grok_path)

    def test_login_args_use_full_cli_path_and_oauth(self):
        args = sa._login_args("grok", cli_path=r"C:\Users\me\.grok\bin\grok.exe")
        self.assertEqual(args[0], r"C:\Users\me\.grok\bin\grok.exe")
        self.assertEqual(args[1:], ["login", "--oauth"])

    def test_start_link_flow_launches_resolved_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "grok")
            with open(fake, "w", encoding="utf-8") as f:
                f.write("x")
            pops = []

            def _fake_popen(args, **kwargs):
                pops.append((args, kwargs))
                return mock.Mock()

            with mock.patch.object(sa, "_which", return_value=fake), mock.patch(
                "subprocess.Popen", side_effect=_fake_popen
            ), mock.patch("webbrowser.open") as wb:
                msg = sa.start_link_flow("grok")
                self.assertIn("Finish signing in", msg)
                self.assertEqual(len(pops), 1)
                self.assertEqual(pops[0][0][0], fake)
                self.assertEqual(pops[0][0][1:], ["login", "--oauth"])
                wb.assert_not_called()


class GrokRefreshTests(unittest.TestCase):
    def test_refresh_updates_auth_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            grok_dir = os.path.join(tmp, ".grok")
            os.makedirs(grok_dir)
            auth_path = os.path.join(grok_dir, "auth.json")
            entry_key = "https://auth.x.ai::client123"
            with open(auth_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        entry_key: {
                            "key": "old_" + ("a" * 40),
                            "refresh_token": "ref_" + ("b" * 40),
                            "expires_at": "2000-01-01T00:00:00Z",
                        }
                    },
                    f,
                )

            class FakeResp:
                status_code = 200

                def json(self):
                    return {
                        "access_token": "new_" + ("c" * 40),
                        "refresh_token": "ref2_" + ("d" * 40),
                        "expires_in": 3600,
                    }

            with mock.patch.object(sa, "HOME", tmp), mock.patch.object(
                sa, "SUBSCRIPTIONS_FILE", os.path.join(tmp, "subscriptions.json")
            ), mock.patch.dict(os.environ, {"GROK_HOME": grok_dir}, clear=False), mock.patch(
                "requests.post", return_value=FakeResp()
            ):
                os.environ.pop("XAI_API_KEY", None)
                os.environ.pop("GROK_API_KEY", None)
                token = sa.refresh_grok_token(force=True)
                self.assertTrue(token.startswith("new_"))
                with open(auth_path, encoding="utf-8") as fh:
                    saved = json.load(fh)
                self.assertTrue(saved[entry_key]["key"].startswith("new_"))


class GrokHeadersTests(unittest.TestCase):
    def test_cli_headers_include_token_auth(self):
        h = sa.grok_cli_headers("grok-4.6")
        self.assertEqual(h["X-XAI-Token-Auth"], "xai-grok-cli")
        self.assertEqual(h["x-grok-model-override"], "grok-4.6")
        self.assertIn("x-grok-client-identifier", h)

    def test_base_url_for_session_vs_api_key(self):
        self.assertEqual(sa.grok_chat_base_url("sess_abc"), sa.GROK_CHAT_BASE)
        self.assertEqual(sa.grok_chat_base_url("xai-abcdef"), sa.GROK_API_BASE)


if __name__ == "__main__":
    unittest.main()
