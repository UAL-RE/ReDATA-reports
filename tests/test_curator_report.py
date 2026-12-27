from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import call, patch

from packages.trello_reports.run import curator_report as report


def card(number, published=True):
    fields = [
        SimpleNamespace(name='published_date', value='2025-01-01T00:00:00Z'),
        SimpleNamespace(name='reviewer_1', value='alex'),
    ] if published else []
    return SimpleNamespace(id=str(number), board_id='board', custom_fields=fields, plugin_data=[])


class TestCuratorReport(TestCase):
    def setUp(self):
        client = self.enterContext(patch.object(report, 'TrelloClient'))
        self.enterContext(patch.object(report, 'tc', None))
        self.enterContext(patch.dict('os.environ', API_TRELLO_KEY='key', API_TRELLO_TOKEN='token', TRELLO_BOARD_ID='board'))
        self.board = client.return_value.get_board.return_value
        self.board.all_members.return_value = [SimpleNamespace(username='alex', id='abc')]
        self.output = StringIO()

    def run_report(self, *pages):
        self.board.get_cards.side_effect = pages
        with redirect_stdout(self.output):
            return report.run(SimpleNamespace(outfile=None, units='H', sync_to_dashboard=False))

    def test_short_page(self):
        rows = self.run_report([card(2), card(1, published=False)])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['total_items'], 1)
        self.board.get_cards.assert_called_once()

    def test_exactly_one_thousand_cards(self):
        page = [card(i, published=i == 1) for i in range(1000, 0, -1)]
        rows = self.run_report(page, [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['total_items'], 1)
        self.assertEqual(self.board.get_cards.call_count, 2)

    def test_published_cards_on_both_sides_of_the_limit(self):
        page = [card(i, published=i == 1001) for i in range(1001, 1, -1)]
        rows = self.run_report(page, [card(1)])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['total_items'], 2)
        self.assertIn('out of 1001 fetched', self.output.getvalue())

    def test_multiple_pages_preserve_filters_and_count_each_card_once(self):
        query = {'customFieldItems': 'true', 'sort': '-id', 'limit': '2'}
        with patch.object(report.f, 'get_cardlist_filter', return_value={'query': query.copy(), 'description': ''}):
            rows = self.run_report([card(4), card(3)], [card(3), card(2, published=False)], [card(1)])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['total_items'], 3)
        self.assertEqual(self.board.get_cards.call_args_list, [
            call(filters=query),
            call(filters={**query, 'before': '3'}),
            call(filters={**query, 'before': '2'}),
        ])

    def test_repeated_page_aborts(self):
        page = [card(i, published=False) for i in range(1000, 0, -1)]
        self.assertEqual(self.run_report(page, page), {})
        self.assertIn('did not advance', self.output.getvalue())

    def test_failed_next_page_does_not_return_partial_totals(self):
        page = [card(i, published=i == 1) for i in range(1000, 0, -1)]
        self.assertEqual(self.run_report(page, RuntimeError('request failed')), {})
        self.assertIn('request failed', self.output.getvalue())

    def test_empty_board(self):
        self.assertEqual(self.run_report([]), [])
        self.board.get_cards.assert_called_once()
