#!/usr/bin/env python3
"""Collect one PR's current head, paginated feedback and checks. Read-only."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repo', help='owner/repository')
    parser.add_argument('number', type=int)
    parser.add_argument('--output', type=Path, help='Store full evidence; stdout stays compact')
    parser.add_argument('--wait', type=int, metavar='SECONDS', help='Wait for one pinned head; print one state')
    parser.add_argument('--head', help='Require this exact PR head')
    args = parser.parse_args()
    try:
        if not re.fullmatch(r'[\w.-]+/[\w.-]+', args.repo) or args.number <= 0:
            raise ValueError('Use owner/repository and a positive PR number')
        if args.wait is not None:
            if not 1 <= args.wait <= 1800:
                raise ValueError('Wait must be between 1 and 1800 seconds')
            print(wait_review(args.repo, args.number, args.wait, args.head))
            return 0
        result = snapshot(args.repo, args.number, args.head)
        if args.output:
            args.output.write_text(json.dumps(result, indent=2) + '\n')
        summary = result['summary']
        summary['evidence'] = str(args.output.resolve()) if args.output else None
        print(json.dumps(summary, indent=2))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({'status': 'blocked', 'error': str(error)}), file=sys.stderr)
        return 2


def gh(*args):
    process = subprocess.run(['gh', *args], capture_output=True, text=True, timeout=60, check=False)
    if process.returncode:
        raise ValueError(process.stderr.strip())
    return json.loads(process.stdout)


def pages(endpoint, field=None):
    values = gh('api', '--paginate', '--slurp', endpoint)
    return [item for page in values for item in (page[field] if field else page)]


def light_snapshot(repo, number):
    root = f'repos/{repo}'
    pr = gh('api', f'{root}/pulls/{number}')
    comments = pages(f'{root}/issues/{number}/comments?per_page=100')
    reviews = pages(f'{root}/pulls/{number}/reviews?per_page=100')
    return pr, comments, reviews


def review_state(repo, pr, comments, reviews):
    if pr['state'].lower() != 'open':
        return 'closed'
    head = pr['head']['sha']
    if repo == 'ente/ente':
        matching = [c for c in comments if c['user']['login'] == 'github-actions[bot]'
                    and c['body'].startswith('## Codex review\n')
                    and f'/commit/{head})' in c['body']]
        if not matching:
            return 'waiting'
        return 'failed' if 'No completed review is available.' in matching[-1]['body'] else 'completed'

    def bot(row):
        return row['user']['login'].startswith('chatgpt-codex-connector')

    pattern = r'Completed\*\* <relative-time datetime="[^"]+">[^|]*\| `([0-9a-f]+)`'
    completed = [match.group(1) for c in comments if bot(c)
                 for match in [re.search(pattern, c['body'])] if match]
    if not completed or len(completed[-1]) < 7 or not head.startswith(completed[-1]):
        return 'waiting'
    return 'feedback' if any(bot(r) and r.get('commit_id') == head for r in reviews) else 'approved'


def threads(repo, number):
    owner, name = repo.split('/')
    query = '''query($owner:String!,$name:String!,$number:Int!,$after:String){
      repository(owner:$owner,name:$name){pullRequest(number:$number){
        reviewThreads(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{
          id isResolved isOutdated path line
          comments(first:100){pageInfo{hasNextPage} nodes{databaseId author{login} body url}}
        }}
      }}
    }'''
    result = []
    cursor = None
    while True:
        args = ['api', 'graphql', '-f', f'query={query}', '-f', f'owner={owner}',
                '-f', f'name={name}', '-F', f'number={number}']
        if cursor:
            args += ['-f', f'after={cursor}']
        response = gh(*args)
        if response.get('errors'):
            raise ValueError('GitHub review-thread query did not complete')
        connection = response['data']['repository']['pullRequest']['reviewThreads']
        for row in connection['nodes']:
            if row['comments']['pageInfo']['hasNextPage']:
                raise ValueError(f'Thread {row["id"]} exceeds 100 comments; paginate it before judging feedback')
            result.append(row)
        if not connection['pageInfo']['hasNextPage']:
            return result
        cursor = connection['pageInfo']['endCursor']


def snapshot(repo, number, expected_head=None):
    pr, comments, reviews = light_snapshot(repo, number)
    head = pr['head']['sha']
    if expected_head and head != expected_head:
        raise ValueError('PR head changed; collect and review the new snapshot')
    root = f'repos/{repo}'
    with ThreadPoolExecutor(max_workers=4) as pool:
        files = pool.submit(pages, f'{root}/pulls/{number}/files?per_page=100')
        checks = pool.submit(pages, f'{root}/commits/{head}/check-runs?per_page=100', 'check_runs')
        statuses = pool.submit(pages, f'{root}/commits/{head}/statuses?per_page=100')
        review_threads = pool.submit(threads, repo, number)
        files, checks, statuses, review_threads = files.result(), checks.result(), statuses.result(), review_threads.result()
    if len(files) != pr['changed_files']:
        raise ValueError('Changed-file listing is incomplete; do not claim scope coverage')
    latest = gh('api', f'{root}/pulls/{number}')
    if latest['head']['sha'] != head or latest['base']['sha'] != pr['base']['sha']:
        raise ValueError('PR head/base moved during collection; recollect once')
    if latest['title'] != pr['title'] or latest['body'] != pr['body']:
        raise ValueError('PR metadata changed during collection; recollect once')
    migrations = []
    for file in files:
        match = re.match(r'server/migrations/(\d+)', file['filename'])
        if match:
            version = match.group(1)
            migrations.append({'path': file['filename'], 'version': version,
                               'mentioned_in_body': bool(re.search(rf'(?<!\d){version}(?!\d)', pr['body'] or ''))})
    state = review_state(repo, pr, comments, reviews)
    latest_statuses = {}
    for status in statuses:
        latest_statuses.setdefault(status['context'], status['state'])
    summary = {
        'status': 'collected', 'url': pr['html_url'], 'title': pr['title'],
        'head': head, 'head_repo': pr['head']['repo']['full_name'], 'head_branch': pr['head']['ref'],
        'base': pr['base']['sha'], 'base_branch': pr['base']['ref'],
        'changed_files': len(files), 'surfaces': sorted({f['filename'].split('/')[0] for f in files}),
        'migrations': migrations, 'automated_review': state,
        'unresolved_threads': sum(not t['isResolved'] for t in review_threads),
        'checks': dict(Counter(c['conclusion'] or c['status'] for c in checks)),
        'checks_needing_attention': [
            {'name': c['name'], 'status': c['status'], 'conclusion': c['conclusion']}
            for c in checks if c['status'] != 'completed' or c['conclusion'] not in ('success', 'skipped', 'neutral')
        ],
        'commit_statuses': latest_statuses,
        'metadata_review': 'Compare title/body with the diff and decisions; collection is not semantic approval',
    }
    return {'summary': summary, 'pr': pr, 'files': files, 'comments': comments,
            'reviews': reviews, 'threads': review_threads, 'checks': checks, 'statuses': statuses}


def wait_review(repo, number, seconds, expected_head=None):
    deadline = time.monotonic() + seconds
    while True:
        pr, comments, reviews = light_snapshot(repo, number)
        head = pr['head']['sha']
        if expected_head is not None and head != expected_head:
            return 'head-changed'
        expected_head = head
        state = review_state(repo, pr, comments, reviews)
        if state != 'waiting':
            latest = gh('api', f'repos/{repo}/pulls/{number}')
            if latest['head']['sha'] != expected_head:
                return 'head-changed'
            if latest['state'].lower() != 'open':
                return 'closed'
            return state
        remaining = deadline - time.monotonic()
        if remaining <= 1:
            return 'timeout'
        time.sleep(min(300, remaining))


if __name__ == '__main__':
    sys.exit(main())
