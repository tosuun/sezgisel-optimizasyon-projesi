# CDELS ile Kapasiteli Araç Rotalama: Makale Sonuçlarının Deneysel Doğrulanması

**Ders:** BM368 - Sezgisel Optimizasyon Algoritmaları  
**Öğrenci:** İbrahim Emir Tosun (`23118080074`)  
**Doğrulanan Makale:** I. P. Souza, M. C. S. Boeres ve R. E. N. Moraes (2023), *A robust algorithm based on Differential Evolution with local search for the Capacitated Vehicle Routing Problem*, Swarm and Evolutionary Computation, 77, 101245. [DOI](https://doi.org/10.1016/j.swevo.2023.101245) | [Yazar Kodu](https://github.com/israelpereira55/CDELS/tree/9c605e3283cac03d0605128dc05cb3cd180411bb)

Bu proje, Souza, Boeres ve Moraes'in (2023) Kapasiteli Araç Rotalama Problemi (CVRP) için yayımladığı **CDELS** (*Combinatorial Differential Evolution with Local Search*) sonuçlarını bağımsız bir Python (+ C hızlandırmalı yerel arama) uygulamasıyla yeniden üretmekte ve doğrulamaktadır.

## Teslim İçeriği

| Klasör / Dosya | İçerik |
|---|---|
| [rapor/CDELS_rapor.pdf](rapor/CDELS_rapor.pdf) | 4 sayfalık doğrulama raporu (LaTeX kaynağı: [rapor/CDELS_rapor.tex](rapor/CDELS_rapor.tex)) |
| [sunum/CDELS_sunum.pdf](sunum/CDELS_sunum.pdf) | 18 sayfalık proje sunumu (17 ana slayt + 65 örnekli Ek Tablo; etkileşimli sürüm: [sunum/CDELS_sunum.html](sunum/CDELS_sunum.html)) |
| [src/](src/) | CDELS Python uygulaması (`problem.py`, `operators.py`, `local_search.py`, `solver.py`, `instance_io.py`, `run_experiments.py`, `run_pilot.py`) ve `ctypes` tabanlı C yerel arama hızlandırması (`native_search.py`, `search_native.c`) |
| [tools/](tools/) | Deney yöneticisi ([tools/deney.py](tools/deney.py)), bağımsız rota/kayıt denetimi ([tools/analiz.py](tools/analiz.py)) ve C köprüsü ([tools/run_fast.py](tools/run_fast.py)) |
| [configs/dogrulama.json](configs/dogrulama.json) | 90 örnekli makale profili, algoritma parametreleri ve kaynak kod SHA-256 tabanı |
| [data/](data/) | 90 adet CVRPLIB `.vrp`/`.sol` veri dosyası, [örnek listesi](data/paper90_instances.json) ve [makale referans değerleri](data/paper90_reference_results.csv) |
| [results/karsilastirma65.csv](results/karsilastirma65.csv) | 65 problem × 10 tohum nihai karşılaştırma tablosu (ham doğrulanmış kayıtlar `results/experiments/` ve `results/paper87/` altında) |
| [tests/](tests/) | 79 otomatik birim testi (yazar C referans koduyla 560 diferansiyel test senaryosu ve 500 rastgele planda Python–C eşdeğerlik testi dâhil) |

## Deney Kapsamı ve Temel Bulgular

| Kapsam | Seçim | Problem | Tekrar | Toplam Koşu |
|---|---|---:|---:|---:|
| Ana deney | Makaledeki depo dâhil en fazla 63 düğümlü bütün örnekler | 64 | 10 | 640 |
| Ek deney | M grubunun en küçük örneği (`M-n101-k10`) | 1 | 10 | 10 |
| **Toplam** | **6 CVRPLIB veri grubu (`A, B, P, E, F, M`)** | **65** | **10** | **650** |

- **Optimum başarısı:** 650 tam koşunun tamamı (**%100**, σ = 0) bilinen kesin optimuma (BKS) ulaşmıştır. Ek olarak 4 büyük örnekte yürütülen 13 kısmi koşunun tamamı da optimuma ulaşmıştır (**663/663**).
- **Makale eşleşmesi:** En iyi mesafe **65/65** örnekte, ortalama mesafe **64/65** örnekte makaleyle birebir eşleşmiştir. Tek fark olan `P-n55-k10` örneğinde makale ortalaması `694,1` (9/10 optimum), bu çalışmanın ortalaması `694,0` (10/10 optimum; %0,014 daha iyi) olarak elde edilmiştir.
- **Yazar kodu hizalaması ve hızlandırma:** Yazarların açık kaynak C kodu (`commit 9c605e3`) ile 560 diferansiyel test senaryosunda %100 uyum doğrulanmıştır. Yalnızca deterministik `O(N²)` takas ve taşıma yerel aramaları C diline (`src/search_native.c`, `-O3`) alınıp Python'ın yerleşik `ctypes` modülüyle bağlanmış; `A-n32-k5` üzerinde **7,5×** hızlanma (bit-düzeyinde aynı rota ve RNG akışı), `B-n57-k7` üzerinde 4 süreçle **2,35×** paralel hızlanma ölçülmüştür.

Algoritma ayarları makaleyle birebir aynıdır: `DE/rand/1/exp`, `F = 0,7`, `CR = 0,7`, `NP = 3N` (depo hariç), `Penalty = 100`, bilinen optimumda erken durma, üst sınır M grubunda `500.000`, diğer gruplarda `200.000` nesil.

## Çalıştırma ve Doğrulama

**Gereksinimler:** Python 3.9+ *(deneyler Python 3.12 ile üretilmiştir; doğrulama ve testler harici Python paketi gerektirmez)* ve sistem C derleyicisi (`cc`).

1. **Tüm kayıtları ham koordinatlardan bağımsız olarak doğrulama:**
   ```sh
   python3 -B tools/deney.py
   ```
   *(Beklenen çıktı: `65 problem, 650 koşu: 650 tamamlandı, 0 kaldı (ara kayıtlı 0).`)*

2. **Kayıtları doğrulayıp karşılaştırma tablosunu (`results/karsilastirma65.csv`) yeniden üretme (eksik koşu varsa tamamlama):**
   ```sh
   python3 -B tools/deney.py --execute
   ```
   Eksik bir koşu yürütülürken `--workers 1|2|4` seçilebilir ve `Ctrl+C` ile duraklatılıp kaldığı yerden devam edilebilir.

3. **Tüm birim testlerini ve 560 diferansiyel hizalama testini çalıştırma:**
   ```sh
   python3 -B -m unittest discover -s tests -q
   ```
   *(Beklenen çıktı: `Ran 79 tests ... OK`)*

## Karşılaştırma Tablosunun Ham Kaynakları

Ham sonuç kayıtları üretildikleri aşamaya göre üç dizinde saklanır ve [tools/analiz.py](tools/analiz.py) tarafından dosya özetleri, kapasite kısıtları, müşteri tekilliği ve TSPLIB95 mesafeleri bakımından tek tek denetlenir:

| Kayıt Kaynağı | Tamamlanmış Koşu | 65'lik Tabloda Kullanılan |
|---|---:|---:|
| [İlk 90 problem deneyi](results/experiments/paper90_author_aligned_v1-99aa64829080abbb/) | 416 | 416 |
| [Altı problemde üçer tekrarlı ek deney](results/experiments/extra6_3repeats_v1-b7d27af3587fb825/) | 18 | 12 |
| [Paralel C-hızlandırmalı koşular](results/paper87/runs/) | 229 | 222 |
| **Toplam** | **663** | **650** |

Ek deneyden gelen 12 kayıt `A-n60-k9`, `B-n57-k7`, `P-n60-k10` ve `M-n101-k10` problemlerinin ilk üçer tohumudur (kalan 6 kayıt `E-n76-k10` ve `F-n72-k4` kısmi koşularıdır). Paralel ölçeklenme ölçümleri (`B-n57-k7`, 1/2/4 süreç) [results/paper87/benchmark/](results/paper87/benchmark/) klasöründedir.

## Kaynak ve Lisans

I. P. Souza, M. C. S. Boeres ve R. E. N. Moraes (2023), *A robust algorithm based on Differential Evolution with local search for the Capacitated Vehicle Routing Problem*, Swarm and Evolutionary Computation, 77, 101245. [Makale](https://doi.org/10.1016/j.swevo.2023.101245) · [Yazarların Kaynak Kodu](https://github.com/israelpereira55/CDELS/tree/9c605e3283cac03d0605128dc05cb3cd180411bb) · [Lisans](LICENSE-CDELS.txt).
