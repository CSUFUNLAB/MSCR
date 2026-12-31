"""Offline tests with isolated SQLite checkpoints and synthetic read-only services."""

import unittest
from contextlib import closing
from dataclasses import replace

from mscr import contracts, host, scope


class ScopeTests(unittest.TestCase):
    def test_exhaustive_single_field(self):
        result = scope.controls()
        self.assertEqual(result, {
            'cases': 162, 'probe_count': 108, 'probe_writes': 108,
            'extra_no_etac': 6, 'unverified_declined': 162,
        })

    def test_inheritance_and_explicit_preservation(self):
        _, base, p, spec, pin, _, _ = host.demo_inputs()
        with closing(host.workspace(spec, base['pair'], p['pair'])) as st:
            runs = scope.evaluate(st, pin)
            self.assertEqual(st.snapshot(), st.enter)
            self.assertEqual(st.inspect(), base['pair'])
            self.assertTrue(all(r['ok'] for r in runs.values()))
            # B inherits the changed width, but its unchanged color needs an override.
            expected = [('a', 'color'), ('a', 'width'), ('b', 'color')]
            self.assertEqual(runs['full']['ops'], expected)
            self.assertEqual(runs['full']['tests'], 0)
            self.assertEqual(runs['no_cdq']['ops'], expected)
            self.assertEqual(runs['no_cdq']['tests'], 1)
            self.assertEqual(runs['no_cdq']['temp'], 2)
            self.assertEqual(runs['no_etac']['ops'], expected + [('b', 'width')])
            self.assertEqual(scope.select(st, pin, 'no_search')['ops'], expected)

    def test_untrusted_source_declarations(self):
        _, base, p, spec, pin, _, _ = host.demo_inputs()
        with closing(host.workspace(spec, base['pair'], p['pair'])) as st:
            grant, log = scope.capture(st, pin)
            for bad in (None, replace(log, epoch='old'), replace(log, rows=log.rows[:-1]),
                        replace(log, rows=log.rows + log.rows[:1])):
                domain = scope.qualify(grant, bad, st.before, st.new)
                self.assertIsNone(domain.sources)
                self.assertEqual(domain.positions, grant.allowed)
            self.assertEqual(scope.select(st, pin, declarations=False)['route'], 'isolated_read')
            with self.assertRaises(PermissionError):
                scope.select(st, pin, 'no_search', declarations=False)
            with self.assertRaises(PermissionError):
                scope.Executor(st, grant).execute({('protected', 'guard')})
            self.assertEqual(st.snapshot(), st.enter)


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.args = host.demo_inputs()

    def attempt(self, hook, arm='full'):
        return host.apply(*self.args, arm=arm, host=host.READ_ONLY, transport=hook)

    def test_independent_edits_can_commute(self):
        ordered = self.attempt(host.Transport())
        changed = self.attempt(host.Commute())
        self.assertTrue(ordered['published'] and changed['published'])
        self.assertNotEqual(ordered['tx']['ops'], changed['tx']['ops'])
        self.assertEqual(ordered['tx']['final'], changed['tx']['final'])
        self.assertEqual(changed['tx']['end'], changed['after'])

    def test_same_proposal_different_process(self):
        old = self.args[1]['trace']['b']['event']
        current = self.args[2]['trace']['b']['event']
        same_ids_old_version = dict(current, version=old['version'])
        hooks = [
            (host.Transient(), 'operation_log'),
            (host.Persistent(), 'protected_value'),
            (host.Repeat(('a', 'color')), 'operation_log'),
            (host.Stale(), 'parent'),
            (host.Absent(), 'consumer'),
            (host.Wrong(), 'consumer'),
            (host.FromCache(old), 'consumer'),
            (host.FromCache(same_ids_old_version), 'consumer'),
        ]
        for hook, problem in hooks:
            with self.subTest(hook=type(hook).__name__):
                checked = self.attempt(hook)
                basic = self.attempt(hook, 'no_harness')
                self.assertEqual(checked['tx'], basic['tx'])
                self.assertEqual(checked['tx']['final'], self.args[2]['pair'])
                self.assertTrue(basic['published'])
                self.assertFalse(checked['published'])
                self.assertIn(problem, checked['process_fail'])
                self.assertEqual(checked['after'], checked['tx']['start'])

    def test_unverified_checkpoint_or_host(self):
        with self.assertRaises(PermissionError):
            host.apply(*self.args, host=host.Host())
        args = list(self.args)
        args[4] = 'other'
        with self.assertRaises(PermissionError):
            host.apply(*args, host=host.READ_ONLY)

    def test_no_harness_still_checks_packet_version(self):
        self.args[2]['trace']['b']['parent'] = 'other'
        result = self.attempt(host.Transport(), 'no_harness')
        self.assertFalse(result['published'])
        self.assertIn('packet_version', result['base_fail'])
        self.assertEqual(result['after'], result['tx']['start'])

    def test_event_order_follows_reads_and_declared_edges(self):
        update = contracts.Event('update', writes=(('field', 'new'),))
        read = contracts.Event('read', reads=(('field', 'new'),))
        independent = contracts.Event('extra')
        contract = contracts.Contract(
            (update, independent, read), permitted=frozenset({'field'})
        )
        state = contracts.check(contract, (independent, update, read))
        self.assertEqual(state.state, 'equivalent')
        self.assertFalse(contracts.check(contract, (read, update, independent)).allowed)
        partial = contracts.check(contract, (update, read), complete=False)
        self.assertEqual(partial.state, 'review')
        strict = replace(contract, edges=(('update', 'extra'),))
        self.assertFalse(contracts.check(strict, (independent, update, read)).allowed)


if __name__ == '__main__':
    unittest.main()
