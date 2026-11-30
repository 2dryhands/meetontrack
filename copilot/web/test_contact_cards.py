"""Add contact (MEETONTRACK-213): where it is offered, the folder layout it mirrors, and the CRM dedupe.
Every name, e-mail and company here is invented."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import twenty_crm
from contact_cards import FALLBACK, destination_key, layout, pick_folder, targets, write_cards

ANNA = {"name": "Anna Petrova", "email": "anna@example-llc.com", "company": "example-llc", "domain": "example-llc.com"}
BORIS = {"name": "Boris Ivanov", "email": "boris@example-llc.com", "company": "example-llc", "domain": "example-llc.com"}
GUEST = {"name": "Guest Person", "email": "guest@gmail.com", "company": "", "domain": ""}


class TargetTests(unittest.TestCase):
    def test_action_only_where_something_is_connected(self):
        workspace = {"label": "crm.example.org", "id": "https://crm.example.org"}
        crm, folder = {"kind": "crm", **workspace}, {"kind": "folder", "path": "/kb"}
        self.assertEqual(targets(workspace, None), [crm])
        self.assertEqual(targets(None, "/kb"), [folder])
        self.assertEqual(targets(workspace, "/kb"), [crm, folder])
        self.assertEqual(targets(None, None), [])
        self.assertEqual(destination_key(crm), ("crm", "https://crm.example.org"))


class FolderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def make(self, *paths, text="# Card\n- someone@example.org\n"):
        for path in paths:
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")

    def test_per_company_directory_with_a_profile_is_mirrored(self):
        self.make("sales/clients/acme/profile.md", "sales/clients/acme/notes.md", "sales/clients/globex/profile.md",
                  "docs/readme.md")
        shape = layout(self.root)
        self.assertEqual(shape, {"base": ("sales", "clients"), "per": "dir", "name": "profile.md", "ext": "", "key": "company"})
        written = write_cards(self.root, shape, [ANNA, BORIS], "Pilot review", "2026-12-01")
        self.assertEqual(written, ["sales/clients/example-llc/profile.md"])
        card = (self.root / written[0]).read_text(encoding="utf-8")
        self.assertIn("# example-llc", card)
        self.assertIn("- Anna Petrova <anna@example-llc.com>", card)
        self.assertIn("- Boris Ivanov <boris@example-llc.com>", card)

    def test_an_entry_named_like_a_collection_is_still_an_entry(self):
        """clients/acme-company/profile.md: clients/ is the collection, acme-company/ one entry in it."""
        self.make("clients/acme-company/profile.md")
        shape = layout(self.root)
        self.assertEqual(shape, {"base": ("clients",), "per": "dir", "name": "profile.md", "ext": "", "key": "company"})
        self.assertEqual(write_cards(self.root, shape, [ANNA], "T", "2026-12-01"), ["clients/example-llc/profile.md"])
        self.make("crm/contacts/jane-roe.md")  # the nearest collection wins: crm/contacts/, one file per person
        (self.root / "clients").rename(self.root / "archive")
        self.assertEqual(layout(self.root), {"base": ("crm", "contacts"), "per": "file", "name": "", "ext": ".md", "key": "person"})

    def test_one_file_per_person_is_mirrored(self):
        self.make("Contacts/jane-roe.md", "Contacts/john-doe.md")
        shape = layout(self.root)
        self.assertEqual(shape, {"base": ("Contacts",), "per": "file", "name": "", "ext": ".md", "key": "person"})
        written = write_cards(self.root, shape, [ANNA, GUEST], "Pilot review", "2026-12-01", "ru")
        self.assertEqual(written, ["Contacts/anna-petrova.md", "Contacts/guest-person.md"])
        card = (self.root / written[0]).read_text(encoding="utf-8")
        self.assertIn("Компания: example-llc (example-llc.com)", card)
        self.assertIn("Pilot review", card)

    def test_no_pattern_falls_back_to_a_contacts_folder(self):
        self.make("notes/2026-11.md")
        self.assertIsNone(layout(self.root))
        self.assertEqual(pick_folder([str(self.root)]), str(self.root))
        self.assertEqual(write_cards(self.root, FALLBACK, [ANNA], "Pilot review", "2026-12-01"), ["contacts/anna-petrova.md"])

    def test_cards_are_keyed_by_email_and_domain(self):
        # The company's card is found by its e-mail domain, whatever its file is called; only new people are added.
        self.make("clients/example/profile.md", text="# Example LLC\nOwn notes.\nDomain: example-llc.com\n- anna@example-llc.com\n")
        path = self.root / "clients/example/profile.md"
        shape = layout(self.root)
        self.assertEqual(write_cards(self.root, shape, [ANNA, BORIS], "T", "2026-12-01"), ["clients/example/profile.md"])
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Example LLC\nOwn notes.\nDomain: example-llc.com\n"))
        self.assertIn("Boris Ivanov <boris@example-llc.com>", text)
        self.assertEqual(text.count("anna@example-llc.com"), 1)
        self.assertEqual(write_cards(self.root, shape, [ANNA, BORIS], "T", "2026-12-01"), [])
        # A person already on a card under another name is not written again.
        self.make("contacts/a-petrova.md", text="# A. Petrova\n- <anna@example-llc.com>\n")
        self.assertEqual(write_cards(self.root, FALLBACK, [ANNA], "T", "2026-12-01"), [])

    def test_a_taken_name_gets_its_own_card_not_someone_elses(self):
        self.make("contacts/anna-petrova.md", text="# Anna Petrova\n- <anna.petrova@other.example>\n")
        self.make("clients/example-llc/profile.md", text="# Example LLC\n- <info@example-llc.org>\n")
        self.assertEqual(write_cards(self.root, FALLBACK, [ANNA], "T", "2026-12-01"), ["contacts/anna-petrova-2.md"])
        self.assertNotIn("anna@example-llc.com", (self.root / "contacts/anna-petrova.md").read_text(encoding="utf-8"))
        shape = {"base": ("clients",), "per": "dir", "name": "profile.md", "ext": "", "key": "company"}
        self.assertEqual(write_cards(self.root, shape, [ANNA], "T", "2026-12-01"), ["clients/example-llc-2/profile.md"])
        # joanna@example-llc.com is not anna@example-llc.com.
        self.make("contacts/joanna.md", text="- <joanna@example-llc.com>\n")
        (self.root / "contacts/anna-petrova-2.md").unlink()
        self.assertEqual(write_cards(self.root, FALLBACK, [ANNA], "T", "2026-12-01"), ["contacts/anna-petrova-2.md"])

    def test_a_domain_only_mentioned_is_not_the_companys_card(self):
        self.make("clients/acme/profile.md", text="# Partner\nWebsite: partner.example\nMet someone@example-llc.com once.\n")
        shape = layout(self.root)
        self.assertEqual(write_cards(self.root, shape, [ANNA], "T", "2026-12-01"), ["clients/example-llc/profile.md"])
        self.assertNotIn("anna@", (self.root / "clients/acme/profile.md").read_text(encoding="utf-8"))
        # Front matter names the company: that card is the one.
        self.make("clients/other/profile.md", text="---\nwebsite: https://www.globex.example\n---\n# Globex\n")
        globex = {**ANNA, "email": "kim@globex.example", "company": "globex", "domain": "globex.example"}
        self.assertEqual(write_cards(self.root, shape, [globex], "T", "2026-12-01"), ["clients/other/profile.md"])

    def test_connected_folder_named_contacts_is_the_collection(self):
        for name in ("Contacts", "Клиенты"):
            with self.subTest(name):
                folder = self.root / name
                (folder / "acme").mkdir(parents=True)
                (folder / "acme" / "card.markdown").write_text("x", encoding="utf-8")
                shape = layout(folder)
                self.assertEqual((shape["base"], shape["per"], shape["name"]), ((), "dir", "card.markdown"))
                self.assertEqual(write_cards(folder, shape, [ANNA], "T", "2026-12-01"),
                                 ["example-llc/card.markdown" if name == "Клиенты" else "anna-petrova/card.markdown"])

    def test_markdown_extension_is_kept_and_found(self):
        self.make("people/jane-roe.markdown", text="# Jane\n- <jane@example.org>\n")
        shape = layout(self.root)
        self.assertEqual(shape["ext"], ".markdown")
        self.assertEqual(write_cards(self.root, shape, [ANNA], "T", "2026-12-01"), ["people/anna-petrova.markdown"])
        jane = {"name": "Jane Roe", "email": "jane@example.org", "company": "example", "domain": "example.org"}
        self.assertEqual(write_cards(self.root, shape, [jane], "T", "2026-12-01"), [])  # found under .markdown

    def test_connected_folder_replaced_by_a_symlink_is_refused(self):
        saved, target = self.root / "kb", self.root / "elsewhere"
        (target / "contacts").mkdir(parents=True)
        (target / "contacts" / "jane.md").write_text("# Jane\n", encoding="utf-8")
        saved.symlink_to(target, target_is_directory=True)  # the saved folder itself is now a link
        nested = self.root / "link" / "kb"
        (self.root / "link").symlink_to(self.root / "real", target_is_directory=True)
        (self.root / "real" / "kb").mkdir(parents=True)  # an ancestor of the saved folder is a link
        for folder in (saved, nested):
            with self.subTest(str(folder)):
                self.assertIsNone(layout(folder))
                self.assertIsNone(pick_folder([str(folder)]))
                with self.assertRaises(OSError):
                    write_cards(folder, FALLBACK, [ANNA], "T", "2026-12-01")
        self.assertEqual(sorted(p.name for p in (target / "contacts").iterdir()), ["jane.md"])
        self.assertEqual(list((self.root / "real" / "kb").iterdir()), [])

    def test_symlinked_parents_are_never_followed(self):
        outside = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        (outside / "anna.md").write_text("# Anna\n- <anna@example-llc.com>\n", encoding="utf-8")
        (self.root / "contacts").symlink_to(outside, target_is_directory=True)
        self.assertEqual(write_cards(self.root, FALLBACK, [ANNA, BORIS], "T", "2026-12-01"), [])
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ["anna.md"])
        self.assertEqual((outside / "anna.md").read_text(encoding="utf-8"), "# Anna\n- <anna@example-llc.com>\n")
        # A symlinked ancestor further up is refused as well.
        (self.root / "contacts").unlink()
        (self.root / "kb").symlink_to(outside, target_is_directory=True)
        shape = {**FALLBACK, "base": ("kb", "contacts")}
        self.assertEqual(write_cards(self.root, shape, [BORIS], "T", "2026-12-01"), [])
        self.assertFalse((outside / "contacts").exists())

    def test_a_name_never_leaves_the_folder(self):
        written = write_cards(self.root, FALLBACK, [{**ANNA, "name": "../../escape"}], "T", "2026-12-01")
        self.assertEqual(written, ["contacts/escape.md"])

    def test_folder_with_contacts_is_preferred(self):
        plain, kb = self.root / "plain", self.root / "kb"
        plain.mkdir()
        (kb / "people").mkdir(parents=True)
        (kb / "people" / "jane-roe.md").write_text("x", encoding="utf-8")
        self.assertEqual(pick_folder([str(plain), str(kb)]), str(kb))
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
                                  "existing": ["boris@example-llc.com"], "skipped": ["not-mail"], "failed": []})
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

    def test_one_refused_person_fails_alone(self):
        client = MagicMock()
        client.people_by_email.return_value = []
        client.companies_by_domain.return_value = [{"id": "c9"}]
        client.create.side_effect = [twenty_crm.TwentyError("refused"), "p2"]
        self.assertEqual(twenty_crm.add_contacts(client, [ANNA, BORIS]),
                         {"created": ["boris@example-llc.com"], "existing": [], "skipped": [],
                          "failed": ["anna@example-llc.com"]})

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
    MEETING = {"event_id": "ev1", "title": "Pilot review", "start": "2026-12-01T10:00:00+01:00", "external": True,
               "attendees": [{"email": "me@example.org", "self": True}, {"email": "anna@example-llc.com"}]}
    WORKSPACE = {"label": "crm.example.org", "id": "https://crm.example.org"}

    def setUp(self):
        import server
        from local_context import LocalContext
        self.server = server
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "kb").mkdir()
        self.folders = LocalContext(self.root / "folders.json")
        self.folders.add(str(self.root / "kb"))
        self.plans, self.memos = MagicMock(), MagicMock()
        self.crm = MagicMock(base="https://crm.example.org/rest")
        self.plans.agenda.return_value = {"meetings": [self.MEETING]}
        self.workspace = None
        server._CONTACT_FOLDER[:] = [0.0, "", None, False]
        patcher = patch.multiple(server, PLANS=self.plans, MEMOS=self.memos, LOCAL_CONTEXT=self.folders,
                                 crm_destination=lambda: self.workspace, twenty_reader=lambda: self.crm,
                                 memo_language=lambda: "en")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.folder = {"kind": "folder", "path": str(self.root / "kb")}
        self.crm_target = {"kind": "crm", "id": "https://crm.example.org"}

    def add(self, destinations, **extra):
        return self.server.add_contacts({"event_id": "ev1", "destinations": destinations, "people": [
            {"email": "Anna@Example-LLC.com", "name": " Anna  Petrova "},
            {"email": "intruder@example.net", "name": "Not invited"}], **extra})

    def test_adds_only_the_invites_people_then_writes_the_memo_again(self):
        self.assertEqual(self.add([self.folder]), {"results": {"folder": {
            "written": ["contacts/anna-petrova.md"], "people": {"anna@example-llc.com": "added"}}}, "memo_refresh": "started"})
        self.assertNotIn("Not invited", (self.root / "kb/contacts/anna-petrova.md").read_text(encoding="utf-8"))
        self.memos.rebuild.assert_called_once()
        with self.assertRaises(ValueError):
            self.server.add_contacts({"event_id": "ev1", "destinations": [self.folder],
                                      "people": [{"email": "intruder@example.net"}]})

    def test_a_failed_memo_refresh_keeps_the_results(self):
        self.memos.rebuild.side_effect = OSError("disk")
        result = self.add([self.folder])
        self.assertEqual((result["results"], result["memo_refresh"]),
                         ({"folder": {"written": ["contacts/anna-petrova.md"], "people": {"anna@example-llc.com": "added"}}},
                          "failed"))

    def test_a_card_already_there_is_present_and_nothing_written_is_not_added(self):
        self.add([self.folder])
        self.assertEqual(self.add([self.folder])["results"]["folder"], {"written": [], "people": {"anna@example-llc.com": "present"}})

    def test_writes_only_to_the_confirmed_destinations(self):
        self.workspace = self.WORKSPACE
        # The CRM got connected after the dialog showed only the folder: nothing is written, the dialog asks again.
        with self.assertRaises(self.server.DestinationsChanged):
            self.add([self.folder])
        with self.assertRaises(self.server.DestinationsChanged):  # another folder than the one shown
            self.add([self.crm_target, {"kind": "folder", "path": "/elsewhere"}])
        with self.assertRaises(self.server.DestinationsChanged):  # another CRM workspace than the one shown
            self.add([{"kind": "crm", "id": "https://other.example.org"}, self.folder])
        self.assertFalse((self.root / "kb/contacts").exists())
        self.crm.create.assert_not_called()
        # Both confirmed; the CRM fails, the folder works: each result says so and the memo is written again.
        self.crm.people_by_email.side_effect = twenty_crm.TwentyError("unreachable")
        results = self.add([self.crm_target, self.folder])["results"]
        self.assertEqual(results, {"crm": {"error": "unreachable", "people": {"anna@example-llc.com": "failed"}},
                                   "folder": {"written": ["contacts/anna-petrova.md"], "people": {"anna@example-llc.com": "added"}}})
        self.memos.rebuild.assert_called_once()
        # A retry of the CRM alone does not touch the folder again.
        self.crm.people_by_email.side_effect = None
        self.crm.people_by_email.return_value = []
        self.crm.companies_by_domain.return_value = [{"id": "c1"}]
        (self.root / "kb/contacts/anna-petrova.md").unlink()
        self.assertEqual(self.add([self.crm_target, self.folder], only=[self.crm_target])["results"],
                         {"crm": {"created": ["anna@example-llc.com"], "existing": [], "skipped": [], "failed": [],
                                  "people": {"anna@example-llc.com": "added"}}})
        self.assertFalse((self.root / "kb/contacts/anna-petrova.md").exists())

    def test_a_folder_disconnected_during_the_crm_write_keeps_the_crm_result(self):
        self.workspace = self.WORKSPACE
        self.crm.people_by_email.return_value = [{"id": "p0"}]

        def gone(email):  # the folder is disconnected while the CRM is asked
            self.folders.remove(self.folders.snapshot()[0]["id"])
            return [{"id": "p0"}]
        self.crm.people_by_email.side_effect = gone
        results = self.add([self.crm_target, self.folder])["results"]
        self.assertEqual(results["crm"]["people"], {"anna@example-llc.com": "present"})
        self.assertEqual(results["folder"], {"error": "destinations_changed", "people": {"anna@example-llc.com": "failed"}})
        self.assertFalse((self.root / "kb/contacts").exists())

    def test_the_client_that_writes_is_the_confirmed_workspace(self):
        """Settings still name the confirmed workspace, but the client built now points elsewhere: no write."""
        self.workspace = self.WORKSPACE
        self.crm.base = "https://other.example.org/rest"
        with self.assertRaises(self.server.DestinationsChanged):
            self.add([self.crm_target, self.folder], only=[self.crm_target])
        self.crm.people_by_email.assert_not_called()

    def test_nowhere_connected_is_no_action(self):
        self.folders.remove(self.folders.snapshot()[0]["id"])
        with self.assertRaises(self.server.DestinationsChanged):
            self.add([])

    def test_agenda_never_waits_for_the_folder_scan(self):
        with patch.object(self.server.contact_cards, "pick_folder", side_effect=lambda paths: paths[0]) as pick, \
                patch.object(self.server.threading, "Thread") as thread:
            self.assertEqual(self.server.contact_folder(), None)  # not picked yet: started in the background
            thread.return_value.start.assert_called_once()
            pick.assert_not_called()
            self.assertEqual(self.server.contact_folder(wait=True), str(self.root / "kb"))
            self.assertEqual(self.server.contact_folder(), str(self.root / "kb"))


if __name__ == "__main__":
    unittest.main()
