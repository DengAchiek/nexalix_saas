from django.urls import path

from .views import ContactView, PricingView, PublicPage

app_name = "website"


def page(template, nav):
    return PublicPage.as_view(template_name=f"public/{template}.html", nav=nav)


urlpatterns = [
    path("", page("home", "home"), name="home"),
    path("about/", page("about", "about"), name="about"),
    path("products/", page("products", "products"), name="products"),
    path("products/business/", page("business", "products"), name="business"),
    path("products/impact/", page("impact", "products"), name="impact"),
    path("pricing/", PricingView.as_view(), name="pricing"),
    path("contact/", ContactView.as_view(), name="contact"),
    path("privacy/", page("privacy", ""), name="privacy"),
    path("terms/", page("terms", ""), name="terms"),
]
