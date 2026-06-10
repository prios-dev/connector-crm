"""
Seed a test contact manually (for local testing before Via.ai sync is configured).

Usage:
    python seed.py

Creates one contact per tier so you can immediately test signal detection.
"""
from pb import pb

TEST_CONTACTS = [
    {
        "via_id": "test-001",
        "name": "Test Contact Circle 1",
        "company": "Acme Corp",
        "title": "VP Engineering",
        "linkedin_url": "",
        "tier": "circle_1",
        "last_outreach_date": "",  # never reached out → will trigger decay
    },
    {
        "via_id": "test-002",
        "name": "Test Contact Circle 2",
        "company": "Beta Inc",
        "title": "Director of Sales",
        "linkedin_url": "",
        "tier": "circle_2",
        "last_outreach_date": "",
    },
    {
        "via_id": "test-003",
        "name": "Test Contact Circle 3",
        "company": "Gamma Ltd",
        "title": "CTO",
        "linkedin_url": "",
        "tier": "circle_3",
        "last_outreach_date": "",
    },
]


def seed() -> None:
    for contact in TEST_CONTACTS:
        existing = pb.first(
            "connector_contacts",
            filter=f"(via_id='{contact['via_id']}')",
        )
        if existing:
            print(f"  [skip] {contact['name']} already exists")
        else:
            pb.create("connector_contacts", contact)
            print(f"  [ok]   {contact['name']} created")


if __name__ == "__main__":
    print("Seeding test contacts...")
    seed()
    print("Done.")
