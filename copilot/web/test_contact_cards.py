"""Add contact (MEETONTRACK-213): where it is offered, the folder layout it mirrors, and the CRM dedupe.
Every name, e-mail and company here is invented."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import twenty_crm
from contact_cards import FALLBACK, layout, pick_folder, targets, write_cards

ANNA = {"name": "Anna Petrova", "email": "anna@example-llc.com", "company": "example-llc", "domain": "example-llc.com"}
BORIS = {"name": "Boris Ivanov", "email": "boris@example-llc.com", "company": "example-llc", "domain": "example-llc.com"}
GUEST = {"name": "Guest Person", "email": "guest@gmail.com", "company": "", "domain": ""}


class TargetTests(unittest.TestCase):
    def test_action_only_where_something_is_connected(self):
        folder = [{"id": "f1", "name": "kb", "path": "/kb"}]
        self.assertEqual(targets(True, []), ["crm"])
        self.assertEqual(targets(False, folder), ["folder"])
        self.assertEqual(targets(True, folder), ["crm", "folder"])
        self.assertEqual(targets(False, []), [])


class FolderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def make(self, *paths):
        for path in paths:
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text("# Card\n- someone@example.org\n", encoding="utf-8")

    def test_per_company_directory_with_a_profile_is_mirrored(self):
        self.make("sales/clients/acme/profile.md", "sales/clients/acme/notes.md", "sales/clients/globex/profile.md",
                  "docs/readme.md")
        shape = layout(self.root)
        self.assertEqual(shape, {"base": ("sales", "clients"), "per": "dir", "name": "profile.md", "key": "company"})
        written = write_cards(self.root, shape, [ANNA, BORIS], "Pilot review", "2026-12-01")
        self.assertEqual(written, ["sales/clients/example-llc/profile.md"])
        card = (self.root / written[0]).read_text(encoding="utf-8")
        self.assertIn("# example-llc", card)
        self.assertIn("- Anna Petrova <anna@example-llc.com>", card)
        self.assertIn("- Boris Ivanov <boris@example-llc.com>", card)

    def test_one_file_per_person_is_mirrored(self):
        self.make("Contacts/jane-roe.md", "Contacts/john-doe.md")
        shape = layout(self.root)
        self.assertEqual(shape, {"base": ("Contacts",), "per": "file", "name": "", "key": "person"})
        written = write_cards(self.root, shape, [ANNA, GUEST], "Pilot review", "2026-12-01", "ru")
        self.assertEqual(written, ["Contacts/anna-petrova.md", "Contacts/guest-person.md"])
        card = (self.root / written[0]).read_text(encoding="utf-8")
        self.assertIn("Компания: example-llc (example-llc.com)", card)
        self.assertIn("Pilot review", card)

    def test_no_pattern_falls_back_to_a_contacts_folder(self):
        self.make("notes/2026-11.md")
        self.assertIsNone(layout(self.root))
        root, shape = pick_folder([str(self.root)])
        self.assertEqual((root, shape), (self.root, FALLBACK))
        self.assertEqual(write_cards(root, shape, [ANNA], "Pilot review", "2026-12-01"), ["contacts/anna-petrova.md"])

    def test_existing_card_gets_only_new_people_and_is_never_overwritten(self):
        self.make("clients/example-llc/profile.md")
        path = self.root / "clients/example-llc/profile.md"
        path.write_text("# Example LLC\nOwn notes.\n- anna@example-llc.com\n", encoding="utf-8")
        shape = layout(self.root)
        self.assertEqual(write_cards(self.root, shape, [ANNA, BORIS], "T", "2026-12-01"), [str(Path("clients/example-llc/profile.md"))])
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Example LLC\nOwn notes.\n"))
        self.assertIn("Boris Ivanov <boris@example-llc.com>", text)
        self.assertEqual(text.count("anna@example-llc.com"), 1)
        self.assertEqual(write_cards(self.root, shape, [ANNA, BORIS], "T", "2026-12-01"), [])

    def test_a_name_never_leaves_the_folder(self):
        written = write_cards(self.root, FALLBACK, [{**ANNA, "name": "../../escape"}], "T", "2026-12-01")
        self.assertEqual(written, ["contacts/escape.md"])

    def test_folder_with_contacts_is_preferred(self):
        plain, kb = self.root / "plain", self.root / "kb"
        plain.mkdir()
        (kb / "people").mkdir(parents=True)
        (kb / "people" / "jane-roe.md").write_text("x", encoding="utf-8")
        self.assertEqual(pick_folder([str(plain), str(kb)])[0], kb)
        self.assertIsNone(pick_folder([str(self.root / "missing")]))


class CrmTests(unittest.TestCase):
    def test_creates_people_and_companies_once_and_skips_known_emails(self):
        client = MagicMock()
        client.people_by_email.side_effect = lambda email: [{"id": "p0"}] if email == "boris@example-llc.com" else []
        client.companies_by_domain.return_value = []
        client.create.side_effect = ["c1", "p1", "p2", "p3"]
        other = {**ANNA, "name": "Carl", "email": "carl@example-llc.com"}
        result = twenty_crm.add_contacts(client, [ANNA, BORIS, other, GUEST, {"name": "x", "email": "not-mail"}])
        self.assertEqual(result, {"created": ["anna@example-llc.com", "carl@example-llc.com", "guest@gmail.com"],
                                  "existing": ["boris@example-llc.com"]})
        self.assertEqual([c.args[0] for c in client.people_by_email.call_args_list],
                         ["anna@example-llc.com", "boris@example-llc.com", "carl@example-llc.com", "guest@gmail.com"])
        client.companies_by_domain.assert_called_once_with("example-llc.com")  # never a public mailbox domain
        calls = [c.args for c in client.create.call_args_list]
        self.assertEqual(calls[0], ("company", {"name": "example-llc",
                                                "domainName": {"primaryLinkUrl": "https://example-llc.com"}}))
        self.assertEqual(calls[1], ("person", {"name": {"firstName": "Anna", "lastName": "Petrova"},
                                               "emails": {"primaryEmail": "anna@example-llc.com"}, "companyId": "c1"}))
        self.assertEqual(calls[2][1]["companyId"], "c1")
        self.assertNotIn("companyId", calls[3][1])

    def test_existing_company_is_linked_not_created(self):
        client = MagicMock()
        client.people_by_email.return_value = []
        client.companies_by_domain.return_value = [{"id": "c9"}]
        client.create.return_value = "p1"
        twenty_crm.add_contacts(client, [ANNA])
        client.create.assert_called_once()
        self.assertEqual(client.create.call_args.args[1]["companyId"], "c9")

    def test_company_lookup_keeps_only_the_exact_site(self):
        client = twenty_crm.TwentyClient("https://crm.example.org", "key")
        client._request = lambda *a, **k: {"data": {"companies": [
            {"id": "c1", "domainName": {"primaryLinkUrl": "https://www.example-llc.com"}},
            {"id": "c2", "domainName": {"primaryLinkUrl": "https://notexample-llc.com"}}]}}
        self.assertEqual([c["id"] for c in client.companies_by_domain("example-llc.com")], ["c1"])


class ServerTests(unittest.TestCase):
    def test_adds_only_the_invites_people_then_writes_the_memo_again(self):
        import server
        from local_context import LocalContext
        meeting = {"event_id": "ev1", "title": "Pilot review", "start": "2026-12-01T10:00:00+01:00",
                   "attendees": [{"email": "me@example.org", "self": True}, {"email": "anna@example-llc.com"}]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "kb").mkdir()
            folders = LocalContext(root / "folders.json")
            folders.add(str(root / "kb"))
            plans, memos = MagicMock(), MagicMock()
            plans.agenda.return_value = {"meetings": [meeting]}
            with patch.multiple(server, PLANS=plans, MEMOS=memos, LOCAL_CONTEXT=folders,
                                              crm_connected=lambda: False, memo_language=lambda: "en"):
                result = server.add_contacts({"event_id": "ev1", "people": [
                    {"email": "Anna@Example-LLC.com", "name": " Anna  Petrova "},
                    {"email": "intruder@example.net", "name": "Not invited"}]})
                self.assertEqual(result, {"folder": {"written": ["contacts/anna-petrova.md"]}})
                self.assertNotIn("Not invited", (root / "kb/contacts/anna-petrova.md").read_text(encoding="utf-8"))
                memos.rebuild.assert_called_once()
                with self.assertRaises(ValueError):
                    server.add_contacts({"event_id": "ev1", "people": [{"email": "intruder@example.net"}]})
                folders.remove(folders.snapshot()[0]["id"])
                with self.assertRaises(ValueError):  # nowhere connected: no action
                    server.add_contacts({"event_id": "ev1", "people": [{"email": "anna@example-llc.com"}]})


if __name__ == "__main__":
    unittest.main()
