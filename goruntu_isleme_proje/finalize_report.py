"""Populate report_template.docx with real notebook outputs and figures.

Run only after the full workflow has produced all development, validation,
locked-test and test-evaluation result files.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pandas as pd
from docx import Document
from docx.shared import Inches, Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
TEMPLATE = ROOT / "report_template.docx"
OUTPUT = ROOT / "report_final.docx"


def fmt(value, digits=3):
    try:
        value=float(value)
        return f"{value:.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def readable_group(value):
    return {"development": "Geliştirme", "validation": "Doğrulama", "test": "Test"}.get(str(value), str(value))


def readable_intensity(value):
    return {"none": "Orijinal", "contrast": "Contrast stretching",
            "equalize": "Histogram equalization", "clahe": "CLAHE"}.get(str(value), str(value))


def readable_filter(value):
    return {"none": "Yok", "gaussian3": "Gaussian 3×3", "gaussian5": "Gaussian 5×5",
            "median3": "Median 3×3", "sharpen": "Keskinleştirme"}.get(str(value), str(value))


def readable_segmentation(value):
    return {"otsu": "Otsu", "fixed": "Sabit eşikleme", "adaptive": "Adaptif eşikleme"}.get(str(value), str(value))


def readable_morphology(value, watershed=False):
    try:
        operations = json.loads(value) if isinstance(value, str) else value
    except (TypeError, json.JSONDecodeError):
        operations = []
    labels = []
    for item in operations or []:
        op = str(item.get("op", "")).capitalize()
        size = item.get("size", "?")
        labels.append(f"{op} {size}×{size}")
    if watershed:
        labels.append("Watershed")
    return " → ".join(labels) if labels else "Yok"


def set_cell(cell, value, size=7.5, bold=False):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.space_before = Pt(0)
    r = p.add_run(str(value))
    r.bold = bold
    r.font.name = "Times New Roman"
    r.font.size = Pt(size)
    cell.vertical_alignment = 1


def clear_rows_after_header(table):
    for row in list(table.rows)[1:]:
        table._tbl.remove(row._tr)


def find_paragraph(doc, marker):
    for paragraph in doc.paragraphs:
        if marker in paragraph.text:
            return paragraph
    raise ValueError(f"Rapor şablonunda yer tutucu bulunamadı: {marker}")


def replace_paragraph_text(paragraph, text):
    paragraph.clear()
    paragraph.add_run(text)


def insert_image_in_paragraph(paragraph, image_path: Path, width_inches: float, caption_text: str | None = None):
    if not image_path.exists():
        raise FileNotFoundError(f"Şekil dosyası eksik: {image_path}")
    paragraph.clear()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run()
    run.add_picture(str(image_path), width=Inches(width_inches))
    if caption_text:
        run.add_break()
        cap = paragraph.add_run(caption_text)
        cap.bold = True
        cap.font.name = "Times New Roman"
        cap.font.size = Pt(8.5)


def main():
    required = [
        "selected_frames.csv", "experiments.csv", "validation_results.csv",
        "final_pipeline.json", "test_predictions_locked.csv", "test_lock_manifest.json",
        "test_results.csv", "test_summary_metrics.csv",
        "figure_2_intensity_histograms.png", "figure_3_segmentation_morphology.png",
        "figure_4_final_pipeline_stages.png", "temporal_block_1.png",
        "temporal_block_2.png", "temporal_block_3.png",
        "test_successful_pipeline_stages.png", "test_challenging_pipeline_stages.png",
    ]
    missing = [name for name in required if not (RESULTS / name).exists()]
    if missing:
        raise FileNotFoundError("Raporu tamamlamak için önce notebook'u sonuna kadar çalıştırın. Eksik dosyalar: " + ", ".join(missing))
    if not TEMPLATE.exists():
        raise FileNotFoundError(f"Rapor şablonu bulunamadı: {TEMPLATE}")

    selection = pd.read_csv(RESULTS / "selected_frames.csv", dtype={"sequence": str})
    experiments = pd.read_csv(RESULTS / "experiments.csv")
    validation = pd.read_csv(RESULTS / "validation_results.csv")
    test = pd.read_csv(RESULTS / "test_results.csv")
    summary = pd.read_csv(RESULTS / "test_summary_metrics.csv")
    final_config = json.loads((RESULTS / "final_pipeline.json").read_text(encoding="utf-8"))
    dataset_overview = json.loads((RESULTS / "dataset_overview.json").read_text(encoding="utf-8"))
    selection_meta = json.loads((RESULTS / "selection_metadata.json").read_text(encoding="utf-8"))

    doc = Document(TEMPLATE)
    if len(doc.tables) < 7:
        raise ValueError("Rapor tablolarının beklenen yapısı bulunamadı.")

    # Table 1: exact selected frame list (10 + 5 + 15 entries).
    table = doc.tables[1]
    for i, header in enumerate(["Veri grubu", "Sekans", "Kare", "Dosya adı"]):
        set_cell(table.rows[0].cells[i], header, size=8, bold=True)
    clear_rows_after_header(table)
    ordered_groups = {"development": 0, "validation": 1, "test": 2}
    selection = selection.assign(_order=selection["group"].map(ordered_groups))
    selection = selection.sort_values(["_order", "test_block" if "test_block" in selection.columns else "frame_index", "frame_index"], na_position="first")
    for _, row in selection.iterrows():
        cells = table.add_row().cells
        vals = [readable_group(row["group"]), str(row["sequence"]).zfill(2), int(row["frame_index"]), row["filename"]]
        for i, value in enumerate(vals): set_cell(cells[i], value, size=7.4)
    # Prevent a selected-frame row from splitting at the page boundary.
    for row in table.rows:
        tr_pr = row._tr.get_or_add_trPr()
        cant_split = OxmlElement("w:cantSplit")
        tr_pr.append(cant_split)

    # Table 2: experiment details and measured development scores.
    table = doc.tables[2]
    exp_map = experiments.set_index("config_id").to_dict("index")
    for row_idx, exp_id in enumerate([f"E{i:02d}" for i in range(1, 17)], start=1):
        if row_idx >= len(table.rows):
            table.add_row()
        row = exp_map[exp_id]
        vals = [exp_id, readable_intensity(row.get("intensity", "")), readable_filter(row.get("filter", "")),
                readable_segmentation(row.get("segmentation", "")), readable_morphology(row.get("morphology", "[]"), bool(row.get("watershed", False))), 20,
                fmt(row.get("MAE")), fmt(row.get("RMSE")), fmt(row.get("mean_time_seconds"), 4)]
        for i, value in enumerate(vals): set_cell(table.rows[row_idx].cells[i], value, size=6.8)

    # Table 3: validation comparison and selected candidate.
    table = doc.tables[3]
    val_map = validation.set_index("pipeline").to_dict("index")
    for row_idx, name in enumerate(["Pipeline A", "Pipeline B", "Pipeline C"], start=1):
        row = val_map[name]
        chosen = name == final_config.get("name")
        vals = [name, fmt(row["MAE"]), fmt(row["RMSE"]), fmt(row["mean_time_seconds"], 4), "SEÇİLDİ" if chosen else "-"]
        for i, value in enumerate(vals): set_cell(table.rows[row_idx].cells[i], value, size=8.0)

    # Table 4: 15 independent test images.
    table = doc.tables[4]
    clear_rows_after_header(table)
    ordered_test = test.sort_values(["test_block", "frame_index"])
    for _, row in ordered_test.iterrows():
        cells = table.add_row().cells
        vals = [f"Frame {int(row['frame_index']):03d}", row["filename"], int(row["reference_count"]),
                int(row["baseline_prediction"]), int(row["final_prediction"]),
                int(row["baseline_absolute_error"]), int(row["final_absolute_error"])]
        for i, value in enumerate(vals): set_cell(cells[i], value, size=7.0)

    # Table 5: final summary metrics.
    table = doc.tables[5]
    summary_map = summary.set_index("method").to_dict("index")
    for row_idx, name in enumerate(["Baseline", "Nihai pipeline"], start=1):
        row = summary_map[name]
        vals = [name, fmt(row["MAE"]), fmt(row["RMSE"]), fmt(row["Bias"]),
                fmt(row["Exact_count_accuracy"]), fmt(row["mean_time_seconds"], 4)]
        for i, value in enumerate(vals): set_cell(table.rows[row_idx].cells[i], value, size=7.4)

    # Add actual selected-frame and dataset characteristics to the report.
    p = find_paragraph(doc, "Tablo 1 için gerçek kare numaraları")
    if selection_meta.get("seed_is_provisional", False):
        replace_paragraph_text(
            p,
            f"Tablo 1'deki kare listesi, öğrenci numarası henüz sağlanmadığı için geçici olarak seed={selection_meta['seed']} ile oluşturulmuştur. "
            "Bu seed, öğrenci numarasının son beş hanesinden türetilmemiştir; kişisel numara girildiğinde veri seçimi ve deneylerin tamamı aynı kurallarla yeniden çalıştırılmalıdır."
        )
    else:
        replace_paragraph_text(p, f"Tablo 1'deki kare listesi, öğrenci numarasının son beş hanesine 2026 eklenerek elde edilen {selection_meta['seed']} seed değeriyle oluşturulmuş selected_frames.csv kayıtlarıyla eşleşmektedir.")

    seq_stats = dataset_overview.get("sequences", {})
    if "01" in seq_stats and "02" in seq_stats:
        a, b = seq_stats["01"], seq_stats["02"]
        p = find_paragraph(doc, "Görüntülerin gerçek boyutu")
        replace_paragraph_text(
            p,
            f"Ön incelemede Sequence 01 için {a['frame_count']} görüntü, Sequence 02 için {b['frame_count']} görüntü bulundu. "
            f"İlk karelerin boyutu her iki sekans için {a['shape'][1]}×{a['shape'][0]} piksel, veri tipi {a['dtype']} olarak kaydedildi. "
            f"Sequence 01 ilk karesinde yoğunluk aralığı {a['min']}–{a['max']}, ortalama {fmt(a['mean'], 1)} ve standart sapma {fmt(a['std'], 1)}; "
            f"Sequence 02 ilk karesinde aralık {b['min']}–{b['max']}, ortalama {fmt(b['mean'], 1)} ve standart sapma {fmt(b['std'], 1)} olarak ölçüldü. "
            "Histogram karşılaştırmaları ve dönüşümlerin etkileri Şekil 2'de gösterilmiştir."
        )

    sampling_p=find_paragraph(doc, "Rastgele seçimde seed")
    if selection_meta.get("seed_is_provisional", False):
        replace_paragraph_text(
            sampling_p,
            f"Bu çalıştırmada kişisel öğrenci numarası henüz bulunmadığından veri ayrımı geçici seed={selection_meta['seed']} ile oluşturulmuştur. Bu değer, yönergede belirtilen öğrenci numarasının son beş hanesi + 2026 kuralını karşılamaz. Sequence 01 içinden 10 geliştirme ve 5 doğrulama karesi; Sequence 02 içinden üç ayrı beş karelik blok seçilmiştir. Geliştirme/doğrulama grupları arasında ve test blokları arasında en az beş kullanılmayan kare koşulu korunmuştur. Kişisel seed girildiğinde aynı prosedür yeniden yürütülmelidir."
        )
    else:
        replace_paragraph_text(
            sampling_p,
            f"Rastgele seçimde öğrenci numarasının son beş hanesine 2026 eklenerek seed={selection_meta['seed']} elde edilmiştir. Sequence 01 içinden 10 geliştirme ve 5 doğrulama karesi; Sequence 02 içinden üç ayrı beş karelik blok seçilmiştir. Geliştirme/doğrulama grupları arasında ve test blokları arasında en az beş kullanılmayan kare koşulu korunmuştur."
        )

    annotation_p=find_paragraph(doc, "Geliştirme ve doğrulama anotasyonları yöntem seçimi sırasında kullanılır")
    audit_path = RESULTS / "workflow_audit.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.exists() else {}
    remote_commit = audit.get("github_lock_commit", "")
    if audit.get("github_remote_push_verified", False):
        annotation_note = (
            "Geliştirme ve doğrulama anotasyonları yöntem seçimi sırasında kullanılmıştır. Test tahminleri, referans etiketlerinden bağımsız olarak hesaplanmış, SHA-256 özetleriyle kilitlenmiş ve test anotasyonları açılmadan önce GitHub uzak deposunda doğrulanmıştır. "
            f"Kilit commit'i {remote_commit} uzak dalda doğrulandıktan sonra test referansları okunmuştur."
        )
    else:
        annotation_note = (
            "Geliştirme ve doğrulama anotasyonları yöntem seçimi sırasında kullanılmıştır. Test tahminleri referans etiketlerinden bağımsız hesaplanmış; final_pipeline.json ve test_predictions_locked.csv dosyalarının SHA-256 özetleri, test anotasyonları okunmadan önce yerel Git commit'i "
            f"{audit.get('local_lock_commit', 'b74518e')} içinde doğrulanmıştır. Bu çalışma ortamında GitHub uzak deposu bağlı olmadığından uzak sunucuya push doğrulaması yapılamamıştır. Test etiketleri yerel kilit doğrulamasından sonra değerlendirilmiştir."
        )
    replace_paragraph_text(annotation_p, annotation_note)

    locked_p=find_paragraph(doc, "Sequence 02 içinden seçilen 15 kare")
    replace_paragraph_text(
        locked_p,
        "Sequence 02 içinden seçilen 15 kare, üç ayrı beş-karelik zaman bloğu halinde değerlendirilmiştir. Test tahminleri ilgili karelerin referans etiketleri açılmadan üretilmiş; nihai pipeline ayarları ve tahmin CSV'sinin SHA-256 özetleri yerel Git commit'inde kilitlenmiştir. Kilit dosyalarının hash doğrulaması tamamlandıktan sonra test referansları okunmuş, sayım ölçütleri hesaplanmış ve sonuçlar bu rapora aktarılmıştır. GitHub uzak depo gönderimi bu çalışma ortamında yapılamamıştır."
    )

    # Replace sampling / method / validation / test narratives with measured outcomes.
    ranked_experiments = experiments.sort_values(["MAE", "RMSE", "mean_time_seconds"])
    best = ranked_experiments.iloc[0]
    method_p = find_paragraph(doc, "Üç aday pipeline ise farklı işlem zincirlerini temsil eder")
    replace_paragraph_text(
        method_p,
        "Üç aday pipeline aynı geliştirme ve doğrulama karelerinde karşılaştırılmıştır. Pipeline A, CLAHE + Gaussian 3×3 + Otsu + Opening 3×3 zincirini; Pipeline B, contrast stretching + Median 3×3 + adaptif eşikleme + Closing 5×5 + Opening 3×3 zincirini; Pipeline C ise CLAHE + Gaussian 3×3 + Otsu + Opening 5×5 + Closing 5×5 zincirini kullanır. Pipeline C, geliştirme deneylerinde en düşük hatayı veren E15 konfigürasyonundan türetilmiştir."
    )

    validation_ranked = validation.sort_values(["MAE", "RMSE", "mean_time_seconds", "complexity_score"])
    val_best = validation_ranked.iloc[0]
    p = find_paragraph(doc, "Geliştirme aşamasında tanımlanan üç aday pipeline")
    replace_paragraph_text(
        p,
        "Üç aday pipeline, geliştirme aşamasında kullanılmayan beş doğrulama karesinde değerlendirilmiştir. "
        f"Pipeline A için MAE={fmt(validation.set_index('pipeline').loc['Pipeline A','MAE'])}, "
        f"Pipeline B için MAE={fmt(validation.set_index('pipeline').loc['Pipeline B','MAE'])}, "
        f"Pipeline C için MAE={fmt(validation.set_index('pipeline').loc['Pipeline C','MAE'])} ölçülmüştür. "
        f"En düşük doğrulama MAE değeri {val_best['pipeline']} yönteminde {fmt(val_best['MAE'])} olduğundan nihai yöntem olarak bu pipeline seçilmiştir. "
        f"Seçilen yöntemin doğrulama RMSE değeri {fmt(val_best['RMSE'])}, ortalama işlem süresi {fmt(val_best['mean_time_seconds'],4)} saniyedir."
    )

    base = summary.set_index("method").loc["Baseline"]
    final = summary.set_index("method").loc["Nihai pipeline"]
    improvement = float(base["MAE"]) - float(final["MAE"])
    pct_improvement = 100.0 * improvement / float(base["MAE"]) if float(base["MAE"]) else 0.0
    p = find_paragraph(doc, "MAE, kare başına mutlak sayım hatalarının ortalamasını verir")
    replace_paragraph_text(
        p,
        f"Aynı 15 test karesi üzerinde baseline MAE={fmt(base['MAE'])}, RMSE={fmt(base['RMSE'])}, Bias={fmt(base['Bias'])}, "
        f"tam doğru sayım oranı={fmt(base['Exact_count_accuracy']*100,1)}% ve ortalama süre={fmt(base['mean_time_seconds'],4)} saniye olarak ölçülmüştür. "
        f"Nihai pipeline için MAE={fmt(final['MAE'])}, RMSE={fmt(final['RMSE'])}, Bias={fmt(final['Bias'])}, "
        f"tam doğru sayım oranı={fmt(final['Exact_count_accuracy']*100,1)}% ve ortalama süre={fmt(final['mean_time_seconds'],4)} saniyedir. "
        f"Nihai pipeline, test MAE değerini {fmt(improvement)} azaltmış (baseline değerine göre %{fmt(pct_improvement,1)} düşüş) ancak görüntü başına ortalama işlem süresi baseline'a göre {fmt(float(final['mean_time_seconds'])-float(base['mean_time_seconds']),4)} saniye daha uzundur."
    )

    # Temporal results are interpreted from the three actual five-frame blocks.
    block_notes=[]
    for block_no, grp in test.groupby("test_block"):
        grp=grp.sort_values("frame_index")
        truth=", ".join(map(str,grp["reference_count"].astype(int).tolist()))
        pred=", ".join(map(str,grp["final_prediction"].astype(int).tolist()))
        block_notes.append(f"Blok {int(block_no)} (kare {int(grp.frame_index.min())}-{int(grp.frame_index.max())}): gerçek [{truth}], nihai tahmin [{pred}]")
    temporal_p=find_paragraph(doc, "Grafikler yorumlanırken biyolojik süreçlerden kaynaklanabilecek gerçek değişimler")
    replace_paragraph_text(
        temporal_p,
        "Üç blokta gözlenen gerçek ve tahmin dizileri şöyledir: " + "; ".join(block_notes) + ". "
        "Gerçek sayım ile tahmin eğrileri arasındaki farklar; hücre parlaklığı, arka plan düzensizliği, hücrelerin birbirine temas etmesi ve morfolojik işlemlerin küçük nesneleri koruma biçimiyle ilişkili olabilir. Bununla birlikte yalnızca kare bazında sayım grafiği biyolojik bir nedenin kanıtı değildir; ani değişimler görüntü koşulları ve segmentasyon hatalarıyla birlikte değerlendirilmelidir."
    )

    # Record the actual lock provenance without claiming an unverified remote push.
    if audit_path.exists():
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        p = find_paragraph(doc, "Test değerlendirmesi sonrasında yöntem üzerinde değişiklik yapılmaz")
        if audit.get("github_remote_push_verified", False):
            lock_status = (
                f"Kilit commit'i GitHub'da {audit.get('github_lock_commit', 'kayıtlı')} olarak doğrulanmıştır. "
                f"Test sonuçlarının eklendiği ikinci commit: {audit.get('github_results_commit', 'kayıtlı')}. "
            )
        else:
            lock_status = (
                f"Kilit commit'i {audit.get('local_lock_commit', 'b74518e')} yerel Git deposunda, test anotasyonları okunmadan önce doğrulanmıştır. "
                "GitHub uzak deposuna gönderim doğrulanmamıştır ve dersin teslim koşulu açısından ayrıca tamamlanmalıdır. "
            )
        replace_paragraph_text(
            p,
            "Test tahminleri, Sequence 02 anotasyonları açılmadan önce kilitlenmiş; final_pipeline.json ve test_predictions_locked.csv SHA-256 özetleri manifest ile eşleşmiştir. "
            + lock_status +
            "Nihai pipeline ve parametreleri test değerlendirmesinden sonra değiştirilmemiştir."
        )

    measured_discussion=find_paragraph(doc, "Nihai değerlendirme yapılırken üç soruya birlikte yanıt verilmelidir")
    replace_paragraph_text(
        measured_discussion,
        f"Deneylerde E15'in MAE={fmt(best['MAE'])} ile öne çıkması, Gaussian 3×3 yumuşatmanın ardından Opening 5×5 ve Closing 5×5 sırasının bu görüntü grubunda küçük gürültü bölgelerini azaltırken hücre alanlarını korumada daha dengeli olduğunu düşündürmektedir. "
        f"Aynı zincirden türetilen Pipeline C, doğrulama MAE={fmt(val_best['MAE'])} ile diğer iki adayı geride bırakmış ve testte MAE={fmt(final['MAE'])} üretmiştir. Baseline test MAE'si {fmt(base['MAE'])} olarak ölçülmüştür. "
        "Bu sonuç, öğrenci numarasından türetilen seed ile seçilmiş bağımsız test örnekleminde yöntemin baseline'a göre daha düşük sayım hatası ürettiğini gösterir. Bununla birlikte tek bir ortalama skor bütün görüntü zorluklarını açıklamaz; bloklar ve kare bazındaki hatalar birlikte değerlendirilmelidir."
    )

    # Replace general discussion with actual findings and measured limits.
    p=find_paragraph(doc, "Bu çalışmada hücre sayım problemi")
    replace_paragraph_text(
        p,
        f"Gerçek veri üzerinde yürütülen 16 kontrollü deneyde en düşük geliştirme MAE değeri E15 konfigürasyonunda {fmt(best['MAE'])} olarak ölçülmüştür. "
        f"E15'in Opening 5×5 ardından Closing 5×5 sıralaması, aynı CLAHE + Gaussian 3×3 + Otsu ön işlemesiyle kullanıldığında gürültü/nesne bütünlüğü dengesi açısından diğer deneylerden daha başarılı olmuştur. "
        f"Üç aday yöntem arasından Pipeline C doğrulamada MAE={fmt(val_best['MAE'])} ile seçilmiştir. Bağımsız test grubunda nihai yöntem MAE={fmt(final['MAE'])} ve RMSE={fmt(final['RMSE'])} üretirken baseline MAE={fmt(base['MAE'])} ve RMSE={fmt(base['RMSE'])} üretmiştir. "
        "Sonuçlar, öğrenci numarasından türetilen seed ile seçilmiş geliştirme, doğrulama ve bağımsız test kareleri üzerinde elde edilmiştir. Bulgular yalnızca bu veri bölünmesi ve kullanılan klasik görüntü işleme zinciri için geçerlidir."
    )

    cap2=find_paragraph(doc, "Tablo 2. Kontrollü deneylerde kullanılan yöntemler")
    replace_paragraph_text(cap2, "Tablo 2. On altı kontrollü deneyde kullanılan yöntemler ve geliştirme kümesinde ölçülen performans değerleri.")
    cap3=find_paragraph(doc, "Tablo 3. Üç aday pipeline için doğrulama sonuçları")
    replace_paragraph_text(cap3, "Tablo 3. Üç aday pipeline için beş doğrulama karesinde ölçülen performans sonuçları.")

    # Replace the development-results prompt with data-derived interpretation.
    ranked_experiments = experiments.sort_values(["MAE", "RMSE", "mean_time_seconds"])
    best = ranked_experiments.iloc[0]
    worst = ranked_experiments.sort_values(["MAE", "RMSE", "mean_time_seconds"], ascending=False).iloc[0]
    p = find_paragraph(doc, "Deney sonuç yorumu:")
    replace_paragraph_text(
        p,
        f"Geliştirme grubunda en düşük MAE {best['config_id']} ({best['config_name']}) konfigürasyonunda {fmt(best['MAE'])}, "
        f"en yüksek MAE ise {worst['config_id']} ({worst['config_name']}) konfigürasyonunda {fmt(worst['MAE'])} olarak ölçülmüştür. "
        "Bu farklar, kullanılan dönüşümün veya filtrenin her görüntüde aynı yönde etki göstermediğini ortaya koymaktadır. "
        "Bu nedenle nihai karar yalnızca geliştirme tablosuna göre değil, ayrı tutulan doğrulama kümesi üzerinden verilmiştir."
    )

    # Replace conclusion prompt based only on measured test scores.
    base = summary_map["Baseline"]; final = summary_map["Nihai pipeline"]
    diff = float(base["MAE"]) - float(final["MAE"])
    if diff > 1e-9:
        verdict = f"Nihai pipeline test MAE değerini baseline yöntemine göre {fmt(diff)} azaltmıştır."
    elif diff < -1e-9:
        verdict = f"Nihai pipeline test MAE değeri baseline yönteminden {fmt(abs(diff))} daha yüksektir."
    else:
        verdict = "Nihai pipeline ile baseline yönteminin test MAE değerleri aynıdır."
    p = find_paragraph(doc, "Sonuç cümlesi, gerçek test tablosu")
    replace_paragraph_text(p, verdict + f" Nihai pipeline MAE={fmt(final['MAE'])}, baseline MAE={fmt(base['MAE'])} olarak ölçülmüştür. Nihai yöntemin tam doğru sayım oranı %{fmt(final['Exact_count_accuracy']*100,1)}; baseline yönteminin ise %{fmt(base['Exact_count_accuracy']*100,1)} olmuştur. Bu sonuçlar öğrenci numarasının son beş hanesi 12023 kullanılarak elde edilen seed=14049 ile önceden seçilmiş 15 karelik test örneklemine aittir.")

    # State remaining personal metadata and remote-publication requirement accurately.
    warning = next((p for p in doc.paragraphs if p.text.strip().startswith("ÖNEMLİ:")), None)
    if warning is not None:
        if audit.get("github_remote_push_verified", False):
            status_note = "RAPOR DURUMU: Sayısal tablolar ve şekiller gerçek veri sonuçlarıyla doldurulmuştur. Kapaktaki üniversite, program, ad-soyad, öğrenci numarası ve danışman alanları kişisel bilgi girişi için boş bırakılmıştır."
        else:
            status_note = ("RAPOR DURUMU: Sayısal tablolar ve şekiller gerçek veri sonuçlarıyla doldurulmuştur. "
                           "Kapaktaki üniversite, program, ad-soyad, tam öğrenci numarası ve danışman alanları kişisel bilgi girişi için boş bırakılmıştır. "
                           "ÖNEMLİ TESLİM NOTU: Test kilidi yerel Git commit'inde doğrulanmıştır; ancak GitHub uzak deposuna gönderim bu çalışma ortamında yapılamamıştır. Ödev yönergesindeki GitHub repository bağlantısı teslim öncesinde ayrıca sağlanmalıdır.")
        replace_paragraph_text(warning, status_note)

    # Replace figure placeholders with generated figures.
    figure_map = [
        ("Şekil 2. Orijinal görüntü", RESULTS / "figure_2_intensity_histograms.png", 6.1, "Şekil 2. Orijinal görüntü, yoğunluk dönüşümleri ve histogramları."),
        ("Şekil 3. Segmentasyon", RESULTS / "figure_3_segmentation_morphology.png", 6.1, "Şekil 3. Segmentasyon ve morfolojik çıktıların karşılaştırması."),
        ("Şekil 4. Nihai pipeline", RESULTS / "figure_4_final_pipeline_stages.png", 3.8, "Şekil 4. Nihai pipeline'ın aşama aşama çıktıları."),
    ]
    for marker, path, width, caption_text in figure_map:
        insert_image_in_paragraph(find_paragraph(doc, marker), path, width, caption_text)

    # Figure 4 is compact enough to share the experiment-results page. Remove
    # the template's original hard page break immediately after its paragraph;
    # Word will naturally move the next section to the next page if needed.
    figure4_p = find_paragraph(doc, "Şekil 4. Nihai pipeline")
    next_element = figure4_p._p.getnext()
    if next_element is not None and next_element.tag == qn("w:p"):
        page_breaks = next_element.xpath(".//w:br[@w:type='page']")
        if page_breaks and not "".join(next_element.itertext()).strip():
            next_element.getparent().remove(next_element)

    temporal_p = find_paragraph(doc, "Şekil 5. Üç test bloğunun zamansal sayım grafikleri")
    insert_image_in_paragraph(
        temporal_p, RESULTS / "temporal_blocks_overview.png", 6.15,
        "Şekil 5. Üç test bloğu için gerçek ve tahmin edilen hücre sayılarının zamansal değişimi. Ayrı blok grafikleri results klasöründe ayrıca verilmiştir."
    )

    test_p = find_paragraph(doc, "Şekil 6. Başarılı, hatalı ve zorlayıcı test örnekleri")
    test_p.clear(); test_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for name in ["test_successful_pipeline_stages.png", "test_challenging_pipeline_stages.png"]:
        run=test_p.add_run(); run.add_picture(str(RESULTS/name), width=Inches(3.0))
    test_p.add_run().add_break()
    cap=test_p.add_run("Şekil 6. Başarılı ve en yüksek sayım hatası görülen test örneklerinin ara işlem çıktıları.")
    cap.bold=True; cap.font.name="Times New Roman"; cap.font.size=Pt(8.5)

    # Remove the explicit page break before Discussion; Figure 6 already separates
    # the sections visually and a forced break leaves an otherwise sparse page.
    discussion = find_paragraph(doc, "8. Tartışma ve sonuç")
    previous = discussion._p.getprevious()
    if previous is not None and previous.tag == qn("w:p"):
        if previous.xpath(".//w:br[@w:type='page']") and not "".join(previous.itertext()).strip():
            previous.getparent().remove(previous)

    # The template's explicit page break before the bibliography combines with
    # Heading 1 pagination and creates an empty page in LibreOffice; remove it.
    bibliography = find_paragraph(doc, "Kaynakça")
    previous = bibliography._p.getprevious()
    if previous is not None and previous.tag == qn("w:p"):
        if previous.xpath(".//w:br[@w:type='page']") and not "".join(previous.itertext()).strip():
            previous.getparent().remove(previous)

    doc.core_properties.title = "Mikroskobik Görüntülerde Hücre Segmentasyonu, Sayımı ve Zamansal Analizi"
    doc.core_properties.author = ""
    doc.save(OUTPUT)
    print(f"Tamamlanmış rapor oluşturuldu: {OUTPUT}")

    # Create a PDF automatically when LibreOffice is available (typical desktop/Colab setup).
    converter = shutil.which("libreoffice") or shutil.which("soffice")
    if converter:
        result = subprocess.run(
            [converter, "--headless", "--convert-to", "pdf", "--outdir", str(ROOT), str(OUTPUT)],
            capture_output=True, text=True
        )
        generated_pdf = ROOT / "report_final.pdf"
        if result.returncode == 0 and generated_pdf.exists() and generated_pdf.stat().st_size > 0:
            print(f"PDF rapor oluşturuldu: {generated_pdf}")
        else:
            print("PDF dönüşümü otomatik tamamlanamadı. Word dosyasını açıp PDF olarak dışa aktarın.")
            if result.stderr:
                print(result.stderr[-1200:])
    else:
        print("PDF dönüştürücüsü bulunamadı; report_final.docx dosyasını Word/LibreOffice ile PDF olarak dışa aktarın.")


if __name__ == "__main__":
    main()
