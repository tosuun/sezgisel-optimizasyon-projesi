# CDELS — CVRP doğrulama projesi

Makaledeki yöntemin Python uygulaması ve sınırlı kapsamlı doğrulaması. Takas/taşıma hesapları C ile hızlandırılabilir; paralel hesaplama kullanılmaz. İkinci probleme uyarlama bu teslimin kapsamı değildir.

## Teslimde okunacak dosyalar

- [Web sunumu](sunum-web/CDELS-Sunum.html) — tarayıcıda açılır; 20 bölüm, yaklaşık 13 dakika. Ok tuşlarıyla ilerle; `N` konuşmacı notları, `F` tam ekran.

- [Derlenmiş PDF raporu](report/DOGRULAMA.pdf)
- [Overleaf ZIP paketi](report/overleaf/overleaf_rapor.zip) ve [LaTeX kaynak kodu](report/overleaf/main.tex)
- [Makaledeki Şekil 7 türünde rota grafikleri](results/grafikler/sekil7_rota_cozumleri.png)
- [Kaynak kod–makale eşleştirmesi ve uygulama kararları](report/ESLESTIRME.md)

Ana karşılaştırma **41 problem × 10 tekrar**, ek karşılaştırma **6 farklı problem × 3 tekrar** içerir. Bu 428 koşunun tamamında optimum bulunmuştur. Ayrıca P-n50-k10'un eksik tekrarlı altı koşusu ayrı saklanır; toplam 434 terminal kayıt vardır. İki deneyin ortalamaları birleştirilmez. Bu sonuçlar 90 problemin tamamının tekrarı değildir.

## Dosya düzeni

| Klasör | İçerik |
|---|---|
| `configs/` | Özgün 90×10, tamamlanan 6×3 ve ayrı 90×10 Colab planı |
| `data/` | CVRPLIB girdileri, referans çözümleri, veri listesi ve makale değerleri |
| `src/` | Problem hesabı, operatörler, yerel arama, çözücü ve C hızlandırıcısı |
| `tools/` | C ile toplu çalıştırma, Colab yedekleme ve sonuç analizi |
| `tests/` | 86 otomatik test ve sabit C referans çıktıları |
| `report/` | Tek doğrulama raporu ve yöntem kararları |
| `sunum-web/` | İnternetsiz açılabilen tek dosyalık web sunumu ve düzenlenebilir `dist/` kaynakları |
| `results/grafikler/` | Tek 3×2 rota figürü; makalede olmayan yardımcı grafikler kaldırılmıştır |
| `results/ozet_ana.json`, `results/ozet_ek.json` | İstatistikler, kullanılan ham dosyalar ve SHA256 özetleri |
| `results/experiments/` | İki deneyin değiştirilmeyen terminal sonuçları ve kaynak kayıtları |

Tablo 6–12 karşılaştırmaları PDF ve Overleaf raporundadır. Bunları tekrarlayan Markdown raporu ve tablo dosyası proje dışında arşivlenmiştir; analiz komutu gerektiğinde tabloları yeniden üretir. Eski rapor/grafikler, günlükler ve ara kayıtlar da proje dışında yedeklidir. Aktarılan Python sonuçlarının asılları `migration/originals/` içinde korunur; bunlar analizde kaynak doğrulaması için kullanılır. `configs/dogrulama.json` özgün 900 koşuluk plandır; tamamlandığı anlamına gelmez.

## Kodu inceleme sırası

`configs` → `data` → `instance_io.py` → `problem.py` → `operators.py` → `local_search.py` → `solver.py` → `native_search.py` / `search_native.c` → `run_experiments.py` / `tools/run_fast.py` → `tools/analiz.py`.

`run_pilot.py`, kısa kontrollerin yanında toplu deneyin bağımsız çözüm denetimini sağlar.

## Kurulum ve kontrol

Python 3.12+ gerekir. Arama standart kütüphane kullanır; C hızlandırıcı için `cc` (Apple clang/GCC), grafikler için `matplotlib` gerekir. Python paketini `python3 -m pip install -r requirements.txt` ile kurabilirsin. Derlenmiş kitaplık proje dışındaki geçici önbellekte üretilir.

Mevcut Mac ortamında, proje klasöründen testler:

```bash
../sezgisel-opt-env/bin/python3 -B -m unittest discover -s tests -q
```

Tablo ve rota figürünü ham sonuçlardan yeniden üretme (optimizasyon başlamaz; çıktı klasörü yeni olmalı):

```bash
../sezgisel-opt-env/bin/python3 -B tools/analiz.py \
  --experiment results/experiments/paper90_author_aligned_v1-99aa64829080abbb --partial \
  --extra-experiment results/experiments/extra6_3repeats_v1-b7d27af3587fb825 \
  --output results/yeniden_analiz --grafikler
```

Ek deneyin çalıştırma komutu aşağıdadır. Aynı ortam/kod/veriyle mevcut 18 sonuç denetlenip atlanır; yeni ortamda yeni deney kimliği oluşur ve hesaplama yeniden yapılır. Süre sınırı yoktur, uzun sürebilir.

```bash
../sezgisel-opt-env/bin/python3 -B tools/run_fast.py configs/ek_dogrulama.json --execute
```

## Makaleyle görsel eşleştirme

Şekil 7'nin 3×2 rota grafiği türü kullanılmıştır. P ve E panellerinde ölçtüğümüz farklı örnekler açıkça işaretlidir. Şekil 6'daki F–CR kalibrasyon taraması yapılmadığı için ona ait grafik üretilmemiştir. Ayrıntılar rapordadır.

Kaynak: Souza, Boeres ve Moraes (2023), *A robust algorithm based on Differential Evolution with local search for the Capacitated Vehicle Routing Problem*. [DOI](https://doi.org/10.1016/j.swevo.2023.101245). [Yazar kodu](https://github.com/israelpereira55/CDELS), commit `9c605e3283cac03d0605128dc05cb3cd180411bb`. MIT bildirimi [LICENSE-CDELS.txt](LICENSE-CDELS.txt) içinde korunur.

## Overleaf kullanımı

`report/overleaf/overleaf_rapor.zip` dosyasını Overleaf'te **New Project → Upload Project** ile yükle. Derleyici **XeLaTeX**, ana dosya **main.tex** olsun. Kapak İbrahim Emir Tosun / 23118080074 bilgileriyle doldurulmuştur. Gerekirse dosyanın başındaki `OgrenciAdi` ve `OgrenciNo` alanlarını düzenleyebilirsin. PDF 10 sayfadır. ZIP yalnız kaynak, rota görseli ve yönerge içerir; derleme günlükleri eklenmemiştir.

## Colab üzerinde 90×10 deney

[Colab notebook’u](colab_dogrulama.ipynb) hücrelerini sırayla çalıştır. GitHub’a gönderildikten sonra [Colab’da aç](https://colab.research.google.com/github/tosuun/sezgisel-optimizasyon-projesi/blob/main/colab_dogrulama.ipynb). CPU çalışma zamanı seç; GPU/TPU kullanılmaz. `CALISTIR = True`, bütün deney için `KOSU_SINIRI = None`; ilk kontrol için `1` kullanılır.

`configs/colab_dogrulama.json`, aynı algoritma/nesil bütçesi ve 1–10 tohumlarıyla 90×10 yeni deneydir. Mac sonuçları bu deneye aktarılmaz. `tools/run_colab.py` hesaplamayı yerel Colab diskinde yapar, yaklaşık 120 saniyede bir ve normal kapanışta Drive / `CDELS-Colab/snapshots/` altına üç dönen ZIP yedeği yazar. Ani kapanışta son yedekten sonraki ilerleme kaybolabilir. Drive erişimi başarısızsa güvenli durdurma istenir.

Notebook ilk Git commit’ini sabitler. Yeni oturumda önce eski oturumu sonlandır; aynı deneyi iki notebook’ta eşzamanlı çalıştırma. Uyumlu ortamda yedek geri yüklenir, tamamlanan koşular denetlenip atlanır ve ara kayıt varsa RNG/popülasyon korunur. Kod, veri, ayar, Python sürümü/mimarisi veya C ikili dosyası değişirse yeni kimlik oluşur; sonuçlar otomatik birleştirilmez. Bozuk yedekler bulunduğunda sessizce sıfırdan başlanmaz.

Colab ortam politikası, geçici VM adını ve çekirdek sürümünü deney kimliğine katmaz; gerçek CPU, paketler ve bütün ortam bilgisi `sessions/` kayıtlarında saklanır. Donanım oturumlar arasında değişebildiği için süreler tek donanım karşılaştırması değildir. Eski profillerin kimlik politikası değiştirilmez. Yeni sonuçlar analiz hücresinde ayrı tablo ve rota grafiği üretir; Mac raporu/sunumu kendiliğinden güncellenmez.

Colab’ın kesintisiz çalışma veya M5’ten yüksek hız garantisi yoktur. Ücretsiz çalışma zamanı uygunluğa göre en fazla 12 saat sürebilir; 900 koşu birden fazla oturum gerektirebilir. [Resmî Colab kullanım sınırları](https://research.google.com/colaboratory/faq.html).
