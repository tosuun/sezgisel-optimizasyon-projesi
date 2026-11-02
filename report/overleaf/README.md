# Overleaf rapor paketi

## Kullanım

1. Overleaf'te **New Project → Upload Project** ile ZIP dosyasını yükle.
2. Proje ayarlarında **Compiler: XeLaTeX**, ana dosya **main.tex** olsun.
3. Kapak bilgileri İbrahim Emir Tosun / 23118080074 olarak dolduruldu. Gerekirse `main.tex` başındaki `OgrenciAdi`, `OgrenciNo`, ders adı ve tarih alanlarını düzenleyebilirsin.
4. **Recompile** ile raporu oluştur.

ZIP içinde yalnız `main.tex`, `rotalar.png` ve bu açıklama bulunur. Grafik dosyasının adını değiştirme; `main.tex` ile aynı klasörde tut. Harici `.bib` dosyası gerekmez; kaynakça LaTeX içindedir.

## İçerik ve kapsam

- CVRP problemi, veri yapısı ve CDELS uygulaması.
- Makale/kaynak kod ayrımları, bağımsız uygunluk ve maliyet kontrolleri.
- Ana deney: 41 problem × 10 tekrar.
- Ek deney: 6 farklı problem × 3 tekrar; ana deneyle birleştirilmez.
- Makaledeki Tablo 6–12 numaralarıyla parametre, Avg./Best/SD, optimum ve CPU karşılaştırmaları.
- Şekil 7 türünde altı panelli rota grafiği; P/E için farklı ölçülmüş örnekler açıkça belirtilir.
- Eksik tekrarlı P-n50-k10 sonuçları ve doğrulamanın sınırları.

47 problemin 428 karşılaştırma koşusu ve ayrı saklanan altı koşu, toplam 434 terminal kayıttan değerlendirilmiştir. Sayısal tablolar, projenin doğrulanmış `ozet_ana.json` ve `ozet_ek.json` kayıtlarından oluşturulmuştur. Kalibrasyon taraması ve diğer algoritmalarla istatistiksel testler yapılmış gibi gösterilmez.

Kapakta İbrahim Emir Tosun ve 23118080074 bilgileri bulunur.

Overleaf resmi yönergeleri:
- https://www.overleaf.com/learn/latex/Kb/Uploading_a_project
- https://docs.overleaf.com/getting-started/recompiling-your-project/selecting-a-tex-live-version-and-latex-compiler
