import copy
import threading
import unittest
from unittest.mock import patch

import snapshot


HEAD = 'a' * 40
BASE = 'b' * 40
PR = {'state': 'open', 'head': {'sha': HEAD, 'ref': 'task', 'repo': {'full_name': 'owner/ente'}},
      'base': {'sha': BASE, 'ref': 'main'}, 'title': 'Task', 'body': 'Migration 170',
      'html_url': 'https://github.com/owner/ente/pull/1', 'changed_files': 1}


def comment(login, body):
    return {'user': {'login': login}, 'body': body}


class SnapshotTests(unittest.TestCase):
    def test_upstream_completion_is_not_fork_approval_and_stale_review_is_ignored(self):
        body = f'## Codex review\n\nCommit [aaaaaaa](https://github.com/ente/ente/commit/{HEAD})\n\nReview text'
        row = comment('github-actions[bot]', body)
        self.assertEqual(snapshot.review_state('ente/ente', PR, [row], []), 'completed')
        self.assertEqual(snapshot.review_state('ente/ente', PR, [comment('someone', body)], []), 'waiting')
        stale = comment('github-actions[bot]', body.replace(HEAD, BASE))
        self.assertEqual(snapshot.review_state('ente/ente', PR, [stale], []), 'waiting')
        failed = comment('github-actions[bot]', body + '\nNo completed review is available.')
        self.assertEqual(snapshot.review_state('ente/ente', PR, [failed], []), 'failed')

    def test_fork_completion_matches_head_and_preserves_feedback_gate(self):
        row = comment('chatgpt-codex-connector[bot]', '**Completed** <relative-time datetime="2026-12-01">now</relative-time> | `aaaaaaa`')
        self.assertEqual(snapshot.review_state('owner/ente', PR, [row], []), 'approved')
        review = {'user': row['user'], 'commit_id': HEAD}
        self.assertEqual(snapshot.review_state('owner/ente', PR, [row], [review]), 'feedback')
        newer = copy.deepcopy(PR)
        newer['head']['sha'] = BASE
        self.assertEqual(snapshot.review_state('owner/ente', newer, [row], [review]), 'waiting')

    def test_rest_and_graphql_pagination_keeps_later_feedback(self):
        with patch.object(snapshot, 'gh', return_value=[[{'id': 1}], [{'id': 2}]]) as gh:
            self.assertEqual(snapshot.pages('endpoint'), [{'id': 1}, {'id': 2}])
            self.assertIn('--paginate', gh.call_args.args)

        def response(id, more):
            return {'data': {'repository': {'pullRequest': {'reviewThreads': {
                'nodes': [{'id': id, 'comments': {'pageInfo': {'hasNextPage': False}}}],
                'pageInfo': {'hasNextPage': more, 'endCursor': 'cursor'},
            }}}}}

        with patch.object(snapshot, 'gh', side_effect=[response('first', True), response('second', False)]) as gh:
            self.assertEqual([r['id'] for r in snapshot.threads('owner/ente', 1)], ['first', 'second'])
            self.assertIn('after=cursor', gh.call_args.args)

    def test_incomplete_nested_thread_fails_instead_of_claiming_coverage(self):
        response = {'data': {'repository': {'pullRequest': {'reviewThreads': {
            'nodes': [{'id': 'large', 'comments': {'pageInfo': {'hasNextPage': True}}}],
            'pageInfo': {'hasNextPage': False},
        }}}}}
        with patch.object(snapshot, 'gh', return_value=response), self.assertRaisesRegex(ValueError, 'paginate'):
            snapshot.threads('owner/ente', 1)

    def fake_pages(self, endpoint, field=None):
        if '/files?' in endpoint:
            return [{'filename': 'server/migrations/170_task.up.sql'}]
        return []

    def test_snapshot_compares_metadata_and_rejects_head_drift(self):
        with patch.object(snapshot, 'light_snapshot', return_value=(PR, [], [])), \
                patch.object(snapshot, 'pages', side_effect=self.fake_pages), \
                patch.object(snapshot, 'threads', return_value=[]), \
                patch.object(snapshot, 'gh', return_value=copy.deepcopy(PR)):
            result = snapshot.snapshot('owner/ente', 1)
            self.assertTrue(result['summary']['migrations'][0]['mentioned_in_body'])
            self.assertEqual(result['summary']['head'], HEAD)
        changed = copy.deepcopy(PR)
        changed['head']['sha'] = BASE
        with patch.object(snapshot, 'light_snapshot', return_value=(PR, [], [])), \
                patch.object(snapshot, 'pages', side_effect=self.fake_pages), \
                patch.object(snapshot, 'threads', return_value=[]), \
                patch.object(snapshot, 'gh', return_value=changed), self.assertRaisesRegex(ValueError, 'moved'):
            snapshot.snapshot('owner/ente', 1)

    def test_wait_checks_immediately_then_every_five_minutes(self):
        for budget, expected in [(1, [0]), (1800, [0, 300, 600, 900, 1200, 1500, 1800])]:
            now = 0
            checks = []

            def advance(seconds):
                nonlocal now
                now += seconds

            def read(repo, number):
                checks.append(now)
                return PR, [], []

            with patch.object(snapshot, 'light_snapshot', side_effect=read), \
                    patch.object(snapshot.time, 'monotonic', side_effect=lambda: now), \
                    patch.object(snapshot.time, 'sleep', side_effect=advance):
                self.assertEqual(snapshot.wait_review('owner/ente', 1, budget, HEAD), 'timeout')
            self.assertEqual(checks, expected)

    def test_wait_stops_on_changed_head_without_triggering_review(self):
        changed = copy.deepcopy(PR)
        changed['head']['sha'] = BASE
        with patch.object(snapshot, 'light_snapshot', return_value=(changed, [], [])), \
                patch.object(snapshot.time, 'sleep') as sleep:
            self.assertEqual(snapshot.wait_review('owner/ente', 1, 1800, HEAD), 'head-changed')
            sleep.assert_not_called()

    def test_completion_marker_cannot_overtake_findings_collection(self):
        review_requested = threading.Event()
        completion_seen = threading.Event()
        row = comment('chatgpt-codex-connector[bot]', '**Completed** <relative-time datetime="2026-12-01">now</relative-time> | `aaaaaaa`')

        def paginated(endpoint, field=None):
            if '/comments?' in endpoint:
                review_requested.wait(0.1)
                completion_seen.set()
                return [row]
            review_requested.set()
            return [{'user': row['user'], 'commit_id': HEAD}] if completion_seen.is_set() else []

        with patch.object(snapshot, 'gh', return_value=PR), patch.object(snapshot, 'pages', side_effect=paginated):
            pr, comments, reviews = snapshot.light_snapshot('owner/ente', 1)
        self.assertEqual(snapshot.review_state('owner/ente', pr, comments, reviews), 'feedback')


if __name__ == '__main__':
    unittest.main()
