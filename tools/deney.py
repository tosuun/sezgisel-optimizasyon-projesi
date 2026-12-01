"""Seçilen 65 problem için kayıtları doğrular, eksik tekrarları yürütür ve tabloyu üretir."""
import argparse
import csv
from contextlib import nullcontext
import json
import signal
from tempfile import NamedTemporaryFile
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import analiz
import run_fast

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "paper87"
COMPARISON = ROOT / "results" / "karsilastirma65.csv"
BATCH = run_fast.batch


def read(path):
    # JSON dosyasını okuyup Python verisine dönüştürür.
    return json.loads(path.read_text())


def task_config(base, name, seed):
    # Ana profilden tek problem ve tek tohum için koşu ayarı oluşturur.
    return dict(base, instances=[name], seeds=[seed], instance_count=1, repeat_count=1,
                planned_run_count=1, group_counts={name[0]: 1}, profile_id=f"paper87_{name}_{seed}")


def selected_instances(prepared):
    # Depo dahil en fazla 63 düğümlü problemleri ve M-n101-k10'u seçer.
    return [name for name in prepared["config"]["instances"]
            if prepared["entries"][name]["dimension"] <= 63 or name == "M-n101-k10"]


def inventory(prepared, names):
    # Eski ve yeni deneylerdeki sonuçları doğrular, ara kaydı olan koşuları bulur.
    records = {}
    partial = set()
    experiments = ROOT / "results" / "experiments"
    folders = sorted(experiments.glob("*/metadata.json"))
    for name in names:
        folders.extend(sorted((OUT / "runs").glob(f"{name}_seed*/*/metadata.json")))
    for metadata_path in folders:
        folder = metadata_path.parent
        meta = read(metadata_path)
        config = meta["config"]
        identity = meta["identity"]
        for field in ("algorithm", "max_generations_by_group", "known_optimum_early_stop",
                      "time_limit_seconds", "solution_id_convention"):
            if config[field] != prepared["config"][field]:
                raise ValueError(f"Uyuşmayan ayar: {folder.name} {field}")
        experiment_digest = BATCH.digest(identity)
        if (meta["experiment_id"] != config["profile_id"] + "-" + experiment_digest[:16]
                or folder.name != meta["experiment_id"]
                or identity["source_sha256"] != prepared["identity"]["source_sha256"]
                or identity["manifest_sha256"] != prepared["identity"]["manifest_sha256"]
                or identity["environment_sha256"] != BATCH.digest(meta["environment"])):
            raise ValueError(f"Deney kimliği doğrulanamadı: {folder}")
        if metadata_path.is_relative_to(OUT):
            name, = config["instances"]
            seed, = config["seeds"]
            profile = folder.parent / "config.json"
            if (config != task_config(prepared["config"], name, seed) or read(profile) != config
                    or folder.parent.name != f"{name}_seed{seed}"
                    or BATCH.file_hash(profile) != identity["profile_sha256"]):
                raise ValueError(f"Koşu profili uyuşmuyor: {folder}")
            run_dir = folder / "runs" / f"{name}_seed{seed}"
            # Ara kayda yalnız aynı deney kimliğiyle devam edilebilir.
            if (run_dir / "checkpoint.json").exists() and not (run_dir / "result.json").exists():
                current = BATCH.prepare_experiment(profile, ROOT, folder.parent)
                if current["identity"] != identity:
                    raise ValueError(f"Ara kaydın çalışma ortamı değişmiş: {folder}")
                partial.add((name, seed))
        for path in folder.glob("runs/*/result.json"):
            row = read(path)
            name, seed = row["run_identity"]["name"], row["run_identity"]["seed"]
            if name not in names:
                continue
            if (name not in config["instances"] or seed not in prepared["config"]["seeds"]
                    or (name, seed) in records):
                raise ValueError(f"Fazladan veya tekrarlı kayıt: {path}")
            run = analiz.inspect_run(path, prepared["entries"][name], experiment_digest, config)
            records[name, seed] = run
    return records, partial


class Paused(Exception):
    """All active workers must finish saving before the parent returns."""


def run_one(base, task, section, stopped):
    # Bir problem ve tohum için alt süreç başlatır ve sonucunu bekler.
    if stopped():
        raise Paused
    name, seed = task
    folder = OUT / section / f"{name}_seed{seed}"
    folder.mkdir(parents=True, exist_ok=True)
    config = task_config(base, name, seed)
    profile = folder / "config.json"
    if not profile.exists():
        BATCH.atomic_json(profile, config)
    elif read(profile) != config:
        raise ValueError(f"Koşu ayarları farklı: {profile}")
    prepared = BATCH.prepare_experiment(profile, ROOT, folder)
    result = prepared["directory"] / "runs" / f"{name}_seed{seed}" / "result.json"
    if stopped():
        raise Paused
    with (folder / "runner.log").open("a") as log:
        # Ctrl+C'yi ana süreç alır ve her alt sürece bir durdurma isteği iletir.
        with subprocess.Popen([sys.executable, "-B", __file__, "--worker", str(profile)],
                              stdout=log, stderr=log, start_new_session=True) as process:
            while process.poll() is None:
                if stopped():
                    process.terminate()
                    process.wait()
                    break
                try:
                    process.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
            if stopped() and process.returncode in (130, -signal.SIGTERM):
                raise Paused
            if process.returncode:
                raise RuntimeError(f"{name}, tohum {seed}: {folder / 'runner.log'}")
    return result


def finish_jobs(base, jobs, workers, stopped):
    # Eksik koşuları belirtilen süreç sayısıyla paralel çalıştırır.
    def run(task):
        # Tek koşu tamamlandığında ilerlemeyi ekrana yazar.
        run_one(base, task, "runs", stopped)
        print(f"Tamamlandı: {task}", flush=True)

    pool = ThreadPoolExecutor(workers)
    try:
        for _ in pool.map(run, jobs):
            pass
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    if stopped():
        raise Paused


def write_comparison(prepared, names, records):
    # Her problemin tekrarlarını özetleyip CSV'ye bir satır yazar.
    fields = ["kapsam", "name", "group", "repeat_count", "valid_runs", "optimum",
              "paper_best", "best", "paper_avg", "avg", "std", "optimum_runs",
              "paper_seconds", "cpu_seconds_avg"]
    temporary = None
    try:
        with NamedTemporaryFile("w", dir=COMPARISON.parent, newline="", encoding="utf-8",
                                delete=False) as output:
            temporary = Path(output.name)
            writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for name in names:
                runs = [records[name, seed] for seed in prepared["config"]["seeds"]]
                row = analiz.summarize_instance(prepared["entries"][name], runs)
                row["kapsam"] = "ek" if name == "M-n101-k10" else "ana"
                writer.writerow(row)
        # CSV tamamlanınca mevcut tablonun yerine koyar.
        temporary.replace(COMPARISON)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    # Komut seçeneklerine göre kayıtları doğrular veya eksikleri tamamlayıp tabloyu yazar.
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--workers", type=int, choices=(1, 2, 4))
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    stopping = False

    def request_stop(*_):
        # Aktif koşuların ilerlemelerini kaydederek durmasını ister.
        nonlocal stopping
        stopping = True

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, request_stop)

    run_fast.configure()
    if args.worker:
        summary = BATCH.run_experiment(args.worker, project_root=ROOT, output_root=args.worker.parent,
                                       execute=True, cancel_requested=lambda: stopping)
        if summary["status"] == "interrupted":
            raise SystemExit(130)
        if summary.get("terminal_runs") != 1 or summary["status"] != "completed":
            raise RuntimeError(summary)
        return

    prepared = BATCH.prepare_experiment(ROOT / "configs/dogrulama.json")
    if prepared["baseline_changed_files"] or any(x["status"] != "passed" for x in prepared["preflight"]):
        raise ValueError("Deney ön kontrolü başarısız")
    if args.execute:
        OUT.mkdir(parents=True, exist_ok=True)
    with BATCH.experiment_lock(OUT) if args.execute else nullcontext():
        names = selected_instances(prepared)
        config = prepared["config"]
        plan = [(name, seed) for name in names for seed in config["seeds"]]
        records, partial = inventory(prepared, names)
        jobs = [job for job in plan if job not in records]
        # Ara kaydı bulunan eksik koşulara öncelik verir.
        jobs.sort(key=lambda job: job not in partial)
        print(f"{len(names)} problem, {len(plan)} koşu: {len(records)} tamamlandı, "
              f"{len(jobs)} kaldı (ara kayıtlı {len(partial)}).", flush=True)
        if not args.execute:
            return
        if jobs:
            settings = OUT / "workers.json"
            workers = args.workers or (read(settings) if settings.exists() else 4)
            if workers not in (1, 2, 4):
                raise ValueError(f"Geçersiz süreç sayısı: {workers}")
            BATCH.atomic_json(settings, workers, replace=True)
            print(f"{workers} paralel süreç. Duraklatmak için Ctrl+C.", flush=True)
            try:
                finish_jobs(config, jobs, workers, lambda: stopping)
            except Paused:
                print("Duraklatıldı. İlerleme kaydedildi.", flush=True)
                return
            records, _ = inventory(prepared, names)
        write_comparison(prepared, names, records)
        print(f"Karşılaştırma tablosu: {COMPARISON}", flush=True)


if __name__ == "__main__":
    main()
