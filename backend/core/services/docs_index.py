from django.urls import NoReverseMatch, reverse


def build_docs_index_sections() -> list[dict[str, str]]:
    """Resolve configured documentation links and omit sections with no registered route."""
    sections = {
        "Authentication": "swagger-auth",
        "Catalog Documentation": "swagger-catalog",
        "Logistic Documentation": "swagger-logistic",
        "Stock Documentation": "swagger-stock",
        "Contacts Documentation": "swagger-contacts",
        "Notifications Documentation": "swagger-notifications",
        "Common Documentation": "swagger-common",
        "Client Documentation": "swagger-client",
        "Customer Documentation": "swagger-customer",
        "Order Documentation": "swagger-order",
        "Repair Documentation": "swagger-repair",
        "Additional Services Documentation": "swagger-additional-services",
        "Full API Schema (JSON)": "schema-json",
    }

    docs: list[dict[str, str]] = []

    for title, url_name in sections.items():
        try:
            docs.append({
                "title": title,
                "url": reverse(url_name),
            })
        except NoReverseMatch:
            continue

    return docs