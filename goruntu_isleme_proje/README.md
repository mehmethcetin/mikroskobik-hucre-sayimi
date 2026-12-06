# Mikroskobik Görüntülerde Hücre Segmentasyonu ve Sayımı

Bu proje, Görüntü İşleme dersi yüksek lisans ara sınav yönergesindeki Cell Tracking Challenge `Fluo-N2DH-GOWT1` **eğitim arşivi** üzerinde klasik görüntü işleme yöntemleriyle hücre sayımı yapar. Derin öğrenme veya önceden eğitilmiş nesne dedektörü kullanılmamıştır.

## Proje dosyaları

- `main.ipynb`: Google Colab / Jupyter ana notebook'u.
- `cell_counting.py`: Veri okuma, kare seçimi, deneyler, aday pipeline değerlendirmesi, kilitli tahminler ve test değerlendirmesi.
- `finalize_report.py`: CSV sonuçlarını, tabloları ve grafikleri Word/PDF raporuna aktarır.
- `report_final.docx` ve `report_final.pdf`: Gerçek deney sonuçları ile doldurulmuş güncel rapor. Kapaktaki kurum/öğrenci/danışman alanları boş bırakılmıştır.
- `report_template.docx`: Düzenlenebilir başlangıç şablonu.
- `pipeline_flowchart.png`: Nihai yöntemin akış diyagramı.
- `requirements.txt`: Python bağımlılıkları.
- `results/`: Seçilen kareler, deney/validasyon/test CSV'leri, parametre JSON'ları, denetim kaydı ve rapor görselleri.
- `GITHUB_FIRST_PUSH.md`: Mevcut yerel Git geçmişini GitHub'a yayımlama talimatı.
- `TESLIM_KONTROL_LISTESI.md`: Ders teslimi için kontrol listesi.

## Veri seti

Resmî eğitim arşivi: https://data.celltrackingchallenge.net/training-datasets/Fluo-N2DH-GOWT1.zip  
Resmî veri sayfası: https://celltrackingchallenge.net/2d-datasets/  
Anotasyon açıklamaları: https://celltrackingchallenge.net/annotations/

Eğitim arşivindeki `01` ve `02` sekansları kullanılır. Challenge'ın resmî test arşivi kullanılmamıştır. Orijinal görüntüler, referans maskeler veya ZIP arşivi GitHub'a yüklenmemelidir. Veri `data/Fluo-N2DH-GOWT1/` klasörüne çıkarılır; bu klasör `.gitignore` ile dışarıda tutulur.

## Kişisel seed ve kare seçimi

Öğrenci numarasının son beş hanesi `12023` olarak kullanıldı. Yönergedeki formüle göre seed:

`12023 + 2026 = 14049`

- Geliştirme: Sequence 01, 10 kare.
- Doğrulama: Sequence 01, 5 kare.
- Test: Sequence 02, üç ayrı beş-karelik ardışık blok, toplam 15 kare.

Seçili kareler `results/selected_frames.csv`, seed ve seçim ayrıntısı `results/selection_metadata.json` dosyasındadır. Geliştirme/doğrulama grupları ve test blokları arasındaki en az beş kullanılmayan kare koşulu korunmuştur.

## Yöntem ve ölçümler

Bu arşivdeki görüntüler `uint8` tipindedir. Özgün piksel değerleri korunur; baseline Otsu öncesinde gereksiz kontrast ölçeklemesi yapılmaz. Baseline, gri seviye görüntü + Otsu + bağlı bileşen analizi zinciridir. Alternatiflerde yoğunluk dönüşümleri, Gaussian/median/keskinleştirme filtreleri, sabit/Otsu/adaptif eşikleme, morfolojik işlemler ve watershed karşılaştırılmıştır.

- 16 kontrollü deney, 10 geliştirme karesinin tamamında çalıştırıldı.
- Üç aday pipeline, aynı beş doğrulama karesinde karşılaştırıldı.
- En düşük doğrulama MAE değerini veren Pipeline C seçildi.
- Nihai parametreler `results/final_pipeline.json` dosyasındadır.
- 15 test karesinin baseline ve nihai yöntem tahminleri `results/test_predictions_locked.csv` içinde referans anotasyonları açılmadan önce üretildi.
- Kilit manifestindeki SHA-256 özetleri `final_pipeline.json` ve `test_predictions_locked.csv` ile eşleşir.
- Yerel kilit commit'inden sonra `02_GT/TRA` referansları okunmuş; `results/test_results.csv`, `results/test_summary_metrics.csv` ve üç zamansal blok grafiği oluşturulmuştur.

### Test performansı

| Yöntem | MAE | RMSE | Bias | Tam doğru oranı | Ortalama süre |
|---|---:|---:|---:|---:|---:|
| Baseline | 20.333 | 21.060 | +20.333 | %0.0 | 0.0081 sn |
| Nihai pipeline | 3.867 | 5.125 | -2.933 | %13.3 | 0.0110 sn |

Bu test sonucu yalnızca seed 14049 ile önceden seçilmiş 15 kare için geçerlidir. Nihai yöntem test MAE değerini 16.467 azaltmıştır (baseline'a göre yaklaşık %81.0 düşüş); görüntü başına ortalama işlem süresi yaklaşık 0.0029 saniye daha uzundur.

## Test kilidi ve GitHub durumu

Kilitli tahmin CSV'si ve nihai pipeline JSON'u, test anotasyonları okunmadan önce yerel Git commit'i `b74518ec1d1ab3c1e5aecdd65fc3cc3c80843e50` içinde commit edilmiştir. Test değerlendirmesinden önce her iki dosyanın SHA-256 değeri manifest ile doğrulanmıştır. Ardından test etiketleri açılmış ve test sonuçları üretilmiştir.

**GitHub uzak deposu bu çalışma ortamında bağlı değildir; uzak sunucuya gönderim doğrulanmamıştır.** Bu nedenle raporda GitHub gönderiminin yapıldığı iddia edilmez. Ödevin GitHub repository bağlantısı ve uzak depoya yayın koşulu, öğrencinin kendi hesabında tamamlanmalıdır. Yerel commit geçmişi pakette korunur. GitHub'a yayımlarken bu klasörün `.git` geçmişi korunmalıdır.

`complete_after_github_push.py`, temiz bir yeniden üretim akışında kilit commit'i uzak depoda doğrulanmadan test anotasyonlarını açmamak üzere tasarlanmıştır. Bu teslim paketinde test sonuçları zaten yerel kilit doğrulamasından sonra üretilmiştir; bu betiği yeniden çalıştırmak gerekli değildir.

## Yazılım ve yeniden üretilebilirlik

Kurulum:

```bash
pip install -r requirements.txt
```

Notebook'u proje klasöründe Google Colab veya Jupyter ile açın. Veri klasörü yoksa `cell_counting.py` resmî eğitim arşivini indirme/çıkarma işlevini sağlar. Deney parametreleri, seed, kare indeksleri ve bütün ölçümler `results/` altındaki CSV/JSON dosyalarında saklanır.

## GitHub'a yüklenmemesi gerekenler

- `data/` klasörü ve orijinal eğitim arşivi,
- orijinal görüntüler ve anotasyon maskeleri,
- notebook çıktılarında gömülü orijinal görüntüler.

Sayısal CSV/JSON sonuçları, kod ve çalıştırma açıklamaları repository'de bulunabilir. Görüntü içeren rapor şekilleri teknik raporda sunulur.

## Ders platformuna teslim

Yönergeye göre teslim bileşenleri: teknik rapor PDF, GitHub repository bağlantısı, repository üzerinden erişilebilir notebook, deney CSV dosyaları ve tekrarlanabilirlik bilgileri. Repository private ise öğretim elemanına erişim izni verilmelidir. Ders platformunun istediği alanlar ve biçim için öğretim elemanının duyurusu esas alınmalıdır.
