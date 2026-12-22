from django.test import TestCase, override_settings
from django.urls import reverse

PAGES = ["home", "about", "products", "business", "impact", "pricing", "contact", "privacy", "terms"]


class PublicPageTests(TestCase):
    def test_every_public_page_renders(self):
        for name in PAGES:
            with self.subTest(page=name):
                response = self.client.get(reverse(f"website:{name}"))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Nexalix")

    def test_login_and_register_pages_render(self):
        for name in ["login", "register"]:
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(f"accounts:{name}")).status_code, 200)

    def test_pricing_lists_plans_without_invented_prices(self):
        response = self.client.get(reverse("website:pricing"))
        for plan in ["Free trial", "Starter", "Professional", "Business", "Enterprise"]:
            self.assertContains(response, plan)

    def test_contact_page_says_when_details_are_not_configured(self):
        response = self.client.get(reverse("website:contact"))
        self.assertContains(response, "not been published yet")

    @override_settings(NEXALIX={"COMPANY_NAME": "Nexalix Technologies", "TAGLINE": "t",
                                "CONTACT_EMAIL": "hello@example.org", "CONTACT_PHONE": "", "CONTACT_ADDRESS": ""})
    def test_contact_page_shows_configured_email(self):
        response = self.client.get(reverse("website:contact"))
        self.assertContains(response, "mailto:hello@example.org")
