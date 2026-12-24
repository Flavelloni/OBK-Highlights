import unittest

from pipeline.run import choose_proposals


class SelectionLimitTests(unittest.TestCase):
    def proposals(self):
        return [({}, dict(time=i * 20, score=100 - i)) for i in range(12)]

    def test_review_keeps_more_than_five_qualifying_shots_even_with_old_config(self):
        rows = choose_proposals(self.proposals(), {'maxHighlightsPerMatch': 5}, for_review=True)
        self.assertEqual(len(rows), 12)

    def test_automatic_selection_keeps_its_configured_limit(self):
        rows = choose_proposals(self.proposals(), {'maxHighlightsPerMatch': 5})
        self.assertEqual([pot['time'] for _, pot in rows], [0, 20, 40, 60, 80])

    def test_unlimited_review_still_deduplicates_overlapping_pot_events(self):
        proposals = self.proposals() + [({}, dict(time=21, score=200))]
        rows = choose_proposals(proposals, {'maxHighlightsPerMatch': 5}, for_review=True)
        self.assertEqual(len(rows), 12)
        self.assertIn(21, [pot['time'] for _, pot in rows])
        self.assertNotIn(20, [pot['time'] for _, pot in rows])
