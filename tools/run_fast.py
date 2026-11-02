"""Python deneyini C yerel aramasıyla sürdürür; eski kayıtlar ayrı kimlikle aktarılır."""
import argparse
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import signal
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import native_search
import run_experiments as batch

_BASE_HASHES = batch.source_hashes
_BASE_ENVIRONMENT = batch.environment
_BASE_SOLVE = batch.solve
_BACKEND = None


def configure():
    """Derlenmiş uygulama da deney kimliğine girer; eski deney taklit edilmez."""
    global _BACKEND
    if _BACKEND is not None:
        return _BACKEND
    _BACKEND = native_search.enable()
    def hashes():
        return {**_BASE_HASHES(),
                'native_search.py': batch.file_hash(ROOT / 'src/native_search.py'),
                'search_native.c': batch.file_hash(ROOT / 'src/search_native.c'),
                'tools/run_fast.py': batch.file_hash(Path(__file__))}
    batch.source_hashes = hashes
    batch.environment = lambda: {**_BASE_ENVIRONMENT(), 'arithmetic_backend': _BACKEND,
                                 'timing_note': 'Imported Python work and native C work are recorded separately in each execution_history.'}
    batch.solve = traced_solve
    return _BACKEND


def python_history(value):
    return [{'backend': 'python', 'elapsed_seconds': value['elapsed_seconds'],
             'cpu_seconds': value['cpu_seconds']}]


def traced_solve(*args, **kwargs):
    """Devam edilen koşuda eski Python süresi ile yeni C süresini ayırır."""
    resume = kwargs.get('resume_state')
    history = deepcopy(resume.get('execution_history', python_history(resume))) if resume else []
    elapsed_before = resume['elapsed_seconds'] if resume else 0
    cpu_before = resume['cpu_seconds'] if resume else 0
    callback = kwargs.get('checkpoint_callback')
    def annotate(value):
        return history + [{'backend': 'native_c_v1',
                           'elapsed_seconds': max(0, value['elapsed_seconds'] - elapsed_before),
                           'cpu_seconds': max(0, value['cpu_seconds'] - cpu_before)}]
    def checkpoint(state):
        state['execution_history'] = annotate(state)
        state['execution_backend'] = 'native_c_v1'
        if callback is not None:
            callback(state)
    kwargs['checkpoint_callback'] = checkpoint
    result = _BASE_SOLVE(*args, **kwargs)
    result['execution_history'] = annotate(result)
    result['execution_backend'] = 'native_c_v1'
    return result


def expected_parameters(prepared, name):
    config, entry = prepared['config'], prepared['entries'][name]
    algorithm = config['algorithm']
    return {'population_size': 3 * (entry['dimension'] if algorithm['population_size_rule']
                                    == '3 * n_nodes_including_depot' else entry['n_customers']),
            'mutation_factor': algorithm['mutation_factor'], 'crossover_rate': algorithm['crossover_rate'],
            'penalty': algorithm['penalty'], 'max_generations': config['max_generations_by_group'][entry['group']],
            'known_optimum': entry['reference_cost'] if config['known_optimum_early_stop'] else None,
            'time_limit_seconds': config.get('time_limit_seconds'),
            'implementation_protocol': algorithm['implementation_protocol']}


def migrate(source, prepared):
    """Aynı Python akışını doğrula; asılları saklayıp yalnız dış kimliği değiştir."""
    source = Path(source).resolve()
    destination = prepared['directory']
    metadata = json.loads((source / 'metadata.json').read_text())
    if metadata['config'] != prepared['config']:
        raise batch.ValidationFailure('Eski ve yeni deney ayarları farklı; aktarım reddedildi.')
    if (metadata['identity']['source_sha256'] != _BASE_HASHES()
            or metadata['environment'] != _BASE_ENVIRONMENT()
            or metadata['identity']['manifest_sha256'] != prepared['identity']['manifest_sha256']
            or metadata['identity']['data_sha256'] != prepared['identity']['data_sha256']
            or metadata['identity']['environment_sha256'] != batch.digest(metadata['environment'])
            or metadata['identity']['profile_sha256'] != prepared['identity']['profile_sha256']):
        raise batch.ValidationFailure('Kaynak kod, Python ortamı veya veri eski deneyle eşleşmiyor.')
    old_digest = batch.digest(metadata['identity'])
    if metadata['experiment_id'] != metadata['config']['profile_id'] + '-' + old_digest[:16]:
        raise batch.ValidationFailure('Eski deney kimliği doğrulanamadı.')
    if destination.exists():
        raise FileExistsError('Hedef deney zaten var. Aktarım seçeneğini çıkarıp aynı hızlı komutla devam edin.')
    if any(item['status'] != 'passed' for item in prepared['preflight']) or prepared['baseline_changed_files']:
        raise batch.ValidationFailure('Yeni deney ön kontrolü başarısız.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    counts = {'completed_runs': 0, 'checkpoints': 0}
    # Kaynak çalışıyorsa kilit aktarımı engeller. Dosyaları kaynakta değiştirmeyiz.
    with batch.experiment_lock(source), tempfile.TemporaryDirectory(prefix='.native-transfer-', dir=destination.parent) as temporary:
        stage = Path(temporary) / 'experiment'
        stage.mkdir()
        batch.atomic_json(stage / 'metadata.json', {
            'experiment_id': prepared['experiment_id'], 'identity': prepared['identity'],
            'config': prepared['config'], 'config_path': str(prepared['config_path']),
            'environment': prepared['environment'], 'created_utc': batch.utc_now(),
            'migration_source': metadata['experiment_id']})
        batch.atomic_json(stage / 'preflight.json', prepared['preflight'])
        original_dir = stage / 'migration/originals'
        original_dir.mkdir(parents=True)
        (stage / 'migration/source_metadata.json').write_bytes((source / 'metadata.json').read_bytes())
        imported = []
        for name, seed in prepared['jobs']:
            run_id = f'{name}_seed{seed}'
            old_dir = source / 'runs' / run_id
            old_result, old_checkpoint = old_dir / 'result.json', old_dir / 'checkpoint.json'
            if not old_result.exists() and not old_checkpoint.exists():
                continue
            entry = prepared['entries'][name]
            old_identity = {'experiment_identity_sha256': old_digest, 'name': name, 'seed': seed,
                            'instance_sha256': entry['vrp_sha256'], 'solution_sha256': entry['sol_sha256']}
            new_identity = {**old_identity, 'experiment_identity_sha256': batch.digest(prepared['identity'])}
            source_path = old_result if old_result.exists() else old_checkpoint
            value = json.loads(source_path.read_text())
            if value['run_identity'] != old_identity:
                raise batch.ValidationFailure(f'{run_id}: Eski koşu kimliği farklı.')
            original_name = f'{run_id}_{source_path.name}'
            (original_dir / original_name).write_bytes(source_path.read_bytes())
            provenance = {'source_experiment_id': metadata['experiment_id'],
                          'original_sha256': batch.file_hash(source_path),
                          'original_file': f'migration/originals/{original_name}',
                          'original_run_identity': old_identity}
            if old_result.exists():
                if value['status'] not in {'completed', 'no_feasible_solution'}:
                    raise batch.ValidationFailure(f'{run_id}: Terminal durum geçersiz.')
                instance, reference, _ = prepared['loaded'][name]
                expected = expected_parameters(prepared, name)
                if value['result']['parameters'] != expected:
                    raise batch.ValidationFailure(f'{run_id}: Eski sonuç ayarları farklı.')
                batch._audit_result(value['result'], instance, reference)
                if value['result']['seed'] != seed:
                    raise batch.ValidationFailure(f'{run_id}: Tohum farklı.')
                value['result']['execution_backend'] = 'python'
                value['result']['execution_history'] = python_history(value['result'])
                counts['completed_runs'] += 1
            else:
                state = value['solver_state']
                if state['identity']['checkpoint_identity'] != batch.digest(old_identity):
                    raise batch.ValidationFailure(f'{run_id}: Çözücü ara kayıt kimliği farklı.')
                # Aktarmadan önce çözücünün problem/kod/RNG doğrulamasını çalıştır.
                instance, reference, _ = prepared['loaded'][name]
                options = {k: v for k, v in expected_parameters(prepared, name).items() if k != 'implementation_protocol'}
                _BASE_SOLVE(instance['distances'], instance['demands'], instance['capacity'],
                            instance['max_vehicles'], **options, seed=seed, resume_state=state,
                            checkpoint_identity=batch.digest(old_identity), cancel_requested=lambda: True)
                # Rastgele durum, popülasyon, hedef ve nesil aynen korunur.
                state['identity']['checkpoint_identity'] = batch.digest(new_identity)
                state['execution_history'] = python_history(state)
                state['execution_backend'] = 'python'
                counts['checkpoints'] += 1
            value['run_identity'] = new_identity
            value['provenance'] = provenance
            batch.atomic_json(stage / 'runs' / run_id / source_path.name, value)
            imported.append({'run_id': run_id, 'kind': source_path.name, **provenance})
        batch.atomic_json(stage / 'migration/manifest.json', {
            'source_directory': str(source), 'source_experiment_id': metadata['experiment_id'],
            'created_utc': batch.utc_now(), 'counts': counts,
            'note': 'Python results/checkpoint copied, not recomputed. Only experiment/checkpoint envelope identities changed; originals and SHA256 retained. Times are mixed implementations.',
            'imports': imported})
        # Tam aktarım hazır olana kadar hedef görünmez; başarısızlıkta kaynak korunur.
        os.rename(stage, destination)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path, nargs='?', default=ROOT / 'configs/dogrulama.json')
    parser.add_argument('--from-experiment', type=Path, help='Yalnız ilk aktarımda eski deney klasörü.')
    parser.add_argument('--execute', action='store_true', help='Verilmezse uzun deney başlamaz.')
    parser.add_argument('--max-runs', type=int)
    args = parser.parse_args()
    configure()
    prepared = batch.prepare_experiment(args.config)
    if args.from_experiment:
        counts = migrate(args.from_experiment, prepared)
        print('İlerleme aktarıldı: ' + json.dumps(counts, ensure_ascii=False), flush=True)
        # Sadece aktarımda da güncel sayaçlar oluşturulur; yeni koşu başlatılmaz.
        batch.run_experiment(args.config, execute=True, max_runs=0)
    stop = {'requested': False}
    def request_stop(*_):
        stop['requested'] = True
        print('\nDurdurma istendi; aktif hedef bitince kayıt alınacak.', file=sys.stderr, flush=True)
    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    display = {'run_id': None, 'time': -math.inf}
    def progress(value):
        now = time.monotonic()
        if value['run_id'] != display['run_id'] or now - display['time'] >= 10:
            print(f"{value['run_id']}: nesil {value['generations']}, hedef {value['partial_generation_targets']}, "
                  f"en iyi {value['best_distance']}, {value['elapsed_seconds']:.1f} s (C hızlandırmalı)",
                  file=sys.stderr, flush=True)
            display.update(run_id=value['run_id'], time=now)
    summary = batch.run_experiment(args.config, execute=args.execute, max_runs=args.max_runs,
                                   cancel_requested=lambda: stop['requested'], progress_callback=progress)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary.get('status') in {'error', 'preflight_failed', 'previous_error_requires_retry'} or summary.get('preflight_errors'):
        raise SystemExit(2)


if __name__ == '__main__':
    main()
