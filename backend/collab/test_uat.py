"""
User Acceptance Tests (UATs) for PaperMind's content workflows.

Each class is one UAT from docs/UAT.md, written as Given / When / Then from
the user's point of view and driven only through the public API (the same
calls the React frontend makes). Run:

    python manage.py test collab.test_uat -v 2

Cast: olivia = group owner, mike = member, rita = member, eve = not in the group.
"""
from django.test import override_settings
from rest_framework.test import APITestCase

from core.models import Paper
from core.tests.helpers import TempMediaMixin, make_user, pdf_upload

from .models import Collection, Comment, Membership, ResearchGroup


class UATBase(TempMediaMixin, APITestCase):
    def setUp(self):
        self.olivia, self.mike, self.rita, self.eve = (make_user(n) for n in ("olivia", "mike", "rita", "eve"))
        self.group = ResearchGroup.objects.create(name="NLP Lab", created_by=self.olivia)
        Membership.objects.create(group=self.group, user=self.olivia, role="owner")
        Membership.objects.create(group=self.group, user=self.mike)
        Membership.objects.create(group=self.group, user=self.rita)
        self.coll = Collection.objects.create(group=self.group, name="RAG lit review", created_by=self.olivia)
        self.base = f"/api/collections/{self.coll.id}"

    def as_(self, user):
        self.client.force_authenticate(user)
        return self.client

    def thread(self, user, **params):
        return {c["id"]: c for c in self.as_(user).get(f"{self.base}/comments/", params).data}


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
class UAT01_PublishAPaperToTheGroup(UATBase):
    """
    UAT-01  Paper authoring workflow: upload -> processed -> published to a collection.
    Given  Mike is a member of "NLP Lab"
    When   he uploads a PDF, waits until it is Ready, and shares it into "RAG lit review"
    Then   every member sees it published (title, owner, summary) and can open the PDF,
           an outsider cannot, and unsharing unpublishes it.
    """
    def test_uat01(self):
        mike = self.as_(self.mike)
        with self.captureOnCommitCallbacks(execute=True):
            up = mike.post("/api/papers/", {"title": "Dense Passage Retrieval",
                                            "file": pdf_upload(pages=["Dense retrieval beats BM25 on open QA."])},
                           format="multipart")
        self.assertEqual(up.status_code, 201)
        self.assertEqual(up.data["status"], "queued")                       # draft: being processed
        pid = up.data["id"]
        self.assertEqual(mike.get(f"/api/papers/{pid}/status/").data["status"], "ready")  # processed

        # Not yet published: other members can't see it anywhere.
        self.assertEqual(self.as_(self.rita).get(f"{self.base}/papers/").data, [])

        pub = self.as_(self.mike).post(f"{self.base}/papers/", {"paper_id": pid}, format="json")
        self.assertEqual(pub.status_code, 201)                                # published

        listed = self.as_(self.rita).get(f"{self.base}/papers/").data
        self.assertEqual([(p["title"], p["owner"]) for p in listed], [("Dense Passage Retrieval", "mike")])
        self.assertIn("Dense retrieval", listed[0]["summary"])
        self.assertEqual(self.as_(self.rita).get(f"{self.base}/papers/{pid}/file/").status_code, 200)
        self.assertEqual(self.as_(self.eve).get(f"{self.base}/papers/").status_code, 404)

        self.assertEqual(self.as_(self.mike).delete(f"{self.base}/papers/{pid}/").status_code, 204)  # unpublish
        self.assertEqual(self.as_(self.rita).get(f"{self.base}/papers/").data, [])
        self.assertTrue(Paper.objects.filter(pk=pid).exists(), "unpublishing never deletes the owner's paper")


class UAT02_AskAndAnswerAQuestion(UATBase):
    """
    UAT-02  Q&A forum workflow.
    Given  members of "NLP Lab" are reviewing a collection
    When   Mike asks a question, Rita and Olivia answer, and Mike accepts Rita's answer
    Then   the question shows as answered with Rita's reply accepted; only the asker
           or the owner can accept; replies can't be questions; and the Q&A filter
           lists only questions and their answers.
    """
    def test_uat02(self):
        q = self.as_(self.mike).post(f"{self.base}/comments/",
                                     {"body": "Which papers evaluate on Natural Questions?", "is_question": True},
                                     format="json")
        self.assertEqual(q.status_code, 201)
        self.assertTrue(q.data["is_question"])
        qid = q.data["id"]
        a1 = self.as_(self.rita).post(f"{self.base}/comments/", {"body": "DPR and RAG both do.", "parent": qid},
                                      format="json").data["id"]
        self.as_(self.olivia).post(f"{self.base}/comments/", {"body": "Also FiD.", "parent": qid}, format="json")
        self.as_(self.olivia).post(f"{self.base}/comments/", {"body": "Unrelated chat"}, format="json")

        # A reply can't itself be a question.
        bad = self.as_(self.rita).post(f"{self.base}/comments/", {"body": "?", "parent": qid, "is_question": True},
                                       format="json")
        self.assertEqual(bad.status_code, 400)

        # Rita (not the asker, not the owner) can't accept.
        self.assertEqual(self.as_(self.rita).post(f"/api/comments/{qid}/accept/", {"answer_id": a1},
                                                  format="json").status_code, 403)
        # Mike (the asker) accepts Rita's answer.
        acc = self.as_(self.mike).post(f"/api/comments/{qid}/accept/", {"answer_id": a1}, format="json")
        self.assertEqual((acc.status_code, acc.data["accepted_answer"]), (200, a1))

        qa = self.thread(self.rita, questions=1)
        self.assertEqual(qa[qid]["accepted_answer"], a1)
        self.assertNotIn("Unrelated chat", [c["body"] for c in qa.values()], "Q&A view shows only Q&A")

        # If the accepted answer is hidden by a moderator, it's no longer "accepted".
        self.as_(self.olivia).post(f"/api/comments/{a1}/hide/", {"reason": "wrong"}, format="json")
        self.assertIsNone(Comment.objects.get(pk=qid).accepted_answer)


class UAT03_ReportAndHideABadComment(UATBase):
    """
    UAT-03  Moderation workflow.
    Given  Mike posts an abusive comment in the collection
    When   Rita reports it and Olivia (owner) hides it from her moderation queue
    Then   members see a placeholder instead of the text, the owner still sees the
           original with the reason, and the queue is empty again.
    """
    def test_uat03(self):
        bad = self.as_(self.mike).post(f"{self.base}/comments/", {"body": "this review is garbage"},
                                       format="json").data["id"]
        self.assertEqual(self.as_(self.rita).post(f"/api/comments/{bad}/report/", {"reason": "abusive"},
                                                  format="json").status_code, 201)
        queue = self.as_(self.olivia).get(f"/api/groups/{self.group.id}/moderation/").data
        self.assertEqual([c["id"] for c in queue], [bad])
        self.as_(self.olivia).post(f"/api/comments/{bad}/hide/", {"reason": "abuse"}, format="json")

        self.assertEqual(self.thread(self.rita)[bad]["body"], "[This comment was hidden by a moderator]")
        owner_view = self.thread(self.olivia)[bad]
        self.assertEqual((owner_view["body"], owner_view["moderation"]["hidden_reason"]),
                         ("this review is garbage", "abuse"))
        self.assertEqual(self.as_(self.olivia).get(f"/api/groups/{self.group.id}/moderation/").data, [])


class UAT04_EditHistory(UATBase):
    """
    UAT-04  Versioning of comments (full history).
    Given  Mike posted a comment
    When   he edits it twice
    Then   everyone sees the latest text marked as edited; Mike and the owner can
           see all 3 versions in order; other members cannot see the history.
    """
    def test_uat04(self):
        cid = self.as_(self.mike).post(f"{self.base}/comments/", {"body": "v1: DPR uses BM25"},
                                       format="json").data["id"]
        self.as_(self.mike).patch(f"/api/comments/{cid}/", {"body": "v2: DPR beats BM25"}, format="json")
        self.as_(self.mike).patch(f"/api/comments/{cid}/", {"body": "v3: DPR beats BM25 on NQ"}, format="json")

        seen = self.thread(self.rita)[cid]
        self.assertEqual(seen["body"], "v3: DPR beats BM25 on NQ")
        self.assertIsNotNone(seen["edited_at"])
        self.assertEqual(seen["version_count"], 2)

        for viewer in (self.mike, self.olivia):
            hist = self.as_(viewer).get(f"/api/comments/{cid}/history/")
            self.assertEqual(hist.status_code, 200)
            self.assertEqual([v["body"] for v in hist.data["versions"]],
                             ["v1: DPR uses BM25", "v2: DPR beats BM25", "v3: DPR beats BM25 on NQ"])
        self.assertEqual(self.as_(self.rita).get(f"/api/comments/{cid}/history/").status_code, 403)
        self.assertEqual(self.as_(self.eve).get(f"/api/comments/{cid}/history/").status_code, 404)

        # Deleting erases the text AND its history (privacy).
        self.as_(self.mike).delete(f"/api/comments/{cid}/")
        self.assertEqual(Comment.objects.get(pk=cid).versions.count(), 0)


class UAT05_RenameACollection(UATBase):
    """
    UAT-05  Versioning of collections (current version + last editor).
    Given  Olivia created the collection "RAG lit review"
    When   she renames it
    Then   members see the new name and who changed it last, and when.
    """
    def test_uat05(self):
        r = self.as_(self.olivia).patch(f"{self.base}/", {"name": "RAG & dense retrieval review"}, format="json")
        self.assertEqual(r.status_code, 200)
        seen = self.as_(self.mike).get(f"{self.base}/").data
        self.assertEqual((seen["name"], seen["updated_by"]), ("RAG & dense retrieval review", "olivia"))
        self.assertIsNotNone(seen["updated_at"])
        # A member who didn't create it can't rename it.
        self.assertEqual(self.as_(self.mike).patch(f"{self.base}/", {"name": "x"}, format="json").status_code, 403)
