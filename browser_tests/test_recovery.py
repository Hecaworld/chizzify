"""Isolated Chizzify Recovery Center browser tests."""

import ast
import json
import re
import unittest

from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect


ROOT = Path(__file__).resolve().parents[1]

VIDEO = "simulated-recovery.mp4"
OTHER_VIDEO = "another-video.mp4"
DESTINATION = "instagram:123456789"
CONTAINER = "182123456789"
MEDIA = "179123456789"
APPROVAL = "a" * 64


def render_dashboard():
    source = (ROOT / "src/setup_keys.py").read_text()
    tree = ast.parse(source)

    html = next(
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(
            isinstance(t, ast.Name) and t.id == "PAGE"
            for t in node.targets
        )
    )

    values = {
        "__SETUP_TOKEN__": "isolated-test-token",
        "__ENV_PATH__": "/isolated/chizzify.env",
        "__SCOPES__": [],
        "__TAB_KEYS__": {
            name: []
            for name in re.findall(
                r'data-tab="([^"]+)"', html
            )
        },
        "__INSTALLER_URL__":
            "http://chizzify.test/installer"
    }

    for key, value in values.items():
        html = html.replace(key, json.dumps(value))

    assert not re.findall(
        r"__[A-Z][A-Z0-9_]*__", html
    )

    return html


class RecoveryBrowserTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            executable_path="/usr/bin/google-chrome",
            headless=True
        )
        cls.html = render_dashboard()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.calls = []
        self.errors = []
        self.published = False
        self.reconciled = False
        self.verification_failure = False
        self.fail_endpoint = None
        self.abort_endpoint = None

        self.context = self.browser.new_context(
            viewport={"width": 1440, "height": 1000},
            color_scheme="dark",
            service_workers="block"
        )

        self.addCleanup(self.context.close)

        self.context.route("**/*", self.intercept)

        self.page = self.context.new_page()

        self.page.on(
            "pageerror",
            lambda error: self.errors.append(str(error))
        )

        self.page.goto("http://chizzify.test/")
        self.page.locator("#tab-recovery").click()

        self.page.locator(
            "#recovery-video"
        ).select_option(VIDEO)

        self.page.locator(
            "#recovery-destination"
        ).select_option(DESTINATION)

    def intercept(self, route):
        parsed = urlsplit(route.request.url)
        path = parsed.path

        if parsed.netloc != "chizzify.test":
            route.abort()
            return

        if path == "/":
            route.fulfill(
                status=200,
                content_type="text/html",
                body=self.html
            )
            return

        body = route.request.post_data_json \
            if route.request.post_data else {}

        self.calls.append((path, body))

        if path == self.abort_endpoint:
            route.abort("failed")
            return

        if path == self.fail_endpoint:
            route.fulfill(
                status=503,
                content_type="application/json",
                body=json.dumps({
                    "ok": False,
                    "detail": "Simulated service unavailable.",
                    "automatic_retry": False,
                    "publication_requested": False
                })
            )
            return

        response = {
            "ok": True,
            "active": "",
            "profiles": [],
            "values": {},
            "info": {},
            "keys": {},
            "automatic_retry": False,
            "publication_requested": False
        }

        if path == "/api/recovery/options":
            response.update({
                "profile": "simulated-profile",
                "videos": [
                    {
                        "name": name,
                        "size": 5000000,
                        "modified": 0
                    }
                    for name in (VIDEO, OTHER_VIDEO)
                ],
                "destinations": [{
                    "id": DESTINATION,
                    "platform": "instagram",
                    "name": "Simulated Instagram",
                    "enabled": True
                }]
            })

        elif path == "/api/recovery/inspect":
            response.update({
                "destination": DESTINATION,
                "platform": "instagram",
                "publication_successful": self.reconciled,
                "detail": "Simulated recoverable attempt.",
                "recovery": {
                    "action": (
                        "completed"
                        if self.reconciled
                        else (
                            "verify_media"
                            if self.published
                            else "inspect_container"
                        )
                    ),
                    "container_id": CONTAINER,
                    "message": "Recovery available.",
                    "automatic_retry": False
                }
            })

        elif path == "/api/recovery/preview":
            response.update({
                "action": "review_publish",
                "destination": DESTINATION,
                "container_id": CONTAINER,
                "status_code": "FINISHED",
                "approval_id": APPROVAL,
                "detail": "Container verified."
            })

        elif path == "/api/recovery/publish":
            if (
                body.get("confirm") != "PUBLISH"
                or body.get("approval_id") != APPROVAL
                or body.get("video") != VIDEO
                or body.get("destination") != DESTINATION
            ):
                response.update({
                    "ok": False,
                    "detail": "Invalid simulated approval."
                })
            else:
                self.published = True

                response.update({
                    "changed": True,
                    "publication_requested": True,
                    "action": "verify_media",
                    "media_id": MEDIA,
                    "detail": "Simulated publication accepted."
                })

        elif path == "/api/recovery/reconcile-preview":
            if self.verification_failure or not self.published:
                response.update({
                    "ok": False,
                    "detail": "Simulated media verification failed."
                })
            else:
                response.update({
                    "action": "review_reconciliation",
                    "approval_id": "b" * 64,
                    "destination": DESTINATION,
                    "container_id": CONTAINER,
                    "media_id": MEDIA,
                    "remote_verified": True,
                    "permalink":
                        "https://www.instagram.com/reel/Test123/",
                    "detail": "Simulated media verified."
                })

        elif path == "/api/recovery/reconcile":
            if (
                body.get("confirm") != "RECONCILE"
                or body.get("approval_id") != "b" * 64
                or body.get("video") != VIDEO
                or body.get("destination") != DESTINATION
                or not self.published
                or self.verification_failure
                or self.reconciled
            ):
                response.update({
                    "ok": False,
                    "detail": "Simulated reconciliation rejected."
                })
            else:
                self.reconciled = True

                response.update({
                    "changed": True,
                    "action": "completed",
                    "remote_verified": True,
                    "media_id": MEDIA,
                    "detail": "Simulated record reconciled."
                })

        elif path.startswith("/api/recovery/"):
            response = {
                "ok": False,
                "detail": "Unexpected recovery operation."
            }

        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(response)
        )

    def button(self, name):
        return self.page.locator("#recovery-" + name)

    def count_calls(self, endpoint):
        return sum(
            path == endpoint
            for path, body in self.calls
        )

    def prepare_approval(self):
        self.button("inspect").click()

        expect(
            self.button("preview")
        ).to_be_enabled()

        self.button("preview").click()

        expect(
            self.button("publish")
        ).to_be_enabled()

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def test_initial_safeguards(self):
        for name in (
            "preview",
            "publish",
            "reconcile-preview",
            "reconcile"
        ):
            expect(self.button(name)).to_be_disabled()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

    def test_inspection_enables_preview(self):
        self.button("inspect").click()

        expect(self.button("preview")).to_be_enabled()
        expect(self.button("publish")).to_be_disabled()

    def test_preview_requires_explicit_approval(self):
        self.prepare_approval()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

    def test_cancel_publication(self):
        self.prepare_approval()
        self.button("publish").click()

        self.page.get_by_role(
            "button", name="Cancel", exact=True
        ).filter(visible=True).click()

        expect(self.button("publish")).to_be_disabled()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

    def test_selection_invalidates_approval(self):
        self.prepare_approval()

        self.button("video").select_option(OTHER_VIDEO)

        expect(self.button("publish")).to_be_disabled()
        expect(self.button("preview")).to_be_disabled()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

    def test_refresh_invalidates_approval(self):
        self.prepare_approval()
        self.button("refresh").click()

        expect(self.button("refresh")).to_be_enabled()
        expect(self.button("publish")).to_be_disabled()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

    def test_explicit_publication(self):
        self.prepare_approval()
        self.button("publish").click()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

        self.page.get_by_role(
            "button",
            name="Publish on Instagram",
            exact=True
        ).click()

        expect(self.button("refresh")).to_be_enabled()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 1
        )

        self.assertTrue(self.published)

        expect(self.button("publish")).to_be_disabled()

    def test_publication_approval_cannot_be_reused(self):
        self.test_explicit_publication()

        self.button("inspect").click()

        expect(
            self.button("reconcile-preview")
        ).to_be_enabled()

        expect(self.button("publish")).to_be_disabled()
        expect(self.button("preview")).to_be_disabled()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 1
        )



    def prepare_reconciliation(self):
        self.published = True

        self.button("inspect").click()

        expect(
            self.button("reconcile-preview")
        ).to_be_enabled()

        self.button("reconcile-preview").click()

        expect(
            self.button("reconcile")
        ).to_be_enabled()

    def test_reconciliation_requires_verification(self):
        self.published = True
        self.button("inspect").click()

        expect(
            self.button("reconcile-preview")
        ).to_be_enabled()

        expect(
            self.button("reconcile")
        ).to_be_disabled()

    def test_reconciliation_preview_is_read_only(self):
        self.prepare_reconciliation()

        self.assertEqual(
            self.count_calls("/api/recovery/reconcile"), 0
        )

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

        self.assertFalse(self.reconciled)

    def test_cancel_reconciliation(self):
        self.prepare_reconciliation()

        self.button("reconcile").click()

        self.page.get_by_role(
            "button", name="Cancel", exact=True
        ).filter(visible=True).click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        expect(
            self.button("reconcile")
        ).to_be_disabled()

        self.assertFalse(self.reconciled)

        self.assertEqual(
            self.count_calls("/api/recovery/reconcile"), 0
        )

    def test_explicit_reconciliation(self):
        self.prepare_reconciliation()

        self.button("reconcile").click()

        self.assertEqual(
            self.count_calls("/api/recovery/reconcile"), 0
        )

        self.page.get_by_role(
            "button",
            name="Reconcile local record",
            exact=True
        ).click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        self.assertTrue(self.reconciled)

        self.assertEqual(
            self.count_calls("/api/recovery/reconcile"), 1
        )

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

    def test_reconciliation_cannot_be_reused(self):
        self.test_explicit_reconciliation()

        self.button("inspect").click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        for name in (
            "preview",
            "publish",
            "reconcile-preview",
            "reconcile"
        ):
            expect(self.button(name)).to_be_disabled()

        self.assertEqual(
            self.count_calls("/api/recovery/reconcile"), 1
        )

    def test_selection_invalidates_reconciliation(self):
        self.prepare_reconciliation()

        self.button("video").select_option(OTHER_VIDEO)

        expect(
            self.button("reconcile")
        ).to_be_disabled()

        self.assertFalse(self.reconciled)

    def test_refresh_invalidates_reconciliation(self):
        self.prepare_reconciliation()

        self.button("refresh").click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        expect(
            self.button("reconcile")
        ).to_be_disabled()

        self.assertFalse(self.reconciled)

    def test_failed_verification_blocks_reconciliation(self):
        self.published = True
        self.verification_failure = True

        self.button("inspect").click()

        expect(
            self.button("reconcile-preview")
        ).to_be_enabled()

        self.button("reconcile-preview").click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        expect(
            self.button("reconcile")
        ).to_be_disabled()

        self.assertEqual(
            self.count_calls("/api/recovery/reconcile"), 0
        )

        self.assertFalse(self.reconciled)



    def assert_actions_disabled(self):
        for name in (
            "preview",
            "publish",
            "reconcile-preview",
            "reconcile"
        ):
            expect(
                self.button(name)
            ).to_be_disabled()

    def test_inspection_api_failure(self):
        self.fail_endpoint = "/api/recovery/inspect"

        self.button("inspect").click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        self.assert_actions_disabled()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

    def test_preview_api_failure(self):
        self.button("inspect").click()

        expect(
            self.button("preview")
        ).to_be_enabled()

        self.fail_endpoint = "/api/recovery/preview"

        self.button("preview").click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        self.assert_actions_disabled()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

    def test_publication_api_failure(self):
        self.prepare_approval()

        self.fail_endpoint = "/api/recovery/publish"

        self.button("publish").click()

        self.page.get_by_role(
            "button",
            name="Publish on Instagram",
            exact=True
        ).click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        self.assert_actions_disabled()
        self.assertFalse(self.published)

        self.page.wait_for_timeout(1000)

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 1
        )

    def test_reconciliation_api_failure(self):
        self.prepare_reconciliation()

        self.fail_endpoint = "/api/recovery/reconcile"

        self.button("reconcile").click()

        self.page.get_by_role(
            "button",
            name="Reconcile local record",
            exact=True
        ).click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        self.assert_actions_disabled()
        self.assertFalse(self.reconciled)

        self.page.wait_for_timeout(1000)

        self.assertEqual(
            self.count_calls("/api/recovery/reconcile"), 1
        )

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

    def test_interrupted_publication_request(self):
        self.prepare_approval()

        self.abort_endpoint = "/api/recovery/publish"

        self.button("publish").click()

        self.page.get_by_role(
            "button",
            name="Publish on Instagram",
            exact=True
        ).click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        self.assert_actions_disabled()

        self.page.wait_for_timeout(1000)

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 1
        )

        self.assertFalse(self.published)

    def test_interface_recovers_after_failure(self):
        self.fail_endpoint = "/api/recovery/inspect"

        self.button("inspect").click()

        expect(
            self.button("refresh")
        ).to_be_enabled()

        self.assert_actions_disabled()

        self.fail_endpoint = None

        self.button("inspect").click()

        expect(
            self.button("preview")
        ).to_be_enabled()

        self.button("preview").click()

        expect(
            self.button("publish")
        ).to_be_enabled()

        self.assertEqual(
            self.count_calls("/api/recovery/publish"), 0
        )

    def test_responsive_recovery_layout(self):
        panel = self.page.locator("#panel-recovery")

        for width in (1440, 1024, 768, 390):
            with self.subTest(width=width):
                self.page.set_viewport_size({
                    "width": width,
                    "height": 1000
                })

                expect(panel).to_be_visible()

                for name in (
                    "preview",
                    "publish",
                    "reconcile-preview",
                    "reconcile"
                ):
                    button = self.button(name)

                    expect(button).to_be_visible()

                    bounds = button.bounding_box()

                    self.assertIsNotNone(bounds)

                    self.assertGreaterEqual(
                        bounds["height"], 44
                    )

                    self.assertGreaterEqual(
                        bounds["x"], -1
                    )

                    self.assertLessEqual(
                        bounds["x"] + bounds["width"],
                        width + 1
                    )

                self.assertEqual(
                    panel.locator(
                        ".recovery-action-card"
                    ).count(),
                    2
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
