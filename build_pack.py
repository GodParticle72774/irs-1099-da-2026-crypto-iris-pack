"""Build the commercial Polar distribution zip for TY2026 IRS Form 1099-DA Pack."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent
BUNDLE_FILES = (
    "rules_1099da_2026.json",
    "schema/irs_1099da_2026.schema.json",
    "validate_1099da.py",
    "commercial_only/adversarial_40_vectors.json",
    "sample_5_vectors/sample_lots_5.json",
    "sample_5_vectors/sample_sales_5.json",
    "sample_5_vectors/expected_5_outcomes.json",
    "tests/test_validate_1099da.py",
    "README.md",
    "LICENSE",
    "llms.txt",
)


def build_pack() -> dict[str, object]:
    """Assemble dist/irs_1099_da_2026_crypto_iris_pack.zip and return build metadata."""
    dist_dir = ROOT / "dist"
    dist_dir.mkdir(exist_ok=True)
    zip_path = dist_dir / "irs_1099_da_2026_crypto_iris_pack.zip"

    adv_path = ROOT / "commercial_only" / "adversarial_40_vectors.json"
    adv_vectors = json.loads(adv_path.read_text(encoding="utf-8"))
    if len(adv_vectors) != 40:
        raise ValueError(f"Expected 40 adversarial vectors, found {len(adv_vectors)}")

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in BUNDLE_FILES:
            src = ROOT / rel
            if not src.is_file():
                raise FileNotFoundError(f"Missing required bundle file: {src}")
            zf.write(src, rel)

    sha256_hex = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    return {
        "zip_path": str(zip_path),
        "zip_bytes": zip_path.stat().st_size,
        "sha256": sha256_hex,
        "file_count": len(BUNDLE_FILES),
        "adversarial_vector_count": len(adv_vectors),
    }


if __name__ == "__main__":
    print(json.dumps(build_pack(), indent=2))
