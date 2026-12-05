"""
Research groups, shared collections, threaded comments, moderation.

Cast:  olivia = group owner,  mike = member,  eve = outsider (not in group).
Every isolation test has a positive control (mike CAN) next to the negative (eve CANNOT).
"""
from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from core.tests.helpers import TempMediaMixin, make_ready_paper, make_user

from .models import Collection, CollectionPaper, Comment, Membership, ResearchGroup


class GroupFixture(TempMediaMixin, APITestCase):
    def setUp(self):
        self.olivia, self.mike, self.eve = make_user("olivia"), make_user("mike"), make_user("eve")
        self.group = ResearchGroup.objects.create(name="NLP Lab", created_by=self.olivia)
        Membership.objects.create(group=self.group, user=self.olivia, role="owner")
        Membership.objects.create(group=self.group, user=self.mike, role="member")
        self.coll = Collection.objects.create(group=self.group, name="LLM survey", created_by=self.olivia)

        self.shared = make_ready_paper(self.olivia, "Shared: attention",
                                       ["transformer attention heads analysis shared finding"])
        self.private = make_ready_paper(self.olivia, "Private draft",
                                        ["transformer attention heads analysis UNSHARED secret draft"])
        CollectionPaper.objects.create(collection=self.coll, paper=self.shared, added_by=self.olivia)
        self.comment = Comment.objects.create(collection=self.coll, author=self.olivia, body="Start here")

    def as_(self, user):
        self.client.force_authenticate(user)
        return self.client


class OutsiderIsolationTests(GroupFixture):
    def endpoints(self):
        g, c, p, cm = self.group.id, self.coll.id, self.shared.id, self.comment.id
        return [
            ("get",    f"/api/groups/{g}/", None),
            ("get",    f"/api/groups/{g}/members/", None),
            ("get",    f"/api/groups/{g}/collections/", None),
            ("post",   f"/api/groups/{g}/collections/", {"name": "x"}),
            ("get",    f"/api/collections/{c}/", None),
            ("get",    f"/api/collections/{c}/papers/", None),
            ("get",    f"/api/collections/{c}/papers/{p}/file/", None),
            ("get",    f"/api/collections/{c}/comments/", None),
            ("post",   f"/api/collections/{c}/comments/", {"body": "hi"}),
            ("post",   f"/api/collections/{c}/query/", {"question": "attention"}),
            ("get",    f"/api/collections/{c}/query/history/", None),
            ("get",    f"/api/groups/{g}/member-lookup/?q=mike", None),
            ("post",   f"/api/comments/{cm}/report/", {"reason": "x"}),
            ("patch",  f"/api/comments/{cm}/", {"body": "x"}),
            ("post",   f"/api/comments/{cm}/hide/", None),
        ]

    def test_outsider_gets_404_everywhere(self):
        for method, url, body in self.endpoints():
            with self.subTest(method=method, url=url):
                resp = getattr(self.as_(self.eve), method)(url, body, format="json")
                self.assertEqual(resp.status_code, 404)
        self.assertEqual(self.as_(self.eve).get("/api/groups/").data, [])
        self.assertEqual(Comment.objects.filter(author=self.eve).count(), 0)

    def test_member_positive_control(self):
        c = self.as_(self.mike)
        for method, url, body in self.endpoints():
            if url.endswith(("/hide/", "/report/")) or method == "patch" or "member-lookup" in url:
                continue  # role-restricted; covered in RoleTests
            with self.subTest(method=method, url=url):
                self.assertIn(getattr(c, method)(url, body, format="json").status_code, (200, 201))


class SharingOwnershipTests(GroupFixture):
    def test_member_cannot_share_someone_elses_paper(self):
        resp = self.as_(self.mike).post(f"/api/collections/{self.coll.id}/papers/",
                                        {"paper_id": self.private.id}, format="json")
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(CollectionPaper.objects.filter(paper=self.private).exists())

    def test_member_shares_own_paper(self):
        mine = make_ready_paper(self.mike, "Mike's paper", ["mike text"])
        resp = self.as_(self.mike).post(f"/api/collections/{self.coll.id}/papers/",
                                        {"paper_id": mine.id}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["owner"], "mike")

    def test_sharing_does_not_open_the_personal_library(self):
        """Paper stays owned by olivia: mike sees it only via the collection."""
        c = self.as_(self.mike)
        self.assertEqual(c.get(f"/api/papers/{self.shared.id}/").status_code, 404)
        self.assertEqual(c.get(f"/api/papers/{self.shared.id}/file/").status_code, 404)
        self.assertEqual(c.get("/api/papers/").data, [])
        self.assertEqual(c.get(f"/api/collections/{self.coll.id}/papers/{self.shared.id}/file/").status_code, 200)

    def test_only_shared_fields_exposed(self):
        data = self.as_(self.mike).get(f"/api/collections/{self.coll.id}/papers/").data[0]
        self.assertEqual(set(data), {"paper_id", "title", "status", "owner", "summary", "added_by", "added_at"})

    def test_unshared_paper_is_unreachable_through_collection(self):
        c = self.as_(self.mike)
        self.assertEqual(c.get(f"/api/collections/{self.coll.id}/papers/{self.private.id}/file/").status_code, 404)
        self.as_(self.olivia).delete(f"/api/collections/{self.coll.id}/papers/{self.shared.id}/")
        self.assertEqual(self.as_(self.mike).get(
            f"/api/collections/{self.coll.id}/papers/{self.shared.id}/file/").status_code, 404)

    def test_leaving_removes_your_papers_and_your_access(self):
        mine = make_ready_paper(self.mike, "Mike's paper", ["mike text"])
        CollectionPaper.objects.create(collection=self.coll, paper=mine, added_by=self.mike)
        resp = self.as_(self.mike).delete(f"/api/groups/{self.group.id}/members/{self.mike.id}/")
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(CollectionPaper.objects.filter(paper=mine).exists())
        self.assertTrue(CollectionPaper.objects.filter(paper=self.shared).exists(), "others' links stay")
        self.assertEqual(self.as_(self.mike).get(f"/api/collections/{self.coll.id}/").status_code, 404)

    def test_last_owner_cannot_leave(self):
        resp = self.as_(self.olivia).delete(f"/api/groups/{self.group.id}/members/{self.olivia.id}/")
        self.assertEqual(resp.status_code, 409)


class CollectionQueryTests(GroupFixture):
    def test_collection_rag_uses_only_shared_papers(self):
        resp = self.as_(self.mike).post(f"/api/collections/{self.coll.id}/query/",
                                        {"question": "transformer attention heads analysis"}, format="json")
        self.assertEqual(resp.status_code, 201)
        paper_ids = {s["paper_id"] for s in resp.data["sources"]}
        self.assertEqual(paper_ids, {self.shared.id}, "olivia's unshared draft must never be retrieved")
        self.assertNotIn("UNSHARED", resp.data["answer"])


class RoleTests(GroupFixture):
    def test_owner_adds_member_by_username(self):
        resp = self.as_(self.olivia).post(f"/api/groups/{self.group.id}/members/", {"username": "eve"}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(self.as_(self.eve).get(f"/api/collections/{self.coll.id}/").status_code, 200)
        dup = self.as_(self.olivia).post(f"/api/groups/{self.group.id}/members/", {"username": "eve"}, format="json")
        self.assertEqual(dup.status_code, 409)

    def test_member_cannot_manage_group(self):
        c = self.as_(self.mike)
        self.assertEqual(c.post(f"/api/groups/{self.group.id}/members/", {"username": "eve"}, format="json").status_code, 403)
        self.assertEqual(c.delete(f"/api/groups/{self.group.id}/members/{self.olivia.id}/").status_code, 403)
        self.assertEqual(c.patch(f"/api/groups/{self.group.id}/", {"name": "x"}, format="json").status_code, 403)
        self.assertEqual(c.delete(f"/api/groups/{self.group.id}/").status_code, 403)
        self.assertEqual(c.post(f"/api/comments/{self.comment.id}/hide/").status_code, 403)
        self.assertEqual(c.get(f"/api/groups/{self.group.id}/moderation/").status_code, 403)

    def test_creating_group_makes_you_owner(self):
        resp = self.as_(self.eve).post("/api/groups/", {"name": "Eve's lab"}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["my_role"], "owner")


class CommentThreadTests(GroupFixture):
    def url(self):
        return f"/api/collections/{self.coll.id}/comments/"

    def test_reply_threading(self):
        c = self.as_(self.mike)
        resp = c.post(self.url(), {"body": "Agreed", "parent": self.comment.id}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["parent"], self.comment.id)

    def test_reply_cannot_cross_collections(self):
        other = Collection.objects.create(group=self.group, name="Other")
        foreign = Comment.objects.create(collection=other, author=self.olivia, body="elsewhere")
        resp = self.as_(self.mike).post(self.url(), {"body": "x", "parent": foreign.id}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_paper_reference_must_be_shared_here(self):
        c = self.as_(self.olivia)
        self.assertEqual(c.post(self.url(), {"body": "x", "paper": self.private.id}, format="json").status_code, 400)
        self.assertEqual(c.post(self.url(), {"body": "x", "paper": self.shared.id}, format="json").status_code, 201)

    def test_edit_and_delete_only_own(self):
        mine = Comment.objects.create(collection=self.coll, author=self.mike, body="typo")
        c = self.as_(self.mike)
        self.assertEqual(c.patch(f"/api/comments/{self.comment.id}/", {"body": "x"}, format="json").status_code, 403)
        self.assertEqual(c.delete(f"/api/comments/{self.comment.id}/").status_code, 403)
        resp = c.patch(f"/api/comments/{mine.id}/", {"body": "fixed"}, format="json")
        self.assertEqual((resp.status_code, resp.data["body"]), (200, "fixed"))
        self.assertIsNotNone(resp.data["edited_at"])
        self.assertEqual(c.delete(f"/api/comments/{mine.id}/").status_code, 204)
        bodies = {x["id"]: x["body"] for x in c.get(self.url()).data}
        self.assertEqual(bodies[mine.id], "[deleted]")

    def test_empty_comment_rejected(self):
        self.assertEqual(self.as_(self.mike).post(self.url(), {"body": "   "}, format="json").status_code, 400)


class ModerationTests(GroupFixture):
    def setUp(self):
        super().setUp()
        self.bad = Comment.objects.create(collection=self.coll, author=self.mike, body="offensive rant")
        self.reply = Comment.objects.create(collection=self.coll, author=self.olivia, body="please don't", parent=self.bad)

    def test_report_hide_flow(self):
        reporter = make_user("rita")
        Membership.objects.create(group=self.group, user=reporter)
        r = self.as_(reporter).post(f"/api/comments/{self.bad.id}/report/", {"reason": "abusive"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.as_(reporter).post(f"/api/comments/{self.bad.id}/report/").status_code, 200)

        queue = self.as_(self.olivia).get(f"/api/groups/{self.group.id}/moderation/").data
        self.assertEqual([q["id"] for q in queue], [self.bad.id])
        self.assertEqual(queue[0]["reports"][0]["reason"], "abusive")

        h = self.as_(self.olivia).post(f"/api/comments/{self.bad.id}/hide/", {"reason": "abuse"}, format="json")
        self.assertEqual(h.status_code, 200)
        self.assertEqual(self.as_(self.olivia).get(f"/api/groups/{self.group.id}/moderation/").data, [])

        # Members see a placeholder; the thread (reply) survives.
        member_view = {c["id"]: c for c in self.as_(self.mike).get(f"/api/collections/{self.coll.id}/comments/").data}
        self.assertEqual(member_view[self.bad.id]["body"], "[This comment was hidden by a moderator]")
        self.assertNotIn("moderation", member_view[self.bad.id])
        self.assertEqual(member_view[self.reply.id]["parent"], self.bad.id)
        # Owner still sees the original + audit info.
        owner_view = {c["id"]: c for c in self.as_(self.olivia).get(f"/api/collections/{self.coll.id}/comments/").data}
        self.assertEqual(owner_view[self.bad.id]["body"], "offensive rant")
        self.assertEqual(owner_view[self.bad.id]["moderation"]["hidden_by"], "olivia")

        # Author can't edit a hidden comment to sneak it back.
        self.assertEqual(self.as_(self.mike).patch(f"/api/comments/{self.bad.id}/", {"body": "nice"},
                                                   format="json").status_code, 409)
        # Reversible.
        self.as_(self.olivia).post(f"/api/comments/{self.bad.id}/unhide/")
        self.bad.refresh_from_db()
        self.assertFalse(self.bad.is_hidden)

    def test_cannot_report_own_comment(self):
        self.assertEqual(self.as_(self.mike).post(f"/api/comments/{self.bad.id}/report/").status_code, 400)

    def test_site_admin_bulk_hide_in_django_admin(self):
        admin = User.objects.create_superuser("admin", "a@x.com", "pw")
        self.client.force_login(admin)
        resp = self.client.post("/admin/collab/comment/", {
            "action": "hide_comments", "_selected_action": [self.bad.id]}, follow=True)
        self.assertEqual(resp.status_code, 200)
        self.bad.refresh_from_db()
        self.assertTrue(self.bad.is_hidden)
        self.assertEqual(self.bad.hidden_by, admin)


class AuthorDeleteErasureTests(GroupFixture):
    """Deleting your comment erases its text, unless it's under review."""

    def setUp(self):
        super().setUp()
        self.rita = make_user("rita")
        Membership.objects.create(group=self.group, user=self.rita)
        self.bad = Comment.objects.create(collection=self.coll, author=self.mike, body="offensive rant")
        self.reply = Comment.objects.create(collection=self.coll, author=self.olivia,
                                            body="please don't", parent=self.bad)

    def delete_as_mike(self):
        self.assertEqual(self.as_(self.mike).delete(f"/api/comments/{self.bad.id}/").status_code, 204)
        self.bad.refresh_from_db()

    def thread(self, user):
        return {c["id"]: c for c in self.as_(user).get(f"/api/collections/{self.coll.id}/comments/").data}

    def test_unreported_delete_erases_text_but_keeps_thread(self):
        self.delete_as_mike()
        self.assertEqual(self.bad.body, "", "text must be gone from the database")
        for user in (self.mike, self.olivia):  # even the owner can't see it
            t = self.thread(user)
            self.assertEqual(t[self.bad.id]["body"], "[deleted]")
            self.assertEqual(t[self.reply.id]["parent"], self.bad.id, "reply keeps its place")

    def test_reported_delete_is_kept_for_review(self):
        self.as_(self.rita).post(f"/api/comments/{self.bad.id}/report/", {"reason": "abuse"}, format="json")
        self.delete_as_mike()
        self.assertEqual(self.bad.body, "offensive rant", "kept: deleting must not escape moderation")
        self.assertEqual(self.thread(self.rita)[self.bad.id]["body"], "[deleted]")  # members: gone
        queue = self.as_(self.olivia).get(f"/api/groups/{self.group.id}/moderation/").data
        self.assertEqual(queue[0]["body"], "offensive rant")  # owner can still review it
        self.assertTrue(queue[0]["moderation"]["deleted_by_author"])

    def test_dismissing_reports_then_erases_it(self):
        self.as_(self.rita).post(f"/api/comments/{self.bad.id}/report/", {"reason": "abuse"}, format="json")
        self.delete_as_mike()
        self.as_(self.olivia).post(f"/api/comments/{self.bad.id}/dismiss_reports/")
        self.bad.refresh_from_db()
        self.assertEqual(self.bad.body, "")

    def test_hiding_keeps_it_as_evidence(self):
        self.as_(self.rita).post(f"/api/comments/{self.bad.id}/report/", {"reason": "abuse"}, format="json")
        self.delete_as_mike()
        self.as_(self.olivia).post(f"/api/comments/{self.bad.id}/hide/", {"reason": "abuse"}, format="json")
        self.bad.refresh_from_db()
        self.assertEqual((self.bad.body, self.bad.is_hidden), ("offensive rant", True))

    def test_cannot_report_a_deleted_comment(self):
        self.delete_as_mike()
        resp = self.as_(self.rita).post(f"/api/comments/{self.bad.id}/report/", {"reason": "x"}, format="json")
        self.assertEqual(resp.status_code, 409)

    def test_migration_erases_previously_deleted_text(self):
        import importlib
        from django.apps import apps as global_apps
        mig = importlib.import_module("collab.migrations.0002_erase_deleted_comment_text")
        old_deleted = Comment.objects.create(collection=self.coll, author=self.mike, body="old", is_deleted=True)
        under_review = Comment.objects.create(collection=self.coll, author=self.mike, body="review me", is_deleted=True)
        under_review.reports.create(reporter=self.rita, reason="x")
        mig.erase_deleted_text(global_apps, None)
        old_deleted.refresh_from_db(); under_review.refresh_from_db()
        self.assertEqual((old_deleted.body, under_review.body), ("", "review me"))
