"""Finish independent test evaluation after the locked commit is verified on GitHub.

Run from the project folder only after the first lock commit has been pushed:
    python complete_after_github_push.py

The script deliberately refuses to read Sequence 02 reference annotations unless
`verify_test_lock_pushed_to_github()` confirms that the remote branch points to the
same commit as the local locked predictions and final pipeline.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from cell_counting import (
    DEFAULT_DATA_DIR,
    RESULTS_DIR,
    ensure_dataset,
    evaluate_locked_test,
    plot_temporal_blocks,
    save_representative_test_images,
    verify_test_lock_pushed_to_github,
)


def git(project: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(project), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"Git komutu başarısız ({' '.join(args)}): {detail}")
    return result.stdout.strip()


def main() -> None:
    project = Path(__file__).resolve().parent
    results = project / RESULTS_DIR

    # This delivered project already contains completed test evaluation. Do not
    # reopen/recompute the annotations or overwrite the locked result files.
    if (results / "test_results.csv").exists() and (results / "test_summary_metrics.csv").exists():
        print("Test değerlendirmesi bu proje sürümünde zaten tamamlanmış.")
        print("Mevcut test tabloları korunuyor; anotasyonlar yeniden okunmayacak.")
        subprocess.run([sys.executable, str(project / "finalize_report.py")], cwd=project, check=True)
        print("Rapor mevcut CSV sonuçlarından yeniden oluşturuldu.")
        return

    # In a clean, unevaluated workflow, enforce the remote lock gate first.
    lock_commit = verify_test_lock_pushed_to_github(results)
    print(
        "GitHub kilit commit'i doğrulandı: "
        f"{lock_commit['branch']} @ {lock_commit['commit'][:12]} "
        f"({lock_commit['repository']})"
    )

    paths = ensure_dataset(project / DEFAULT_DATA_DIR)
    test_results, summary = evaluate_locked_test(paths, results, require_github_commit=True)
    print("Test sonuçları hesaplandı:")
    print(summary.to_string(index=False))

    final_config = json.loads((results / "final_pipeline.json").read_text(encoding="utf-8"))
    plot_temporal_blocks(test_results, results)
    save_representative_test_images(paths, test_results, final_config, results)

    # Required second commit: test labels and metrics are only added after lock commit is on GitHub.
    git(project, "add", "results/test_results.csv", "results/test_summary_metrics.csv")
    staged = subprocess.run(
        ["git", "-C", str(project), "diff", "--cached", "--quiet"],
        capture_output=True,
        check=False,
    )
    if staged.returncode == 0:
        raise RuntimeError("Test sonuç CSV dosyalarında commit edilecek değişiklik bulunamadı.")
    git(project, "commit", "-m", "Add independent test evaluation")
    git(project, "push")
    results_commit = git(project, "rev-parse", "HEAD")

    audit = {
        "seed": 14049,
        "student_last5": "12023",
        "github_repository": lock_commit["repository"],
        "github_branch": lock_commit["branch"],
        "github_lock_commit": lock_commit["commit"],
        "github_results_commit": results_commit,
        "github_lock_commit_verified_before_test_annotation_read": True,
        "test_annotation_evaluation_completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "test_frames": test_results["frame_index"].astype(int).tolist(),
    }
    (results / "workflow_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    subprocess.run([sys.executable, str(project / "finalize_report.py")], cwd=project, check=True)
    for filename in ["report_final.docx", "report_final.pdf"]:
        path = project / filename
        if path.exists():
            print(f"Nihai rapor hazır: {path}")
    print("Tamamlandı. Test sonuçları GitHub'a ayrı ikinci commit olarak gönderildi.")


if __name__ == "__main__":
    main()
