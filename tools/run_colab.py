"""Colab CPU çalıştırıcısı: yerel hesaplama, dönen ZIP yedeği, ayrı oturum kaydı."""
import argparse
import json
import os
from pathlib import Path
import signal
import shutil
import sys
import tempfile
import threading
import time
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import run_fast

batch = run_fast.batch


def compatible_environment(actual):
    """VM adı/çekirdek sürümü değişebilir; Python ve C uygulaması aynı kalmalı."""
    return {key: actual[key] for key in
            ('python_version', 'python_implementation', 'machine', 'arithmetic_backend')} | {
        'colab_environment_policy': 'portable_v1',
        'timing_note': 'CPU model and package inventory are recorded per session. '
                       'CPU times may span different Colab machines; not a homogeneous hardware benchmark.'}


def snapshot(directory, backup):
    """Yalnız tam JSON kayıtlarını al; süreç kilidi ve büyüyen olay günlüğünü taşıma."""
    if not (directory / 'metadata.json').exists():
        return
    backup.mkdir(parents=True, exist_ok=True)
    sequence = time.time_ns()
    with tempfile.TemporaryDirectory(prefix='cdels-backup-') as temporary:
        local = Path(temporary) / 'backup.zip'
        with zipfile.ZipFile(local, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            archive.comment = str(sequence).encode()
            for path in sorted(directory.rglob('*.json')):
                if path.name == 'lock.json':
                    continue
                # Atomik değiştirilen JSON'u tek açılışta oku; yarım kayıt yedekleme.
                data = path.read_bytes()
                json.loads(data)
                archive.writestr(path.relative_to(directory).as_posix(), data)
        with zipfile.ZipFile(local) as archive:
            if archive.testzip() is not None:
                raise RuntimeError('Yerel yedek doğrulanamadı.')
        # Üç dönen yedek: aktarım kesilirse önceki yuvalar korunur.
        slots = [backup / f'backup_{i}.zip' for i in range(3)]
        target = min(slots, key=lambda p: p.stat().st_mtime_ns if p.exists() else -1)
        pending = backup / f'.upload-{uuid.uuid4().hex}.tmp'
        try:
            shutil.copyfile(local, pending)
            os.replace(pending, target)
        finally:
            pending.unlink(missing_ok=True)


def restore(directory, backup, identity):
    """En yeni sağlam yedeği aç; uyumsuz kimliği veya güvensiz yolu kabul etme."""
    if (directory / 'metadata.json').exists():
        return False
    candidates = []
    backups = list(backup.glob('backup_*.zip'))
    for path in backups:
        try:
            with zipfile.ZipFile(path) as archive:
                candidates.append((int(archive.comment), path))
        except (OSError, ValueError, zipfile.BadZipFile):
            print(f'Okunamayan yedek atlandı: {path.name}', flush=True)
    for _, path in sorted(candidates, reverse=True):
        try:
            with zipfile.ZipFile(path) as archive:
                if archive.testzip() is not None:
                    raise zipfile.BadZipFile('CRC denetimi başarısız')
                metadata = json.loads(archive.read('metadata.json'))
                if metadata['identity'] != identity:
                    raise batch.ValidationFailure('Yedek kimliği değişmiş; sonuçlar birleştirilmedi.')
                for info in archive.infolist():
                    relative = Path(info.filename)
                    if relative.is_absolute() or '..' in relative.parts or info.is_dir():
                        raise ValueError('Yedekte geçersiz yol var.')
                    json.loads(archive.read(info))
                directory.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=directory.parent) as temporary:
                    staged = Path(temporary) / 'restored'
                    staged.mkdir()
                    for info in archive.infolist():
                        if Path(info.filename).name == 'lock.json':
                            continue
                        destination = staged / info.filename
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        destination.write_bytes(archive.read(info))
                    if directory.exists():
                        if any(directory.iterdir()):
                            raise RuntimeError('Yerel klasör boş değil; üzerine geri yükleme yapılmadı.')
                        directory.rmdir()
                    os.replace(staged, directory)
                print(f'İlerleme geri yüklendi: {path.name}', flush=True)
                return True
        except (OSError, KeyError, json.JSONDecodeError, zipfile.BadZipFile) as error:
            print(f'Bozuk yedek atlandı: {path.name}: {error}', flush=True)
    if backups:
        raise RuntimeError('Sağlam yedek bulunamadı; sıfırdan başlatılmadı.')
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('--backup-root', type=Path, required=True)
    parser.add_argument('--output-root', type=Path, default=Path('/content/cdels-results'))
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--restore', action='store_true', help='Önceki oturum kapanmışsa yedeği geri yükle.')
    parser.add_argument('--max-runs', type=int)
    parser.add_argument('--backup-seconds', type=float, default=120)
    args = parser.parse_args()
    if args.backup_seconds < 10:
        parser.error('Yedekleme aralığı en az 10 saniye olmalı.')
    run_fast.configure()
    actual = batch.environment()
    batch.environment = lambda: compatible_environment(actual)
    source_hashes = batch.source_hashes
    batch.source_hashes = lambda: {**source_hashes(), 'tools/run_colab.py': batch.file_hash(__file__)}
    prepared = batch.prepare_experiment(args.config, output_root=args.output_root)
    directory = prepared['directory']
    backup = args.backup_root.resolve() / prepared['experiment_id']
    print(f"Deney: {prepared['experiment_id']}\nYerel sonuç: {directory}\nKalıcı yedek: {backup}", flush=True)
    print('CPU modeli oturumlar arasında değişebilir; süreleri tek donanım ölçümü saymayın.', flush=True)
    if not args.execute:
        print(json.dumps(batch.run_experiment(args.config, output_root=args.output_root), ensure_ascii=False, indent=2))
        return
    if prepared['baseline_changed_files'] or any(x['status'] != 'passed' for x in prepared['preflight']):
        raise batch.ValidationFailure('Kod/veri ön kontrolü başarısız; deney başlatılmadı.')
    if args.restore:
        restore(directory, backup, prepared['identity'])
    elif backup.exists() and any(backup.glob('backup_*.zip')) and not (directory / 'metadata.json').exists():
        raise RuntimeError('Kalıcı ilerleme var. Önceki oturumu kapattıktan sonra --restore kullanın.')
    directory.mkdir(parents=True, exist_ok=True)
    session_id = uuid.uuid4().hex
    batch.atomic_json(directory / 'sessions' / f'{session_id}.json', {
        'session_id': session_id, 'started_utc': batch.utc_now(), 'actual_environment': actual,
        'environment_policy': 'portable_v1', 'backup_interval_seconds': args.backup_seconds})
    stop, finished = threading.Event(), threading.Event()
    failures = []

    def save_periodically():
        while not finished.wait(args.backup_seconds):
            try:
                snapshot(directory, backup)
                print('İlerleme kalıcı depoya yedeklendi.', flush=True)
            except Exception as error:
                failures.append(error)
                stop.set()
                print(f'Yedekleme başarısız; güvenli durdurma istendi: {error}', flush=True)
                return

    def request_stop(*_):
        stop.set()
        print('Durdurma istendi; aktif hedef bitince kayıt ve yedek alınacak.', flush=True)

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    worker = threading.Thread(target=save_periodically, daemon=True)
    worker.start()
    last = {'id': None, 'time': 0}

    def progress(value):
        now = time.monotonic()
        if value['run_id'] != last['id'] or now - last['time'] >= 10:
            print(f"{value['run_id']}: nesil {value['generations']}, en iyi {value['best_distance']}, "
                  f"{value['elapsed_seconds']:.1f} s (C hızlandırmalı)", flush=True)
            last.update(id=value['run_id'], time=now)

    try:
        summary = batch.run_experiment(args.config, execute=True, max_runs=args.max_runs,
                                       output_root=args.output_root, cancel_requested=stop.is_set,
                                       progress_callback=progress)
        print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    finally:
        finished.set()
        worker.join()
        snapshot(directory, backup)
    if failures:
        raise RuntimeError('Oturum sırasında yedekleme hatası oluştu.') from failures[0]
    if summary.get('status') in {'preflight_failed', 'previous_error_requires_retry', 'error'} or summary.get('preflight_errors'):
        raise SystemExit(2)


if __name__ == '__main__':
    main()
