"""
Final-demo features in groups: invite by email with a profile preview,
profiles on members and comment authors, scoped collection questions,
per-user collection chat history, and clean handling of edit races.
"""
from unittest import mock

from django.db import IntegrityError

from core.models import Profile

from .models import Membership
from .tests import GroupFixture


class InviteByEmailTests(GroupFixture):
    def setUp(self):
        super().setUp()
        self.eve.email = "eve@uni.ac.th"
        self.eve.save()
        Profile.objects.create(user=self.eve, display_name="Eve Lim", affiliation="Mahidol",
                               bio="Systematic reviews.")

    def lookup(self, user, q):
        return self.as_(user).get(f"/api/groups/{self.group.id}/member-lookup/", {"q": q})

    def test_owner_sees_a_preview_before_adding(self):
        r = self.lookup(self.olivia, "EVE@uni.ac.th")
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data["username"], r.data["display_name"], r.data["affiliation"],
                          r.data["already_member"]), ("eve", "Eve Lim", "Mahidol", False))
        self.assertNotIn("email", r.data, "the preview must never reveal an email")
        self.assertFalse(Membership.objects.filter(group=self.group, user=self.eve).exists(),
                         "looking someone up must not add them")

    def test_add_after_preview_by_user_id(self):
        uid = self.lookup(self.olivia, "eve@uni.ac.th").data["user_id"]
        r = self.as_(self.olivia).post(f"/api/groups/{self.group.id}/members/", {"user_id": uid}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["profile"]["display_name"], "Eve Lim")

    def test_add_directly_by_email_and_by_username(self):
        r = self.as_(self.olivia).post(f"/api/groups/{self.group.id}/members/", {"email": "eve@uni.ac.th"},
                                       format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.as_(self.olivia).post(f"/api/groups/{self.group.id}/members/",
                                                    {"username": "eve"}, format="json").status_code, 409)

    def test_unknown_email_adds_nobody(self):
        self.assertEqual(self.lookup(self.olivia, "nobody@x.org").status_code, 404)
        r = self.as_(self.olivia).post(f"/api/groups/{self.group.id}/members/", {"email": "nobody@x.org"},
                                       format="json")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.group.memberships.count(), 2)

    def test_member_cannot_look_people_up_but_owner_can(self):
        self.assertEqual(self.lookup(self.mike, "eve@uni.ac.th").status_code, 403)
        self.assertEqual(self.lookup(self.olivia, "eve@uni.ac.th").status_code, 200)

    def test_already_member_is_flagged(self):
        self.assertTrue(self.lookup(self.olivia, "mike").data["already_member"])


class ProfileVisibilityTests(GroupFixture):
    def setUp(self):
        super().setUp()
        self.olivia.email = "olivia@private.org"
        self.olivia.save()
        Profile.objects.create(user=self.olivia, display_name="Dr. Olivia", affiliation="AIT", bio="Supervisor.")

    def test_members_list_shows_profiles_without_emails(self):
        r = self.as_(self.mike).get(f"/api/groups/{self.group.id}/members/")
        owner = next(m for m in r.data if m["username"] == "olivia")
        self.assertEqual((owner["profile"]["display_name"], owner["profile"]["bio"]), ("Dr. Olivia", "Supervisor."))
        self.assertNotIn("olivia@private.org", str(r.data))

    def test_member_without_profile_falls_back_to_username(self):
        r = self.as_(self.olivia).get(f"/api/groups/{self.group.id}/members/")
        mike = next(m for m in r.data if m["username"] == "mike")
        self.assertEqual(mike["profile"]["display_name"], "mike")

    def test_comment_shows_author_profile(self):
        r = self.as_(self.mike).get(f"/api/collections/{self.coll.id}/comments/")
        self.assertEqual(r.data[0]["author_profile"]["display_name"], "Dr. Olivia")


class ScopedCollectionQueryTests(GroupFixture):
    def test_ask_about_one_shared_paper(self):
        r = self.as_(self.mike).post(f"/api/collections/{self.coll.id}/query/",
                                     {"question": "attention heads", "paper_ids": [self.shared.id]},
                                     format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual({s["paper_id"] for s in r.data["sources"]}, {self.shared.id})
        self.assertEqual(r.data["paper_scope"], [self.shared.id])

    def test_scoping_to_an_unshared_paper_reveals_nothing(self):
        r = self.as_(self.mike).post(f"/api/collections/{self.coll.id}/query/",
                                     {"question": "UNSHARED secret draft", "paper_ids": [self.private.id]},
                                     format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["sources"], [], "a private paper id must not widen the collection")
        self.assertNotIn("UNSHARED", r.data["answer"])

    def test_bad_paper_ids_are_rejected(self):
        r = self.as_(self.mike).post(f"/api/collections/{self.coll.id}/query/",
                                     {"question": "x", "paper_ids": ["abc"]}, format="json")
        self.assertEqual(r.status_code, 400)


class CollectionHistoryTests(GroupFixture):
    def ask(self, user, q):
        return self.as_(user).post(f"/api/collections/{self.coll.id}/query/", {"question": q}, format="json")

    def test_each_member_sees_only_their_own_questions(self):
        self.ask(self.mike, "mike asks about attention")
        self.ask(self.olivia, "olivia asks about heads")
        mine = self.as_(self.mike).get(f"/api/collections/{self.coll.id}/query/history/").data
        self.assertEqual([x["question"] for x in mine], ["mike asks about attention"])

    def test_collection_questions_stay_out_of_the_library_history(self):
        self.ask(self.mike, "mike asks about attention")
        self.assertEqual(self.as_(self.mike).get("/api/query/history/").data, [])


class EditRaceTests(GroupFixture):
    def test_simultaneous_edit_is_a_clean_409_not_a_500(self):
        url = f"/api/comments/{self.comment.id}/"
        with mock.patch("collab.models.Comment.save_new_body", side_effect=IntegrityError("dup version")):
            r = self.as_(self.olivia).patch(url, {"body": "new text"}, format="json")
        self.assertEqual(r.status_code, 409)

    def test_sequential_edits_keep_every_version(self):
        for body in ("v2", "v3"):
            self.assertEqual(self.as_(self.olivia).patch(f"/api/comments/{self.comment.id}/", {"body": body},
                                                         format="json").status_code, 200)
        hist = self.as_(self.olivia).get(f"/api/comments/{self.comment.id}/history/").data
        self.assertEqual([v["body"] for v in hist["versions"]][:2], ["Start here", "v2"])
