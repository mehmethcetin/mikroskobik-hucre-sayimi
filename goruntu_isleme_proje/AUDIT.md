# Veri, deney ve teslim denetimi (seed 14049)

## Kaynak arşiv ve veri ön incelemesi
- Kullanılan kaynak: Cell Tracking Challenge `Fluo-N2DH-GOWT1` eğitim arşivi.
- Sequence 01: 92 görüntü; Sequence 02: 92 görüntü.
- İlk incelemede görüntü boyutu 1024 × 1024 piksel ve veri tipi `uint8` olarak doğrulandı.
- Referans hücre sayıları `01_GT/TRA` ve `02_GT/TRA` içindeki `man_track###.tif` etiket görüntülerinde sıfır dışındaki farklı pozitif etiketler sayılarak hesaplandı.
- Ham eğitim arşivi, orijinal görüntüler ve anotasyonlar teslim ZIP'ine/GitHub'a dahil edilmemiştir.

## Veri bölünmesi
- Öğrenci numarasının son beş hanesi: `12023`.
- Yönerge seed formülü: `12023 + 2026 = 14049`.
- Geliştirme: Sequence 01, 10 kare.
- Doğrulama: Sequence 01, 5 kare.
- Test: Sequence 02, üç ayrı ardışık beş-karelik blok, toplam 15 kare.
- Test blokları: `004–008`, `068–072`, `078–082`.
- Geliştirme/doğrulama grupları ve test blokları arasındaki gerekli zamansal boşluklar korunmuştur.
- Bütün seçili kareler `results/selected_frames.csv` içinde kaydedilmiştir.

## Kod denetiminde düzeltilen noktalar
1. Test kareleri seçim yordamında yanlışlıkla `seed + 1` kullanılıyordu. Yönergedeki tek seed değerine uygun olarak doğrudan `14049` kullanımı sağlandı ve veri seçimi, deneyler, doğrulama ve test tahminleri yeniden üretildi.
2. Görüntüler zaten `uint8` iken önceki kod her kareyi yüzde 0,5–99,5 yoğunluk aralığına göre ölçekliyordu. Bu, baseline Otsu işlemine istenmeyen ek kontrast dönüşümü katabilirdi. Kod, `uint8` görüntülerde özgün piksel değerlerini koruyacak şekilde düzeltildi.
3. TIFF LZW okuma uyumsuzluğunda OpenCV okuma yolu kullanıldı. Okunan görüntülerin boyutları ve veri tipleri kontrol edildi.

## Kontrollü deneyler ve doğrulama
- 16 kontrollü deney, 10 geliştirme karesinin tamamında çalıştırıldı.
- En düşük geliştirme MAE: E15, MAE `2.700`, RMSE `3.4205`.
- Üç aday pipeline, aynı beş doğrulama karesinde karşılaştırıldı.
- Pipeline A: MAE `5.800`, RMSE `8.136`, ortalama süre `0.0099` sn.
- Pipeline B: MAE `24.800`, RMSE `25.822`, ortalama süre `0.0282` sn.
- Pipeline C: MAE `2.600`, RMSE `2.7928`, ortalama süre `0.0110` sn; doğrulama MAE ölçütüne göre seçildi.
- Nihai parametreler `results/final_pipeline.json` içindedir.

## Test kilidi ve değerlendirme sırası
- Test tahminleri ve nihai pipeline, test referans anotasyonları okunmadan önce yerel Git commit'i `b74518ec1d1ab3c1e5aecdd65fc3cc3c80843e50` içinde kaydedildi.
- Kilit manifestindeki SHA-256 değerleri test değerlendirmesinden önce yerel dosyalarla eşleşti:
  - `final_pipeline.json`: `9ac057fbf9007c5e622092774be65fd285bee383028c4af00433d83f6b4400d2`
  - `test_predictions_locked.csv`: `218a33ef14b9597f819bb25b340ac833b76d6706a5837832b814e46a97643467`
- Yerel kilit doğrulamasından sonra Sequence 02 test referans anotasyonları okundu ve sonuçlar hesaplandı.
- **Sınırlama:** GitHub uzak deposu bu çalışma ortamında bağlı değildi. Bu nedenle kilit commit'inin test anotasyonları okunmadan önce GitHub'a gönderildiği doğrulanamadı. Yerel commit sırası ve SHA-256 kontrolü kanıtlanabilir; yönergedeki uzak GitHub gönderim sırası birebir yerine getirilmiş olarak sunulmamaktadır.

## Bağımsız test sonuçları
- 15 test karesi için gerçek referans sayıları, baseline tahminleri, nihai pipeline tahminleri ve mutlak hatalar `results/test_results.csv` içindedir.
- Özet metrikler `results/test_summary_metrics.csv` içindedir.
- Baseline: MAE `20.333`, RMSE `21.060`, Bias `+20.333`, exact-count accuracy `%0.0`, ortalama süre `0.0081` sn.
- Nihai pipeline: MAE `3.867`, RMSE `5.125`, Bias `-2.933`, exact-count accuracy `%13.3`, ortalama süre `0.0110` sn.
- Nihai pipeline'ın test MAE değeri baseline'a göre yaklaşık `%81.0` daha düşüktür. Bununla birlikte ortalama kare işleme süresi yaklaşık `0.0029` sn daha uzundur.
- Üç zamansal test bloğunun grafikleri ve başarılı/zorlayıcı örnek görselleri `results/` klasöründedir.

## Rapor ve notebook durumu
- Raporun beş zorunlu veri tablosu doldurulmuştur: kare seçimi, deney karşılaştırması, doğrulama karşılaştırması, 15 test karesi ve test özet metrikleri.
- Performans metriklerini açıklayan ek tablo da doldurulmuştur.
- Zorunlu akış diyagramı, yoğunluk/histogram görselleri, segmentasyon/morfoloji karşılaştırması, nihai pipeline ara aşamaları, zamansal test grafikleri ve test örnekleri rapora eklenmiştir.
- `report_final.docx` ve `report_final.pdf` gerçek veri sonuçlarıyla oluşturulmuştur. Kapaktaki üniversite, fakülte/enstitü, program, ad-soyad, tam öğrenci numarası, danışman ve şehir bilgileri kullanıcı tarafından doldurulmak üzere boş bırakılmıştır.
- Notebook kaynak dosyası `main.ipynb` ve bağımlılıklar `requirements.txt` içinde korunmaktadır. Notebook çıktılarında ham mikroskop görüntülerinin repository'ye gömülmemesi gerekir.

## Anotasyonların yorumlanma sınırı
Cell Tracking Challenge TRA anotasyonları takip işaretleyicileridir; piksel düzeyinde hücre sınırı segmentasyon maskeleri değildir. Bu nedenle karedeki farklı pozitif etiket sayısı referans hücre sayısı olarak kullanılmıştır. Bu proje sayım performansını değerlendirir; TRA anotasyonlarından Dice/IoU sınır doğruluğu iddiası çıkarılmaz.

## Teslim öncesi dış işlem
- Proje klasöründe yerel Git geçmişi vardır ve kilit ile test sonuçları farklı commit'lerdedir.
- GitHub repository oluşturma ve uzak depoya push işlemi kullanıcı hesabı yetkilendirmesi gerektirdiğinden bu çalışma ortamında yapılmamıştır.
- Repository private ise öğretim elemanına erişim izni verilmelidir.
