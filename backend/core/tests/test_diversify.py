"""Asking several papers must not return passages from only one of them."""
from types import SimpleNamespace

from django.test import SimpleTestCase

from core.views import diversify


def hit(paper_id, score):
    return {"chunk": SimpleNamespace(paper_id=paper_id), "score": score}


class DiversifyTests(SimpleTestCase):
    def test_every_relevant_paper_gets_a_passage(self):
        # Paper 1 ("bikes") has the 5 best passages -- plain top-5 would be all bikes.
        pool = [hit(1, .28), hit(1, .26), hit(1, .26), hit(2, .24), hit(1, .22),
                hit(3, .20), hit(2, .19), hit(3, .18)]
        picked = diversify(pool)
        self.assertEqual({h["chunk"].paper_id for h in picked}, {1, 2, 3})

    def test_at_most_two_per_paper_and_eight_total(self):
        pool = [hit(p, 1 - i / 100) for i, p in enumerate([1] * 10 + list(range(2, 12)))]
        picked = diversify(pool)
        self.assertLessEqual(len(picked), 8)
        counts = {}
        for h in picked:
            counts[h["chunk"].paper_id] = counts.get(h["chunk"].paper_id, 0) + 1
        self.assertLessEqual(max(counts.values()), 2)

    def test_unrelated_paper_is_left_out(self):
        # A question clearly about paper 1: paper 2 scores far lower, so it stays out.
        pool = [hit(1, .70), hit(1, .65), hit(2, .20)]
        picked = diversify(pool)
        self.assertEqual({h["chunk"].paper_id for h in picked}, {1})

    def test_best_first_and_empty_pool(self):
        picked = diversify([hit(1, .5), hit(2, .45), hit(1, .4)])
        self.assertEqual([h["score"] for h in picked], [.5, .45, .4])
        self.assertEqual(diversify([]), [])
