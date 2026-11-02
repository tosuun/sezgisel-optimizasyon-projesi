"""C hızlandırıcısının aynı çözüm/RNG akışını ve güvenli aktarımı koruması."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import local_search
import native_search
import run_experiments as batch
import solver
from problem import build_distance_matrix
import test_experiments as experiment_tests

spec = importlib.util.spec_from_file_location('fast_test_runner', ROOT / 'tools/run_fast.py')
fast = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fast)


class NativeTests(unittest.TestCase):
    def tearDown(self):
        native_search.disable()

    def test_500_random_plans_match_python_with_empty_overloaded_and_zero_demand_routes(self):
        native_search.disable()
        rng = random.Random(901)
        for case in range(500):
            n = rng.randrange(2, 35)
            coords = {i:(rng.randrange(100),rng.randrange(100)) for i in range(n)}
            distances = build_distance_matrix(coords)
            demands = {i:rng.randrange(11) for i in range(n)}
            routes = [[] for _ in range(rng.randrange(1, 9))]
            customers = list(range(1,n));rng.shuffle(customers)
            for c in customers:routes[rng.randrange(len(routes))].append(c)
            before = deepcopy(routes)
            capacity = rng.randrange(1, 30)
            for name in ('swap_search', 'relocate_search'):
                with self.subTest(case=case, operator=name):
                    expected = getattr(local_search, name)(routes, distances, demands, capacity)
                    actual = getattr(native_search, name)(routes, distances, demands, capacity)
                    self.assertEqual(actual, expected)
                    self.assertEqual(routes, before)

    def test_invalid_customer_cannot_reach_c_memory(self):
        d = {0:{0:0,1:1},1:{0:1,1:0}}
        for routes in ([[1,1]], [[2]], [[-1]], [[0]]):
            with self.assertRaises(ValueError):
                native_search.swap_search(routes,d,{0:0,1:1},10)

    def test_python_checkpoint_continues_with_exact_native_population_and_rng(self):
        coords = {0:(0,0),1:(3,0),2:(0,4),3:(3,4),4:(6,0),5:(6,4)}
        d,demands = build_distance_matrix(coords),{0:0,1:6,2:3,3:5,4:4,5:2}
        saved=[];stop={'yes':False}
        def progress(value):
            if value['partial_generation_targets']==3:stop['yes']=True
        solver.solve(d,demands,10,2,max_generations=4,checkpoint_callback=saved.append,
                     cancel_requested=lambda:stop['yes'],progress_callback=progress)
        checkpoint=json.loads(json.dumps(saved[-1])); outputs=[]
        for backend in ('python','native'):
            if backend=='native':native_search.enable()
            states=[]
            solver.solve(d,demands,10,2,max_generations=4,resume_state=checkpoint,checkpoint_callback=states.append)
            outputs.append(states[-1])
        for key in outputs[0]:
            if key not in ('elapsed_seconds','cpu_seconds'):
                self.assertEqual(outputs[0][key],outputs[1][key],key)

    def test_migration_keeps_originals_completed_results_and_partial_rng_state(self):
        helper=experiment_tests.BatchTests();helper.setUp();self.addCleanup(helper.doCleanups)
        helper.config['algorithm']['implementation_protocol']='author_flow_9c605e3_safe'
        helper.config.update(time_limit_seconds=None,known_optimum_early_stop=False)
        helper.write_config()
        first=batch.run_experiment(helper.path,execute=True,max_runs=1)
        stop={'yes':False}
        def progress(value):
            if value['partial_generation_targets']==2:stop['yes']=True
        batch.run_experiment(helper.path,execute=True,cancel_requested=lambda:stop['yes'],progress_callback=progress)
        source=Path(first['output_directory'])
        old_files={p:p.read_bytes() for p in source.rglob('*') if p.is_file()}
        old_state=json.loads((source/'runs/P-n16-k8_seed1/checkpoint.json').read_text())['solver_state']
        old_result=json.loads((source/'runs/P-n16-k8_seed0/result.json').read_text())
        with patch.object(batch,'source_hashes',batch.source_hashes), patch.object(batch,'environment',batch.environment), patch.object(batch,'solve',batch.solve):
            fast._BACKEND=None
            fast.configure()
            prepared=batch.prepare_experiment(helper.path)
            counts=fast.migrate(source,prepared)
            self.assertEqual(counts,{'completed_runs':1,'checkpoints':1})
            target=prepared['directory']
            imported=json.loads((target/'runs/P-n16-k8_seed1/checkpoint.json').read_text())['solver_state']
            for key in ('population','new_population','rng_state','next_target','generations','best_routes'):
                self.assertEqual(imported[key],old_state[key],key)
            with self.assertRaises(FileExistsError):fast.migrate(source,prepared)
            finished=batch.run_experiment(helper.path,execute=True)
            self.assertEqual(finished['terminal_runs'],2)
            self.assertEqual(finished['skipped_completed'],1)
            self.assertEqual(finished['executed_this_invocation'],1)
            result=json.loads((target/'runs/P-n16-k8_seed1/result.json').read_text())['result']
            self.assertEqual([s['backend'] for s in result['execution_history']],['python','native_c_v1'])
            self.assertAlmostEqual(sum(s['elapsed_seconds'] for s in result['execution_history']),result['elapsed_seconds'])
            copied=json.loads((target/'runs/P-n16-k8_seed0/result.json').read_text())
            for key in old_result['result']:
                self.assertEqual(copied['result'][key],old_result['result'][key])
            original=target/copied['provenance']['original_file']
            self.assertEqual(batch.file_hash(original),copied['provenance']['original_sha256'])
            self.assertTrue(all(p.read_bytes()==content for p,content in old_files.items()))
            spec_a=importlib.util.spec_from_file_location('native_analysis',ROOT/'tools/analiz.py')
            analysis=importlib.util.module_from_spec(spec_a);spec_a.loader.exec_module(analysis)
            with patch.object(analysis,'PROJECT_ROOT',helper.root):
                checked=analysis.analyze(target)
                self.assertEqual(checked['summary']['execution_backend_runs'],{'python':1,'native_c_v1+python':1})
                self.assertGreater(checked['summary']['seconds_by_backend']['native_c_v1'],0)
                original.write_text('{}')
                with self.assertRaisesRegex(ValueError,'Aktarım aslı'):
                    analysis.analyze(target)

            fast._BACKEND=None
