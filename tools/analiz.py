"""Tek deneyin tüm tekrarlarını denetler; makale tabloları ve grafikler üretir.

--experiment deney klasörünü, --output yeni analiz klasörünü seçer.
Bu araç optimizasyon başlatmaz. --partial ile tamamlanan problemlerde sınırlı doğrulama üretir.
"""

import argparse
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
    return json.loads(Path(path).read_text(encoding='utf-8'))


def require(condition, message):
    # Veri denetimleri Python -O seçeneğinde de çalışmalı.
    if not condition:
        raise ValueError(message)


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def percentage_gap(distance, reference):
    if distance is None:
        return None
    if reference == 0:
        require(distance == 0, 'Sıfır referansa göre yüzde sapma hesaplanamaz.')
        return 0
    return 100 * (distance - reference) / reference


def complete_mean(values):
    # Eksik sonucu dışlayıp ortalamayı olduğundan iyi gösterme.
    values = list(values)
    return statistics.mean(values) if values and all(value is not None for value in values) else None


def inspect_run(path, entry, experiment_identity, config):
    """Bir terminal sonucu ve kullandığı veri dosyalarını bağımsız doğrular."""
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


def format_number(value, decimals=3):
    return '-' if value is None else f'{value:.{decimals}f}'


def markdown_row(values):
    return '| ' + ' | '.join(map(str, values)) + ' |'


def paper_budget_matches(config):
    return (config['repeat_count'] == 10 and config.get('time_limit_seconds') is None
            and all(config['max_generations_by_group'][group] == (500000 if group == 'M' else 200000)
                    for group in GROUP_ORDER))


def comparison_tables(data):
    config, instances = data['config'], data['instances']
    repeats = config['repeat_count']
    limit = config.get('time_limit_seconds')
    limit_label = 'Sınır yok' if limit is None else f'{limit:g} s (yumuşak)'
    generation_budget_matches = limit is None and all(
        config['max_generations_by_group'].get(group) == (500000 if group == 'M' else 200000) for group in GROUP_ORDER)
    lines = [
        '# CDELS - makaleyle karşılaştırma', '', f"Deney: `{data['experiment_id']}`.",
        f"{len(instances)} problem; {repeats} tekrar; tohumlar: {config['seeds']}.", '',
        'Kaynak: Souza, Boeres ve Moraes (2023), bölüm 5.2, s. 10-13. '
        'https://doi.org/10.1016/j.swevo.2023.101245', '',
        'Makalenin CDELS sütunları karşılaştırılır. Diğer algoritmaların sonuçları bu tablolara alınmaz.',
        'Best: tekrarların en düşük mesafesi. Avg.: aritmetik ortalama. SD: örnek standart sapma (n-1).',
        (f'Makale 10 tekrar kullanır; bizim deney {repeats} tekrar kullanır. Best değerleri farklı '
         'sayıda denemeden seçildiği için eşit deney fırsatını temsil etmez.' if repeats != 10 else
         'Her iki tarafta da problem başına 10 tekrar vardır; aynı sayılı C/Python tohumları aynı diziyi üretmez.'),
        f"Yöntem protokolü: {config['algorithm'].get('implementation_protocol', 'önceki ön deney')}. "
        'Kaynak/sözde kod ayrımları proje kökündeki report/ESLESTIRME.md içinde açıklanır.',
        'BKS sapması = 100 × (sonuç - BKS) / BKS. Grup sapmaları problem yüzdelerinin ortalamasıdır.',
        'Bir koşuda geçerli çözüm yoksa o problemde Avg./SD verilmez (-); Best varsa yalnız '
        'geçerli koşuların en iyisidir. Geçerli tekrar sayısı her satırda belirtilir.',
        ('Tekrar, nesil ve süre kesmesi ayarları makaledeki bildirilen deney bütçesiyle eşleştirilmiştir. '
         'Bu, yayımlanmış performansın elde edildiğini tek başına kanıtlamaz.' if paper_budget_matches(config) else
         ('Nesil sınırları ve süre kesmesi makaledeki ayarlarla eşleşir; yalnız tekrar sayısı daha azdır. '
          'Bu destekleyici karşılaştırma tam performans tekrarı değildir.' if generation_budget_matches else
          'Deney bütçesi makaleden farklıdır; bu sınırlı bütçeli ön deney tam performans tekrarı değildir.')), '',
        '## Tablo 6 - Parametreler (makale s. 10)', '',
        '| Parametre | Makale | Bizim deney |', '|---|---|---|',
        '| NP (N depo hariç müşteri sayısı) | 3N | '
        + ('3(N+1), kamuya açık C koduyla aynı' if config['algorithm']['population_size_rule']
           == '3 * n_nodes_including_depot' else '3N') + ' |',
        f"| F | 0.7 | {config['algorithm']['mutation_factor']} |",
        f"| CR | 0.7 | {config['algorithm']['crossover_rate']} |",
        f"| Strateji | rand/1/exp | {config['algorithm']['strategy']} |",
        f"| Ceza | 100 | {config['algorithm']['penalty']} |", f'| Tekrar | 10 | {repeats} |',
        '| MaxGen A/B/P/E/F | 200000 | ' + ', '.join(
            f"{group}: {config['max_generations_by_group'][group]}" for group in 'ABPEF') + ' |',
        f"| MaxGen M | 500000 | {config['max_generations_by_group']['M']} |",
        f"| Süre sınırı | Tablo 6'da belirtilmiyor | {limit_label} |", '',
    ]
    if data['summary'].get('is_partial'):
        scope = data['summary']
        coverage_lines = [
            '## Sınırlı doğrulama kapsamı', '',
            f"Bu çıktı {scope['run_count']}/{scope['planned_runs']} tamamlanmış koşunun sabit anlık kaydıdır. "
            f"Ana tablolar/grafikler, tüm {repeats} tekrarı tamamlanan {len(instances)}/{scope['planned_instances']} "
            f"problemin {scope['comparison_run_count']} koşusunu karşılaştırır. Makale değerleri de yalnız aynı problemlere aittir.",
            'Kapsam sonuç kalitesine göre seçilmemiştir; kayıt anında tüm tekrarları bitmiş her problem alınmıştır. '
            'Çalıştırma sırası küçükten büyüğe olduğundan bu alt küme küçük ve daha hızlı örneklere ağırlık verir. '
            'Sonuçlar 90 problemin tamamına veya büyük örneklere genellenemez. Eksik koşular başarısız ya da optimum sayılmaz.',
            'X1/X2 satırları yalnız burada ölçülen problemlerin alt küme ortalamasıdır; makaledeki tam tablo ortalaması değildir.', '',
            '| Grup | Ana karşılaştırmada | Planlanan problem | Eksik tekrarlı problem |', '|---|---:|---:|---:|']
        for group in GROUP_ORDER:
            coverage_lines.append(markdown_row([group,
                sum(row['group']==group for row in instances),
                sum(row['group']==group for row in data['coverage']),
                sum(row['group']==group for row in data['partial_instances'])]))
        coverage_lines.append('')
        if data['partial_instances']:
            coverage_lines += ['### Eksik tekrarlı problemler (ana karşılaştırma dışında)', '',
                'Aşağıdaki değerler yalnız bitmiş tekrarların betimsel özetidir. Makalenin 10 tekrarlı Best/Avg. değerleriyle '
                'eşit kapsamlı karşılaştırma değildir; çalışan veya yarım kalan koşular dahil edilmez.', '',
                '| Problem | Biten tekrar | BKS | Bitmiş tekrar Best | Bitmiş tekrar Avg. | SD |', '|---|---:|---:|---:|---:|---:|']
            for row in data['partial_instances']:
                coverage_lines.append(markdown_row([row['name'],f"{row['repeat_count']}/{repeats}",row['optimum'],
                                                     row['best'],format_number(row['avg']),format_number(row['std'])]))
            coverage_lines.append('')
        # Kapsam uyarısı raporun başında yer alır.
        lines[6:6] = [''] + coverage_lines
    if data['environment'].get('arithmetic_backend'):
        lines.extend(['## Hesaplama uygulaması ve süreler', '',
                      'Takas ve taşıma C ile hızlandırılmıştır; deney yönetimi, onarım ve rastgele sayılar Python içindedir. '
                      + ('Önceki Python sonuçları kaynak kaydıyla aktarılmıştır; toplam süreler farklı uygulama bölümleri içerir. '
                       if data['summary'].get('seconds_by_backend', {}).get('python', 0) > 0 else
                       'Bu deneyin bütün koşuları C hızlandırmalı Python ile hesaplanmıştır; eski koşulardan sonuç aktarılmamıştır. ')
                      + 'Süreler Python yönetimi ile C hesaplarını birlikte içerir; tamamı C ile yazılmış uygulamanın süresi değildir.', '',
                      '| Uygulama bölümü | Toplam aktif süre (s) |', '|---|---:|'])
        for backend, seconds in data['summary'].get('seconds_by_backend', {}).items():
            lines.append(markdown_row([backend, format_number(seconds)]))
        lines.append('')
    for number, groups, page in [(7, 'A', 10), (8, 'B', 11), (9, 'P', 11), (10, 'EFM', 12)]:
        rows = [row for row in instances if row['group'] in groups]
        if not rows:
            continue
        lines.extend([
            f'## Tablo {number} - {"/".join(groups)} (makale s. {page})', '',
            '| Problem | BKS | Makale Avg. | Makale Best | Bizim Avg. | Bizim Best | SD | Best sapma (%) | Avg. sapma (%) | Geçerli tekrar |',
            '|---|---:|---:|---:|---:|---:|---:|---:|---:|---|',
        ])
        for row in rows:
            lines.append(markdown_row([
                row['name'], row['optimum'], format_number(row['paper_avg']), row['paper_best'],
                format_number(row['avg']), row['best'] if row['best'] is not None else '-',
                format_number(row['std']), format_number(row['gap_best']), format_number(row['gap_avg']),
                f"{row['valid_runs']}/{row['repeat_count']}",
            ]))
        common = [row for row in rows if row['name'] != 'A-n45-k7'] if number == 7 else rows
        if number == 10:
            common = [row for row in rows if row['group'] == 'E']
        for label, subset in [('X1 (ölçülen alt küme)' if data['summary'].get('is_partial') else 'X1 (tümü)', rows), ('X2 (ölçülen ortak alt küme)' if data['summary'].get('is_partial') else 'X2 (makaledeki ortak alt küme)', common)]:
            if subset:
                means = [format_number(complete_mean(row[field] for row in subset))
                         for field in ['optimum', 'paper_avg', 'paper_best', 'avg', 'best']]
                gaps = [format_number(complete_mean(row[field] for row in subset))
                        for field in ['gap_best', 'gap_avg']]
                lines.append(markdown_row([label] + means + ['-'] + gaps + ['-']))
        lines.append('')

    lines.extend([
        '## Tablo 11 - Optimum bulunan problem sayıları (makale s. 12)', '',
        'Makalede Avg. sütunu tüm tekrarlarda optimum bulunan problem sayısıdır. '
        'Bizim tüm-tekrar sütunumuz aynı tanımı kendi tekrar sayımıza uygular.', '',
        '| Grup | Makale tüm 10 tekrarda | Makale en az 1 tekrarda | Bizim tüm tekrarlarda | Bizim en az 1 tekrarda |',
        '|---|---:|---:|---:|---:|',
    ])
    columns = ['paper_all_optimum', 'paper_best_optimum', 'all_optimum', 'best_optimum']
    for group in data['groups']:
        lines.append(markdown_row([group['name']] + [f"{group[field]}/{group['count']}" for field in columns]))
    lines.extend([markdown_row(['Toplam'] + [
        f"{sum(group[field] for group in data['groups'])}/{len(instances)}" for field in columns]), '',
        '## Tablo 12 - Çalışma süreleri (makale s. 13)', '',
        'Makale: 10 tekrarın ortalama CPU süresi. Bizim CPU ve geçen aktif süre ayrı sütunlardadır. '
        "Donanım ve Python/C farklıdır; bütçe ve durma koşulları Tablo 6'da belirtilir. Doğrudan hız üstünlüğü çıkarılamaz.", '',
        '| Problem | Makale ortalama CPU (s) | Bizim ortalama CPU (s) | Bizim ortalama geçen süre (s) | Durma nedenleri |',
        '|---|---:|---:|---:|---|',
    ])
    for row in instances:
        stops = ', '.join(f'{reason}: {count}' for reason, count in sorted(row['stops'].items()))
        lines.append(markdown_row([row['name'], format_number(row['paper_seconds']),
                                   format_number(row['cpu_seconds_avg']), format_number(row['seconds_avg']), stops]))
    return '\n'.join(lines) + '\n'


PAPER_ROUTE_INSTANCES = {
    'A': 'A-n33-k6', 'B': 'B-n38-k6', 'P': 'P-n76-k5',
    'E': 'E-n101-k14', 'F': 'F-n72-k4', 'M': 'M-n101-k10',
}


def submission_tables(main_data, extra_data):
    """Tablo 6–12 düzeni; iki deneyin farklı tekrar sayıları ayrı tutulur."""
    datasets = [('Ana', main_data), ('Ek', extra_data)]
    mc,ec=main_data['config'],extra_data['config']
    def np_label(config):
        return '3N' if config['algorithm']['population_size_rule']=='3 * n_customers_excluding_depot' else '3(N+1)'
    def limits(config,groups):
        values=[config['max_generations_by_group'][g] for g in groups]
        return str(values[0]) if len(set(values))==1 else ', '.join(f'{g}: {v}' for g,v in zip(groups,values))
    lines = ['# Makaledeki Tablo 6–12 ile karşılaştırma', '',
             f"Ana: {len(main_data['instances'])} problem × {mc['repeat_count']} tekrar. Ek: {len(extra_data['instances'])} problem × {ec['repeat_count']} tekrar. "
             'Tablolar yalnız bu problemlerin makaledeki CDELS sütunlarını karşılaştırır; '
             'diğer algoritmalar yeniden çalıştırılmamıştır. İki deney tek bir ortalamada birleştirilmez.', '',
             'Makale: Souza, Boeres ve Moraes (2023), s. 10–13. '
             'https://doi.org/10.1016/j.swevo.2023.101245', '',
             'Ölçülmemiş koşular sonuç gibi gösterilmez. Ana deneyde ek olarak tamamlanan '
             f"P-n50-k10 tekrarları aşağıda ayrı verilir. Ek deneyin {ec['repeat_count']} tekrarı, makalenin "
             '10 tekrarıyla aynı deneme fırsatı değildir. Bu çalışma sınırlı doğrulamadır.', '',
             '## Tablo 6 — Deney parametreleri (s. 10)', '',
             '| Parametre | Makale | Ana deney | Ek deney |', '|---|---|---|---|',
             markdown_row(['NP (N depo hariç)','3N',np_label(mc),np_label(ec)]),
             *[markdown_row([label,paper,mc['algorithm'][field],ec['algorithm'][field]]) for label,paper,field in
               [('F',0.7,'mutation_factor'),('CR',0.7,'crossover_rate'),('Strateji','rand/1/exp','strategy'),('Ceza',100,'penalty')]],
             markdown_row(['Tekrar',10,mc['repeat_count'],ec['repeat_count']]),
             markdown_row(['MaxGen A/B/P/E/F',200000,limits(mc,'ABPEF'),limits(ec,'ABPEF')]),
             markdown_row(['MaxGen M',500000,*[c['max_generations_by_group']['M'] if any(row['group']=='M' for row in data['instances']) else 'Ölçülmedi' for c,data in ((mc,main_data),(ec,extra_data))]]),
             markdown_row(['Süre kesmesi','Belirtilmiyor',*[('Yok' if c.get('time_limit_seconds') is None else c['time_limit_seconds']) for c in (mc,ec)]]),
             markdown_row(['Problem kapsamı',90,len(main_data['instances']),len(extra_data['instances'])]), '',
             'Bilinen optimum nesil sonunda durma hedefidir; referans rotaları aramaya verilmez. '
             'Kaynak kod/makale ayrımları report/ESLESTIRME.md içindedir.', '']
    for number, groups, page in [(7,'A',10),(8,'B',11),(9,'P',11),(10,'EFM',12)]:
        lines += [f'## Tablo {number} — {"/".join(groups)} sonuçları (s. {page})', '',
                  '| Deney | Problem | BKS | Makale Avg. (10) | Makale Best (10) | Bizim Avg. | Bizim Best | SD | Geçerli tekrar |',
                  '|---|---|---:|---:|---:|---:|---:|---:|---:|']
        for label, data in datasets:
            rows = [row for row in data['instances'] if row['group'] in groups]
            for row in rows:
                lines.append(markdown_row([label,row['name'],row['optimum'],format_number(row['paper_avg']),
                                           row['paper_best'],format_number(row['avg']),row['best'],
                                           format_number(row['std']),f"{row['valid_runs']}/{row['repeat_count']}"]))
            if rows:
                lines.append(markdown_row([label, f'Ölçülen alt küme ort. ({len(rows)} problem)',
                    *[format_number(complete_mean(row[field] for row in rows))
                      for field in ('optimum','paper_avg','paper_best','avg','best')], '-', '-']))
        lines += ['', 'SD: örnek standart sapma (n−1). Alt küme ortalamaları makaledeki tam '
                       'X1/X2 ortalamaları değildir. BKS sapması = 100 × (bulunan maliyet − BKS) / BKS.', '']
    lines += ['## Tablo 11 — Optimum bulunan problem sayıları (s. 12)', '',
              'Makaledeki Avg. ölçütü bütün 10 tekrarda, Best ölçütü en az bir tekrarda optimum '
              'bulunan problem sayısıdır. Paydalar yalnız aynı ölçülmüş alt kümelerdir.', '',
              '| Deney | Grup | Makale Avg. (tüm 10) | Makale Best (en az 1/10) | Bizim Avg. (tüm tekrarlar) | Bizim Best (en az bir) |',
              '|---|---|---:|---:|---:|---:|']
    fields=('paper_all_optimum','paper_best_optimum','all_optimum','best_optimum')
    for label,data in datasets:
        for group in data['groups']:
            lines.append(markdown_row([label,group['name'],*[f"{group[field]}/{group['count']}" for field in fields]]))
        lines.append(markdown_row([label,'Toplam',*[f"{sum(group[field] for group in data['groups'])}/{len(data['instances'])}" for field in fields]]))
    lines += ['', '## Tablo 12 — Ortalama CPU süreleri, saniye (s. 13)', '',
              f"Makale 10 tekrarın ortalamasıdır; Ana {mc['repeat_count']}, Ek {ec['repeat_count']} tekrarın ortalamasıdır. "
              'Donanım, derleyici, C/Python uygulaması ve rastgele diziler farklıdır. '
              'Bu tablo doğrudan hız üstünlüğü kanıtı değildir. Çözücü geçen aktif süreyi CPU süresinden ayrı saklar.', '',
              '| Deney | Problem | Makale ortalama CPU (s) | Bizim ortalama CPU (s) | Bizim ortalama geçen (s) |',
              '|---|---|---:|---:|---:|']
    for label,data in datasets:
        for row in data['instances']:
            lines.append(markdown_row([label,row['name'],format_number(row['paper_seconds']),
                                       format_number(row['cpu_seconds_avg']),format_number(row['seconds_avg'])]))
    lines += ['', '## Eksik tekrarlı problem: ana karşılaştırma dışında', '',
              '| Problem | Biten tekrar | BKS | Bitmiş tekrar Avg. | Bitmiş tekrar Best | SD |',
              '|---|---:|---:|---:|---:|---:|']
    for row in main_data['partial_instances']:
        lines.append(markdown_row([row['name'],f"{row['repeat_count']}/{main_data['config']['repeat_count']}",
                                   row['optimum'],format_number(row['avg']),row['best'],format_number(row['std'])]))
    lines += ['', '## Grafik eşleştirmesi ve yeniden üretilmeyen deneyler', '',
              'Şekil 7 (s. 14): üç satır ve iki sütunlu rota çözümü grafiği, '
              'grafikler/sekil7_rota_cozumleri.png içinde aynı türde üretilmiştir. '
              'Makaledeki P-n76-k5 ve E-n101-k14 için tamamlanmış koşumuz olmadığından '
              'bu panellerde P-n60-k10 ve E-n76-k10 kullanılmıştır. Diğer dört panel aynı problem adındadır. '
              'Aynı problemde bile rota yönü/sırası farklı olup toplam maliyet eşit olabilir.', '',
              'Şekil 6 ve Tablo 4–5 F–CR/strateji kalibrasyonunu gerektirir; bu tarama yapılmadığı için '
              'yeniden üretilmemiştir. Makalede deney sonucu olarak sütun grafik, histogram veya CPU dağılım '
              'grafiği bulunmadığından önceki yardımcı grafikler teslimden çıkarılmıştır. '
              'Tablo 13–15 diğer algoritmalarla istatistiksel karşılaştırmalardır; bu çalışma kapsamında hesaplanmamıştır.', '']
    return '\n'.join(lines)


def paper_route_panels(datasets):
    """Önce Şekil 7'deki örnek; yoksa ölçülen ek deneyden aynı gruptaki örnek."""
    entries = {entry['name']:entry for entry in read_json(PROJECT_ROOT/'data/paper90_instances.json')['instances']}
    panels=[]
    for group in GROUP_ORDER:
        choices=[(label,data,row) for label,data in datasets for row in data['instances']
                 if row['group']==group and row['best'] is not None]
        if not choices:
            panels.append({'group':group,'available':False});continue
        label,data,row=min(choices,key=lambda item:(item[2]['name']!=PAPER_ROUTE_INSTANCES[group],
                                                   item[0]!='Ek',item[2]['n'],item[2]['name']))
        route=sample_route([row],data['runs'],entries)
        panels.append({**route,'group':group,'available':True,'dataset':label,
                       'repeat_count':row['repeat_count'],
                       'paper_instance':PAPER_ROUTE_INSTANCES[group],
                       'same_paper_instance':row['name']==PAPER_ROUTE_INSTANCES[group]})
    return panels


def draw_figures(data, output, extra_data=None):
    """Makale Şekil 7 gibi 3×2 rota çizimi; ölçülmemiş kalibrasyon grafiği üretilmez."""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
    except ImportError as error:
        raise ValueError('Rota grafikleri için matplotlib gerekli.') from error
    datasets=[('Ana',data)] + ([('Ek',extra_data)] if extra_data is not None else [])
    panels=paper_route_panels(datasets)
    directory=output/'grafikler';directory.mkdir()
    figure,axes_grid=plt.subplots(3,2,figsize=(11,14))
    colors=['#1b48d6','#e88600','#197328','#d72927','#8c2bc4','#20a6ac','#ba3e92','#7f7f7f','#776b16','#4f1a24','#0b606b','#cf701a','#2b535d','#8b5971']
    for index,(axes,panel) in enumerate(zip(axes_grid.flat,panels)):
        letter=chr(ord('a')+index)
        if not panel['available']:
            axes.text(.5,.5,f"{panel['group']} grubu: tamamlanmış sonuç yok",ha='center',va='center',transform=axes.transAxes)
            axes.set_axis_off();continue
        coordinates={int(key):value for key,value in panel['coordinates'].items()}
        for route_index,route in enumerate(panel['routes']):
            if route:
                points=[coordinates[node] for node in [0]+route+[0]]
                axes.plot([p[0] for p in points],[p[1] for p in points],'-o',
                          color=colors[route_index%len(colors)],linewidth=1.25,markersize=2.6)
        axes.scatter(*coordinates[0],marker='s',s=54,color='#007f86',zorder=5)
        marker='' if panel['same_paper_instance'] else ' *'
        axes.set_title(f"({letter}) {panel['name']}{marker}\nMaliyet {panel['distance']} · {panel['dataset']}, {panel['repeat_count']} tekrar · tohum {panel['seed']}",fontsize=10)
        # Makaledeki gibi eş boyutlu panel kutuları; koordinat ölçekleri eksenlerde gösterilir.
        axes.set_aspect('auto');axes.margins(.09)
        axes.tick_params(labelsize=8)
    figure.suptitle('Şekil 7 düzeninde bulunan CVRP çözümleri',fontsize=14,y=.99)
    figure.text(.5,.025,'Kare: depo. Her renk bir araç rotasıdır. Panellerde en iyi tekrarın çözümü çizilmiştir.\n'
                '* P ve E panellerinde, makaledeki örnek yerine ölçtüğümüz farklı örnek kullanılmıştır.',
                ha='center',fontsize=9)
    figure.subplots_adjust(left=.07,right=.98,top=.945,bottom=.075,hspace=.32,wspace=.2)
    figure.savefig(directory/'sekil7_rota_cozumleri.png',dpi=200)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True, help='Deney kayıtlarının klasörü')
    parser.add_argument('--output', type=Path, required=True, help='Yeni analiz klasörü')
    parser.add_argument('--grafikler', action='store_true', help='Makale Şekil 7 düzeninde rota çizimi üret.')
    parser.add_argument('--extra-experiment', type=Path, help='Ayrı tutulacak tamamlanmış ek deney; ortak Tablo 6–12 çıktısı üretir.')
    parser.add_argument('--partial', action='store_true', help='Yalnız tüm tekrarları tamamlanmış problemleri karşılaştır; eksikleri ayrıca bildir.')
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error('Çıktı klasörü mevcut; yeni bir ad seçin.')
    try:
        data = analyze(args.experiment.resolve(), allow_partial=args.partial)
        extra = analyze(args.extra_experiment.resolve()) if args.extra_experiment else None
        # İki deney de doğrulanmadan çıktı klasörü oluşturulmaz.
        output.mkdir(parents=True)
        if extra is None:
            (output/'ozet.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            (output/'makale_karsilastirma.md').write_text(comparison_tables(data),encoding='utf-8')
        else:
            for name,value in [('ozet_ana.json',data),('ozet_ek.json',extra)]:
                (output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            (output/'karsilastirma.md').write_text(submission_tables(data,extra),encoding='utf-8')
        if args.grafikler:
            draw_figures(data,output,extra)
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f'Analiz tamamlanamadı: {error}\n')
    summary = {'ana':data['summary'],'ek':extra['summary']} if extra is not None else data['summary']
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
