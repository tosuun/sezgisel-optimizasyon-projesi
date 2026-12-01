"""Ham deney kayıtlarının kimliğini, rotalarını ve istatistiklerini doğrular."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / 'src'))

from instance_io import read_instance, read_solution
from problem import route_distance
from run_pilot import audit_solution

GROUP_ORDER = 'ABPEFM'


def read_json(path):
    # UTF-8 kodlu JSON dosyasını Python verisine dönüştürür.
    return json.loads(Path(path).read_text(encoding='utf-8'))


def require(condition, message):
    # Koşul sağlanmazsa Python -O ile çalışırken de hata verir.
    if not condition:
        raise ValueError(message)


def file_hash(path):
    # Dosya içeriğinin değişip değişmediğini denetlemek için SHA-256 özetini alır.
    return hashlib.sha256(path.read_bytes()).hexdigest()


def digest(value):
    # Anahtar sırasından bağımsız bir SHA-256 özeti üretir.
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def percentage_gap(distance, reference):
    # Sonuç mesafesinin referansa göre yüzde farkını hesaplar.
    if distance is None:
        return None
    if reference == 0:
        require(distance == 0, 'Sıfır referansa göre yüzde sapma hesaplanamaz.')
        return 0
    return 100 * (distance - reference) / reference


def complete_mean(values):
    # Bir değer bile eksikse ortalamayı boş bırakır.
    values = list(values)
    return statistics.mean(values) if values and all(value is not None for value in values) else None


def inspect_run(path, entry, experiment_identity, config):
    """Bir terminal sonucu ve kullandığı veri dosyalarını bağımsız doğrular."""
    # Önce koşu kimliğini, ardından girdi dosyalarını ve bulunan rotaları denetler.
    record = read_json(path)
    result = record['result']
    identity = record['run_identity']
    name, seed = identity['name'], identity['seed']
    require(name == record['instance']['name'] == entry['name'], 'Problem adları çelişiyor.')
    require(seed == result['seed'] and seed in config['seeds'], f'{name}: Tohum bilgisi çelişiyor.')
    require(identity['experiment_identity_sha256'] == experiment_identity,
            f'{name}: Sonuç başka bir deneye ait.')
    require(record['profile_id'] == config['profile_id'], f'{name}: Profil farklı.')
    require(record['status'] in {'completed', 'no_feasible_solution'},
            f'{name}: Koşu tamamlanmamış.')
    require(path.parent.name == f'{name}_seed{seed}', f'{name}: Koşu klasörü yanlış.')

    instance_path = PROJECT_ROOT / entry['instance_path']
    solution_path = PROJECT_ROOT / entry['solution_path']
    for source, expected_hash, recorded_hash in [
        (instance_path, entry['vrp_sha256'], identity['instance_sha256']),
        (solution_path, entry['sol_sha256'], identity['solution_sha256']),
    ]:
        require(file_hash(source) == expected_hash == recorded_hash,
                f'{name}: Veri dosyası kayıttaki sürümle eşleşmiyor.')
    instance = read_instance(instance_path)
    reference = read_solution(solution_path, instance, config['solution_id_convention'])
    reference_audit = audit_solution(reference['routes'], instance)
    require(reference_audit['valid'] and reference_audit['distance']
            == reference['reported_cost'] == entry['reference_cost'] == entry['paper_bks'],
            f'{name}: Referans çözüm veya makale değeri doğrulanamadı.')

    expected_parameters = {
        'population_size': 3 * (entry['dimension'] if config['algorithm']['population_size_rule']
                                == '3 * n_nodes_including_depot' else entry['n_customers']),
        'mutation_factor': config['algorithm']['mutation_factor'],
        'crossover_rate': config['algorithm']['crossover_rate'],
        'penalty': config['algorithm']['penalty'],
        'max_generations': config['max_generations_by_group'][entry['group']],
        'time_limit_seconds': config.get('time_limit_seconds'),
        'known_optimum': entry['reference_cost'] if config['known_optimum_early_stop'] else None,
    }
    if config['algorithm'].get('implementation_protocol'):
        expected_parameters['implementation_protocol'] = config['algorithm']['implementation_protocol']
    require(all(result['parameters'][key] == value for key, value in expected_parameters.items()),
            f'{name}: Koşu ayarları deney profiliyle eşleşmiyor.')
    require(result['stop_reason'] in {'known_optimum', 'max_generations', 'time_limit'},
            f'{name}: Geçersiz bitiş nedeni.')
    seconds = result['elapsed_seconds']
    require(isinstance(seconds, (int, float)) and 0 <= seconds < float('inf'),
            f'{name}: Geçersiz çalışma süresi.')

    if result.get('cpu_seconds') is not None:
        require(0 <= result['cpu_seconds'] < float('inf'), f'{name}: Geçersiz CPU süresi.')
    routes = result['best_routes']
    distance = None
    if routes is None:
        require(record['status'] == 'no_feasible_solution' and not result['feasible']
                and result['distance'] is None and record['gap_percent'] is None,
                f'{name}: Geçerli plan olmadan başarı raporlanmış.')
    else:
        audit = audit_solution(routes, instance)
        require(record['status'] == 'completed' and result['feasible'] and audit['valid']
                and audit['distance'] == result['distance'],
                f'{name}: Sonucun uygunluğu veya mesafesi doğrulanamadı.')
        distance = audit['distance']
        gap = percentage_gap(distance, entry['reference_cost'])
        require(gap >= 0 and abs(gap - record['gap_percent']) < 1e-9,
                f'{name}: Sapma yanlış veya maliyet optimumun altında.')
    history = result.get('execution_history', [])
    if history:
        for segment in history:
            require(segment['backend'] in {'python', 'native_c_v1'}, f'{name}: Bilinmeyen hesaplama uygulaması.')
            require(all(isinstance(segment[key], (int, float)) and 0 <= segment[key] < float('inf')
                        for key in ('elapsed_seconds', 'cpu_seconds')), f'{name}: Geçersiz bölüm süresi.')
        require(abs(sum(s['elapsed_seconds'] for s in history) - seconds) < 1e-5,
                f'{name}: Uygulama bölümleri toplam süreyi karşılamıyor.')
        require(abs(sum(s['cpu_seconds'] for s in history) - result['cpu_seconds']) < 1e-5,
                f'{name}: Uygulama bölümleri CPU süresini karşılamıyor.')
    if record.get('provenance'):
        provenance = record['provenance']
        experiment = path.parents[2]
        original_path = (experiment / provenance['original_file']).resolve()
        require(original_path.is_relative_to((experiment / 'migration/originals').resolve()),
                f'{name}: Aktarım kaynak dosyası geçersiz.')
        require(file_hash(original_path) == provenance['original_sha256'], f'{name}: Aktarım aslı değişmiş.')
        original = read_json(original_path)
        require(original['run_identity'] == provenance['original_run_identity'], f'{name}: Aktarım kimliği farklı.')
        require(all(result.get(key) == value for key, value in original['result'].items()),
                f'{name}: Aktarılan sonuç aslıyla eşleşmiyor.')
    return {
        'name': name, 'seed': seed, 'status': record['status'], 'valid': routes is not None,
        'distance': distance, 'gap': percentage_gap(distance, entry['reference_cost']),
        'seconds': seconds, 'cpu_seconds': result.get('cpu_seconds'), 'stop': result['stop_reason'],
        'generations': result['generations'], 'partial': result['partial_generation_targets'],
        'routes': routes, 'execution_history': history,
        'execution_backends': sorted({part['backend'] for part in history}) if history else ['python'],
    }


def summarize_instance(entry, runs):
    """Tek problemin tekrarlarından Best, Avg. ve örnek standart sapmayı çıkarır."""
    # Hesaplanan istatistikleri makale değerleriyle aynı özette toplar.
    valid_runs = [run for run in runs if run['valid']]
    distances = [run['distance'] for run in runs]
    best_run = min(valid_runs, key=lambda run: (run['distance'], run['seed'])) if valid_runs else None
    average = complete_mean(distances)
    # Bir tekrar bile geçersizse Avg./SD yoktur; yalnız başarılı koşuları ortalama.
    deviation = statistics.stdev(distances) if average is not None and len(runs) > 1 else None
    return {
        'name': entry['name'], 'group': entry['group'], 'n': entry['n_customers'],
        'k': entry['max_vehicles'], 'capacity': entry['capacity'], 'optimum': entry['reference_cost'],
        'paper_best': entry['paper_cdels_best'], 'paper_avg': entry['paper_cdels_average'],
        'paper_seconds': entry['paper_average_seconds'],
        'repeat_count': len(runs), 'valid_runs': len(valid_runs),
        'best': best_run['distance'] if best_run else None, 'avg': average, 'std': deviation,
        'best_seed': best_run['seed'] if best_run else None,
        'gap_best': percentage_gap(best_run['distance'], entry['reference_cost']) if best_run else None,
        'gap_avg': percentage_gap(average, entry['reference_cost']),
        'paper_gap_best': percentage_gap(entry['paper_cdels_best'], entry['reference_cost']),
        'paper_gap_avg': percentage_gap(entry['paper_cdels_average'], entry['reference_cost']),
        'seconds_avg': statistics.mean(run['seconds'] for run in runs),
        'cpu_seconds_avg': complete_mean(run['cpu_seconds'] for run in runs),
        'seconds_sum': sum(run['seconds'] for run in runs),
        'optimum_runs': sum(run['distance'] == entry['reference_cost'] for run in valid_runs),
        'all_optimum': all(run['valid'] and run['distance'] == entry['reference_cost'] for run in runs),
        'stops': dict(Counter(run['stop'] for run in runs)),
        'execution_backend_runs': dict(Counter('+'.join(run['execution_backends']) for run in runs)),
        'seconds_by_backend': {backend: sum(part['elapsed_seconds'] for run in runs
                                  for part in (run['execution_history'] or [{'backend':'python', 'elapsed_seconds':run['seconds']}])
                                  if part['backend'] == backend) for backend in ('python','native_c_v1')},
    }


def summarize_groups(instances):
    # Problem özetlerinden her grup için optimuma ulaşma ve sapma istatistiklerini çıkarır.
    groups = []
    for group in GROUP_ORDER:
        rows = [row for row in instances if row['group'] == group]
        if not rows:
            continue
        groups.append({
            'name': group, 'count': len(rows),
            'best_optimum': sum(row['gap_best'] == 0 for row in rows),
            'all_optimum': sum(row['all_optimum'] for row in rows),
            'paper_best_optimum': sum(row['paper_best'] == row['optimum'] for row in rows),
            'paper_all_optimum': sum(row['paper_avg'] == row['optimum'] for row in rows),
            'mean_gap_best': complete_mean(row['gap_best'] for row in rows),
            'mean_gap_avg': complete_mean(row['gap_avg'] for row in rows),
            'paper_mean_gap_best': complete_mean(row['paper_gap_best'] for row in rows),
            'paper_mean_gap_avg': complete_mean(row['paper_gap_avg'] for row in rows),
        })
    return groups


def gap_histogram(instances):
    # Sapma aralıklarına düşen problem sayısını en iyi ve ortalama sonuçlar için ayrı sayar.
    intervals = [
        ('0', lambda gap: gap == 0), ('(0, 1]', lambda gap: 0 < gap <= 1),
        ('(1, 5]', lambda gap: 1 < gap <= 5), ('(5, 10]', lambda gap: 5 < gap <= 10),
        ('(10, 20]', lambda gap: 10 < gap <= 20), ('>20', lambda gap: gap > 20),
    ]
    histogram = []
    for label, contains in intervals:
        histogram.append({'label': label, **{
            field: sum(row[field] is not None and contains(row[field]) for row in instances)
            for field in ['gap_best', 'gap_avg']}})
    histogram.append({'label': 'Hesaplanamadı', **{
        field: sum(row[field] is None for row in instances) for field in ['gap_best', 'gap_avg']}})
    return histogram


def sample_route(instances, runs, entries):
    # Örnek rotayla birlikte koordinatları, araç yüklerini ve mesafeleri döndürür.
    # A-n32-k5'in en iyi tekrarı seçilir; yoksa başka bir geçerli örnek kullanılır.
    available = [row for row in instances if row['best'] is not None]
    if not available:
        return None
    row = next((row for row in available if row['name'] == 'A-n32-k5'), available[0])
    run = next(run for run in runs if (run['name'], run['seed']) == (row['name'], row['best_seed']))
    instance = read_instance(PROJECT_ROOT / entries[row['name']]['instance_path'])
    routes = run['routes']
    return {
        'name': row['name'], 'seed': run['seed'], 'distance': row['best'],
        'coordinates': instance['coordinates'], 'routes': routes,
        'loads': [sum(instance['demands'][customer] for customer in route) for route in routes],
        'distances': [route_distance(route, instance['distances']) for route in routes],
        'capacity': row['capacity'], 'n': row['n'],
    }


def analyze(experiment_directory, *, allow_partial=False):
    # Bir deney klasörünün koşularını doğrular ve kapsam ile istatistikleri özetler.
    metadata = read_json(experiment_directory / 'metadata.json')
    config = metadata['config']
    manifest_path = PROJECT_ROOT / config['instance_manifest']
    require(file_hash(manifest_path) == metadata['identity']['manifest_sha256'],
            'Veri listesi deneyden sonra değişmiş.')
    entries = {entry['name']: entry for entry in read_json(manifest_path)['instances']}
    names, seeds = config['instances'], config['seeds']
    jobs = {(name, seed) for name in names for seed in seeds}
    require(names and seeds and len(set(names)) == len(names) and len(set(seeds)) == len(seeds),
            'Örnek ve tohum listeleri boş veya tekrarlı.')
    require(config['instance_count'] == len(names) and config['repeat_count'] == len(seeds)
            and config['planned_run_count'] == len(jobs), 'Deney sayıları tutarsız.')
    experiment_identity = digest(metadata['identity'])
    require(metadata['experiment_id'] == config['profile_id'] + '-' + experiment_identity[:16],
            'Deney kimliği metadata ile eşleşmiyor.')
    observed = set()
    runs = []
    input_files = sorted((experiment_directory / 'runs').glob('*/result.json'))
    snapshot_results = []
    for path in input_files:
        raw_identity = read_json(path)['run_identity']
        job = (raw_identity['name'], raw_identity['seed'])
        require(job in jobs and job not in observed, f'Fazladan veya tekrarlı koşu: {job}')
        runs.append(inspect_run(path, entries[job[0]], experiment_identity, config))
        observed.add(job)
        snapshot_results.append({'path': str(path.relative_to(experiment_directory)), 'sha256': file_hash(path)})
    require(allow_partial or observed == jobs,
            f'Deney tamamlanmamış: {len(observed)}/{len(jobs)} terminal sonuç. Eksik koşuları tamamlayın.')
    coverage = []
    instances, partial_instances = [], []
    for name in names:
        completed = sorted([run for run in runs if run['name'] == name], key=lambda run: run['seed'])
        missing = [seed for seed in seeds if (name, seed) not in observed]
        coverage.append({'name': name, 'group': entries[name]['group'], 'dimension': entries[name]['dimension'],
                         'completed_repeats': len(completed), 'planned_repeats': len(seeds), 'missing_seeds': missing})
        if len(completed) == len(seeds):
            instances.append(summarize_instance(entries[name], completed))
        elif completed:
            partial_instances.append(summarize_instance(entries[name], completed))
    instances.sort(key=lambda row: (GROUP_ORDER.index(row['group']), row['n'], row['k']))
    require(instances, 'Karşılaştırma için tüm tekrarları tamamlanmış en az bir problem gerekli.')
    summary = {
        'instance_count': len(instances), 'repeat_count': len(seeds), 'run_count': len(runs),
        'planned_instances': len(names), 'planned_runs': len(jobs), 'pending_runs': len(jobs)-len(runs),
        'comparison_run_count': len(instances) * len(seeds),
        'partial_instance_count': len(partial_instances),
        'unstarted_instance_count': sum(item['completed_repeats'] == 0 for item in coverage),
        'is_partial': observed != jobs,
        'valid_runs': sum(run['valid'] for run in runs),
        'no_feasible_solution_runs': sum(not run['valid'] for run in runs),
        'instances_best_optimum': sum(row['gap_best'] == 0 for row in instances),
        'instances_all_optimum': sum(row['all_optimum'] for row in instances),
        'optimum_runs': sum(row['optimum_runs'] for row in instances),
        'paper_best_optimum': sum(row['paper_best'] == row['optimum'] for row in instances),
        'paper_all_optimum': sum(row['paper_avg'] == row['optimum'] for row in instances),
        'mean_gap_best': complete_mean(row['gap_best'] for row in instances),
        'mean_gap_avg': complete_mean(row['gap_avg'] for row in instances),
        'total_solver_seconds': sum(run['seconds'] for run in runs),
        'total_cpu_seconds': (sum(run['cpu_seconds'] for run in runs)
                              if all(run['cpu_seconds'] is not None for run in runs) else None),
        'stops': dict(Counter(run['stop'] for run in runs)),
        'execution_backend_runs': dict(Counter('+'.join(run['execution_backends']) for run in runs)),
        'seconds_by_backend': {backend: sum(part['elapsed_seconds'] for run in runs
                                  for part in (run['execution_history'] or [{'backend':'python', 'elapsed_seconds':run['seconds']}])
                                  if part['backend'] == backend) for backend in ('python','native_c_v1')},
    }
    return {
        'schema_version': 3, 'experiment_id': metadata['experiment_id'], 'config': config,
        'coverage': coverage, 'partial_instances': partial_instances,
        'analysis_source_sha256': file_hash(Path(__file__)),
        'snapshot': {'created_utc': datetime.now(timezone.utc).isoformat(),
                     'experiment_directory': str(experiment_directory.resolve()),
                     'metadata_sha256': file_hash(experiment_directory / 'metadata.json'),
                     'terminal_result_files': snapshot_results},
        'environment': metadata['environment'], 'summary': summary, 'instances': instances,
        'runs': runs, 'groups': summarize_groups(instances), 'histogram': gap_histogram(instances),
        'route': sample_route(instances, runs, entries),
    }
