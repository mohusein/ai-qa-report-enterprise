import unittest
from copy import deepcopy
from transcript_hold_review import (apply_candidates, aggregate, branch_applicability,
                                    normalize_proposals, normalize_approvals, clarification_context)


class LocalHoldReviewTests(unittest.TestCase):
    def setUp(self):
        self.cid = 'DEBT_EMAIL'
        self.grade = {'program': 'DEBT', 'criteria': [
            {'criterion_id': self.cid, 'status': 'review_required', 'points': 1, 'points_earned': None},
            {'criterion_id': 'DEBT_RECORDED_LINE', 'status': 'pass', 'points': 1, 'points_earned': 1}],
            'review_flags': [{'criterion_id': 'GLOBAL_UNCERTAIN_ANSWER', 'status': 'review_required'}]}
        self.turns = [{'speaker_role': 'agent', 'speaker_id': 'A', 'ingestion_id': 1,
                       'recording_id': 'r', 'text': 'What would be a good email address for you?'}]
        self.proposal = {'criterion_id': self.cid, 'status': 'pass', 'points_earned': 1,
                         'evidence': [{'segment_index': 0, 'excerpt': self.turns[0]['text']}],
                         'rationale': 'The agent requested an email address.'}
        self.approvals = {self.cid: {'supported': True}}

    def test_optional_timestamp_and_historical_weight_preserved(self):
        original = deepcopy(self.grade)
        after, changes, blocked = apply_candidates(self.grade, [self.proposal], {}, self.turns, '', self.approvals)
        self.assertEqual(self.grade, original)
        self.assertEqual(len(changes), 1)
        self.assertEqual(blocked, {})
        self.assertEqual(after['criteria'][0]['points'], 1)
        self.assertEqual(after['criteria'][1], self.grade['criteria'][1])
        self.assertFalse(after['criteria'][0]['timestamp_verified'])
        scored = aggregate(self.grade, after, changes)
        self.assertEqual(scored['overall_status'], 'REVIEW_REQUIRED')
        self.assertEqual(scored['review_flags'][0]['criterion_id'], 'GLOBAL_UNCERTAIN_ANSWER')

    def test_semantic_rejection_keeps_hold(self):
        after, changes, blocked = apply_candidates(self.grade, [self.proposal], {}, self.turns, '', {})
        self.assertEqual(changes, [])
        self.assertEqual(after['criteria'], self.grade['criteria'])
        self.assertEqual(blocked[self.cid], 'independent_semantic_review_not_supported')

    def test_new_local_grade_does_not_inherit_the_old_deployment_approval(self):
        self.grade['approved_deployment']={'revision':'previous_release'}
        after,changes,_=apply_candidates(self.grade,[self.proposal],{},self.turns,'',self.approvals)
        scored=aggregate(self.grade,after,changes)
        self.assertNotIn('approved_deployment',scored)
        self.assertEqual(scored['prior_approved_deployment'],self.grade['approved_deployment'])
        self.assertIs(scored['local_hold_review']['local_only'],True)

    def test_unknown_actor_cannot_be_approved(self):
        self.turns[0]['speaker_role'] = 'unknown'
        _, changes, _ = apply_candidates(self.grade, [self.proposal], {}, self.turns, '', self.approvals)
        self.assertEqual(changes, [])

    def test_known_findings_cannot_be_replaced(self):
        self.proposal['criterion_id'] = 'DEBT_RECORDED_LINE'
        with self.assertRaises(ValueError):
            apply_candidates(self.grade, [self.proposal], {}, self.turns, '', self.approvals)

    def test_branch_needs_verified_customer_proof(self):
        cid = 'DEBT_MONTHS_BEHIND'
        self.assertIsNone(branch_applicability(cid, {}))
        self.assertIsNone(branch_applicability(cid, {'payment_status': {'value': 'current'}}))
        self.assertIs(branch_applicability(cid, {'payment_status': {'value': 'current',
                         'validation_status': 'verified'}}), False)

    def test_oversized_points_cannot_migrate_snapshot_weight(self):
        self.proposal['points_earned'] = 3
        _, changes, blocked = apply_candidates(self.grade, [self.proposal], {}, self.turns, '', self.approvals)
        self.assertEqual(changes, [])
        self.assertEqual(blocked[self.cid], 'invalid_snapshot_points')

    def test_conflicting_duplicate_holds_only_that_criterion(self):
        bad = {**self.proposal, 'status': 'fail', 'points_earned': 0}
        good = {**self.proposal, 'criterion_id': 'DEBT_CURRENT_ENROLLMENT'}
        output = normalize_proposals([self.proposal, bad, good], [self.cid, good['criterion_id']])
        self.assertEqual(output[0]['status'], 'review_required')
        self.assertEqual(output[1], good)

    def test_conflicting_or_missing_semantic_output_cannot_approve(self):
        raw = [{'criterion_id': self.cid, 'supported': True}, {'criterion_id': self.cid, 'supported': False}]
        approvals = normalize_approvals(raw, [self.cid, 'DEBT_INCOME'])
        self.assertFalse(approvals[self.cid]['supported'])
        self.assertFalse(approvals['DEBT_INCOME']['supported'])

    def test_exact_staff_clarification_can_bind_the_original_customer_reply(self):
        turns = [dict(text=text, speaker_role=role, speaker_id=voice, ingestion_id=7, recording_id='r')
                 for text,role,voice in [('Do you have any unsecured loans?','agent','a'),
                     ('Like a personal loan or a signature loan?','agent','a'),('No.','customer','c')]]
        proposal={'criterion_id':'DEBT_UNSECURED_LOAN_AMOUNT','status':'pass',
                  'evidence':[{'segment_index':i,'excerpt':turns[i]['text']} for i in (0,2)]}
        repaired=clarification_context(proposal,turns)
        self.assertEqual([q['segment_index'] for q in repaired['evidence']],[0,1,2])
        self.assertEqual(repaired['evidence'][-1],proposal['evidence'][-1])
        for changed in ({'speaker_role':'unknown'},{'speaker_id':'another'},
                        {'recording_id':'other'},{'text':'Do you have income?'}):
            altered=deepcopy(turns);altered[1].update(changed)
            self.assertEqual(clarification_context(proposal,altered),proposal)
