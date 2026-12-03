import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import merge_gate as gate


HEAD, BASE = "a" * 40, "b" * 40


def review(identifier, login, state="APPROVED", sha=HEAD, user_type="User"):
    return dict(id=identifier, user=dict(login=login, type=user_type), state=state, commit_id=sha)


class MergeGateTests(unittest.TestCase):
    def setUp(self):
        completed = dict(head_sha=HEAD, status="completed", conclusion="success")
        self.guardian = dict(completed, app={"id": 46505}, name="GitGuardian Security Checks")
        self.windows = dict(completed, app={"id": 15368}, name="Filo Windows tests",
                            details_url="https://github.com/downloads-organizer-team/Filo/actions/runs/1/job/2")
        self.run = dict(path=gate.WORKFLOW, event="pull_request", head_sha=HEAD, conclusion="success",
                        pull_requests=[{"number": 3, "base": {"sha": BASE}}])

    def check(self, rows):
        return gate.check_results(rows, 3, HEAD, BASE, lambda _id: self.run)

    def test_human_write_access_and_review_for_current_head(self):
        def approved(rows):
            return gate.team_approval(rows, "author", HEAD, {"reviewer","maintainer"}.__contains__)
        self.assertTrue(approved([review(1, "reviewer"), review(2, "reviewer", "COMMENTED")]))
        for rows in [
            [], [review(1, "author")], [review(1, "reader")], [review(1, "reviewer", user_type="Bot")],
            [review(1, "reviewer", sha=BASE)], [review(1, "reviewer"), review(2, "reviewer", "DISMISSED")],
            [review(2, "maintainer", "CHANGES_REQUESTED"), review(1, "reviewer")],
        ]:
            with self.subTest(rows=rows):
                self.assertFalse(approved(rows))

    def test_requires_official_guardian_success_on_reviewed_commit(self):
        self.assertEqual(self.check([self.guardian, self.windows]), [])
        for invalid in [None, dict(self.guardian, app={"id": 15368}), dict(self.guardian, head_sha=BASE),
                        dict(self.guardian, name="Unrelated"), dict(self.guardian, conclusion="neutral"),
                        dict(self.guardian, conclusion="failure"), dict(self.guardian, status="in_progress")]:
            rows = [self.windows] if invalid is None else [self.windows, invalid]
            self.assertTrue(self.check(rows))

    def test_same_job_name_from_another_workflow_or_base_does_not_qualify(self):
        for changes in [
            {"path": ".github/workflows/unrelated.yml"}, {"event": "push"}, {"head_sha": BASE},
            {"pull_requests": []}, {"pull_requests": [{"number": 3, "base": {"sha": "c" * 40}}]},
        ]:
            with patch.dict(self.run, changes):
                self.assertTrue(self.check([self.guardian, self.windows]))

    def test_fork_run_uses_trusted_workflow_title_when_associations_are_empty(self):
        with patch.dict(self.run, pull_requests=[], display_title=f"Filo PR 3 / {BASE} / {HEAD}"):
            self.assertEqual(self.check([self.guardian, self.windows]), [])

    def test_missing_windows_or_pending_required_check(self):
        self.assertTrue(self.check([self.guardian]))
        response = SimpleNamespace(returncode=8, stdout='[{"name":"test","bucket":"pending"}]', stderr="")
        with patch.object(gate, "command", return_value=response):
            self.assertEqual(gate.required_checks(3), ["test"])
        absent = SimpleNamespace(returncode=1, stdout="", stderr="no checks reported on the 'feature' branch")
        with patch.object(gate, "command", return_value=absent):
            self.assertTrue(gate.required_checks(3))
        denied = SimpleNamespace(returncode=1, stdout="", stderr="GraphQL permission denied")
        with patch.object(gate, "command", return_value=denied), self.assertRaises(ValueError):
            gate.required_checks(3)

    def test_closed_or_superseded_pr_stops_before_any_secondary_query(self):
        pr = dict(state="open", base={"ref":"main", "sha":BASE}, head={"sha":"c"*40})
        with patch.object(gate, "api", return_value=pr), patch.object(gate, "pages") as pages:
            self.assertTrue(gate.gate(3, HEAD, BASE))
            pages.assert_not_called()


if __name__ == "__main__":
    unittest.main()
