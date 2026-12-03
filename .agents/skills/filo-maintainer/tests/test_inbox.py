import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import github_inbox
import inbox


def issue(number=1):
    return dict(kind="issue", number=number, title="Keep unchecked files", body="Review a copy",
                labels=[], feedback=[])


def pull():
    return dict(issue(2), kind="pr", head="a" * 40, base="b" * 40, draft=True)


class InboxTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "state.db"
        self.db = inbox.connect(self.path)
        self.addCleanup(self.db.close)
        self.counter = 0

    def sync(self, *items, actor=""):
        self.counter += 1
        snapshot = dict(repository=github_inbox.REPOSITORY, complete=True, items=items)
        inbox.sync(self.db, snapshot, self.counter, actor)

    def test_implementation_handoff_survives_restart_and_idle_polls(self):
        self.sync(issue())
        job = inbox.claim(self.db, 1, 1)
        for stage in ("planned", "built", "verified", "finished"):
            inbox.record(self.db, 1, 1, job["owner"], stage, f"Evidence at {stage}")
        self.sync(issue())
        other = inbox.connect(self.path)
        self.addCleanup(other.close)
        self.assertEqual(inbox.pending(other), [])
        self.assertEqual(other.execute("SELECT COUNT(*) FROM notes").fetchone()[0], 4)

    def test_new_head_cancels_old_worker_and_preserves_handoff(self):
        before = pull()
        self.sync(before)
        job = inbox.claim(self.db, 2, 1)
        inbox.record(self.db, 2, 1, job["owner"], "reviewing", "Checked base and head")
        self.sync(dict(before, head="c" * 40))
        with self.assertRaises(ValueError):
            inbox.record(self.db, 2, 1, job["owner"], "verified", "Result for old head")
        current = inbox.claim(self.db, 2, 2)
        self.assertEqual(current["stage"], "new")
        self.assertEqual(current["history"][0]["note"], "Checked base and head")

    def test_only_marked_posts_by_verified_actor_are_ignored(self):
        item = issue()
        self.sync(item, actor="team-agent")
        job = inbox.claim(self.db, 1, 1)
        inbox.record(self.db, 1, 1, job["owner"], "waiting", "Which Windows version?")
        comment = dict(id="comment/18", author="Team-Agent",
                       body="<!-- filo-maintainer:issue-1-v1 -->\nQuestion", state="", commit="")
        item["feedback"].append(comment)
        self.sync(item, actor="team-agent")
        self.assertEqual(inbox.pending(self.db), [])
        item["feedback"].append(dict(comment, author="reporter", id="comment/19", body="Windows 11"))
        self.sync(item, actor="team-agent")
        self.assertEqual(inbox.pending(self.db)[0]["version"], 2)
        item["feedback"][1]["body"] = comment["body"]
        self.sync(item, actor="team-agent")
        self.assertEqual(inbox.pending(self.db)[0]["version"], 3)
        item["feedback"].reverse()
        self.sync(item, actor="team-agent")
        self.assertEqual(inbox.pending(self.db)[0]["version"], 3)

    def test_closed_then_reopened_item_can_be_claimed_again(self):
        self.sync(issue())
        job = inbox.claim(self.db, 1, 1)
        self.sync()
        with self.assertRaises(ValueError):
            inbox.record(self.db, 1, 1, job["owner"], "finished", "Stale decision")
        self.sync(issue())
        self.assertEqual(inbox.pending(self.db)[0]["version"], 2)

    def test_ci_is_polled_after_review_without_repeating_the_review(self):
        self.sync(pull())
        job = inbox.claim(self.db, 2, 1)
        for stage in ("reviewing", "verified", "awaiting_merge"):
            inbox.record(self.db, 2, 1, job["owner"], stage, "Reviewed acceptance conditions")
        self.sync(pull())
        self.assertEqual(inbox.pending(self.db), [])
        self.assertEqual(inbox.merge_candidates(self.db), [{"number": 2, "base": "b"*40, "head": "a"*40}])
        self.sync(dict(pull(), head="c"*40))
        self.assertEqual(inbox.merge_candidates(self.db), [])
        self.assertEqual(inbox.pending(self.db)[0]["version"], 2)

    def test_incomplete_invalid_and_stale_snapshots_leave_work_intact(self):
        self.sync(issue())
        for snapshot, stamp in (
            (dict(repository=github_inbox.REPOSITORY, complete=False, items=[]), 5),
            (dict(repository="someone/else", complete=True, items=[]), 5),
            (dict(repository=github_inbox.REPOSITORY, complete=True, items=[issue(), issue()]), 5),
            (dict(repository=github_inbox.REPOSITORY, complete=True, items=[]), 0),
        ):
            with self.assertRaises(ValueError):
                inbox.sync(self.db, snapshot, stamp)
            self.assertEqual(inbox.pending(self.db)[0]["number"], 1)

    def test_crash_expiry_and_explicit_release_keep_only_one_worker(self):
        self.sync(issue())
        with patch.object(inbox.time, "time", return_value=100):
            first = inbox.claim(self.db, 1, 1)
            inbox.record(self.db, 1, 1, first["owner"], "planned", "Implement on topic branch")
            with self.assertRaises(ValueError):
                inbox.claim(self.db, 1, 1)
        with patch.object(inbox.time, "time", return_value=101 + inbox.LEASE_SECONDS):
            second = inbox.claim(self.db, 1, 1)
            self.assertEqual(second["stage"], "planned")
            with self.assertRaises(ValueError):
                inbox.record(self.db, 1, 1, first["owner"], "built", "Late result")
            inbox.record(self.db, 1, 1, second["owner"], "release", "Temporary tool failure")
            self.assertEqual(inbox.pending(self.db)[0]["stage"], "planned")

    def test_waiting_can_resume_after_a_chat_reply(self):
        self.sync(issue())
        job = inbox.claim(self.db, 1, 1)
        inbox.record(self.db, 1, 1, job["owner"], "waiting", "Need expected result")
        with self.assertRaises(ValueError):
            inbox.claim(self.db, 1, 1)
        resumed = inbox.claim(self.db, 1, 1, resume=True)
        self.assertEqual(resumed["stage"], "new")
        with self.assertRaises(ValueError):
            inbox.record(self.db, 1, 1, resumed["owner"], "verified", "No implementation")

    def test_rest_reads_all_pages_and_review_channels(self):
        api_issue = {"number": 1, "comments": 0, "title": "Sample", "body": "", "labels": []}
        api_pr = dict(api_issue, number=101, comments=1, pull_request={})
        github_comment = {"id": 5, "user": {"login": "filo-reviewer"}, "body": "Please verify"}
        responses = {
            "/issues?state=open&per_page=100&page=1": [dict(api_issue, number=n) for n in range(1, 101)],
            "/issues?state=open&per_page=100&page=2": [api_pr],
            "/issues/101/comments?per_page=100&page=1": [github_comment],
            "/pulls/101": {"state": "open", "head": {"sha": "a"*40}, "base": {"sha": "b"*40}, "draft": False},
            "/pulls/101/reviews?per_page=100&page=1": [dict(github_comment, state="CHANGES_REQUESTED")],
            "/pulls/101/comments?per_page=100&page=1": [dict(github_comment, commit_id="a"*40)],
        }
        result = github_inbox.collect(responses.__getitem__)
        self.assertEqual(len(result["items"]), 101)
        last = inbox.normalize(result["items"][-1], "")
        self.assertEqual(last["head"], "a"*40)
        self.assertEqual({row["id"] for row in last["feedback"]}, {"comment/5", "review/5", "inline/5"})
        broken = copy.copy(responses)
        del broken["/issues?state=open&per_page=100&page=2"]
        with self.assertRaises(KeyError):
            github_inbox.collect(broken.__getitem__)


if __name__ == "__main__":
    unittest.main()
