"""Comprehensive pytest suite for TY2026 IRS Form 1099-DA Lot-Splitter & IRIS Pack."""
from __future__ import annotations

import ast
from decimal import Decimal
import json
from pathlib import Path
import re
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import validate_1099da as v

RULES_PATH = ROOT / "rules_1099da_2026.json"
SCHEMA_PATH = ROOT / "schema" / "irs_1099da_2026.schema.json"
COMMERCIAL_VECTORS_PATH = ROOT / "commercial_only" / "adversarial_40_vectors.json"


def _load_commercial_vectors() -> list[dict]:
    if not COMMERCIAL_VECTORS_PATH.exists():
        return []
    return json.loads(COMMERCIAL_VECTORS_PATH.read_text(encoding="utf-8"))


COMMERCIAL_VECTORS = _load_commercial_vectors()


def test_rules_and_schema_compliance() -> None:
    rules = v.load_rules(RULES_PATH)
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"

    ruleset_def = schema["$defs"]["Ruleset"]
    for req_key in ruleset_def["required"]:
        assert req_key in rules

    assert rules["schema_version"] == "2026.1.0"
    assert rules["covered_basis_cutoff"] == "2026-01-01"
    assert rules["de_minimis_cliffs"]["qualifying_stablecoin"]["threshold_usd"] == "10000.00"
    assert rules["de_minimis_cliffs"]["pdap"]["threshold_usd"] == "600.00"
    assert rules["de_minimis_cliffs"]["specified_nft"]["threshold_usd"] == "600.00"
    assert rules["identifiers"]["dtif"]["unregistered_fallback"] == "999999999"
    assert rules["efile_mandate"]["fire_retired"] is True
    assert rules["efile_mandate"]["iris_mandatory"] is True
    assert rules["deadlines_ty2026"]["recipient_statements_due"] == "2027-02-16"
    assert rules["deadlines_ty2026"]["paper_filing_due"] == "2027-03-01"
    assert rules["deadlines_ty2026"]["iris_efile_due"] == "2027-03-31"
    assert "Circular 230" in rules["circular_230_disclaimer"] or "Informational" in rules["circular_230_disclaimer"]


def test_sample_5_mit_starter_vectors() -> None:
    rules = v.load_rules(RULES_PATH)
    lots = json.loads((ROOT / "sample_5_vectors" / "sample_lots_5.json").read_text(encoding="utf-8"))
    sales = json.loads((ROOT / "sample_5_vectors" / "sample_sales_5.json").read_text(encoding="utf-8"))
    expected = json.loads((ROOT / "sample_5_vectors" / "expected_5_outcomes.json").read_text(encoding="utf-8"))

    assert len(expected["vector_assertions"]) == 5
    opts = expected["options"]
    report = v.match_lots_and_split(
        lots=lots,
        sales=sales,
        method=opts["method"],
        rules=rules,
        optional_stablecoin=opts["optional_stablecoin"],
        optional_nft=opts["optional_nft"],
    )

    for k, val in expected["expected_summary"].items():
        assert report["summary"][k] == val

    forms = report["forms_1099da"]
    c1_forms = [f for f in forms if f["customer_id"] == "CUST-01"]
    assert len(c1_forms) == 3
    assert {f["bucket"] for f in c1_forms} == {
        "covered_short_term",
        "covered_long_term",
        "noncovered_pre_2026",
    }

    c2_forms = [f for f in forms if f["customer_id"] == "CUST-02"]
    assert len(c2_forms) == 2
    assert all(f["de_minimis_status"] == "cliff_exceeded_pdap_all_or_nothing" for f in c2_forms)

    c3_exempt = [e for e in report["exempt_sales"] if e["customer_id"] == "CUST-03"]
    assert len(c3_exempt) == 1
    assert c3_exempt[0]["reason"] == "exempt_stablecoin_under_10000"

    c4_forms = [f for f in forms if f["customer_id"] == "CUST-04"]
    assert len(c4_forms) == 1
    assert c4_forms[0]["box_1a_dti"] == "999999999"
    assert c4_forms[0]["box_11c_primary_sale_proceeds_usd"] == "610.00"

    c5_forms = [f for f in forms if f["customer_id"] == "CUST-05"]
    assert len(c5_forms) == 1
    assert c5_forms[0]["recipient_tin_masked"] == "***-**-6789"
    assert c5_forms[0]["box_1a_dti"] == "999999999"
    assert "123-45-6789" not in json.dumps(report)


@pytest.mark.skipif(
    not COMMERCIAL_VECTORS_PATH.exists(),
    reason="Commercial 40-vector pack available in Polar distribution",
)
@pytest.mark.parametrize("vec", COMMERCIAL_VECTORS, ids=lambda x: x["vector_id"])
def test_adversarial_40_vectors(vec: dict) -> None:
    assert len(COMMERCIAL_VECTORS) == 40
    rules = v.load_rules(RULES_PATH)
    opts = vec["options"]
    report = v.match_lots_and_split(
        lots=vec["lots"],
        sales=vec["sales"],
        method=opts["method"],
        rules=rules,
        optional_stablecoin=opts["optional_stablecoin"],
        optional_nft=opts["optional_nft"],
    )

    exp = vec["expected"]
    forms = report["forms_1099da"]
    summary = report["summary"]
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    for req_key in schema["required"]:
        assert req_key in report
    for req_sum in schema["$defs"]["Form1099DARecord"]["required"]:
        for f in forms:
            assert req_sum in f
            assert re.match(r"^(\*\*\*-\*\*-\d{4}|\*\*-\*\*\*\d{4}|INVALID-TIN)$", f["recipient_tin_masked"])

    if "forms_count" in exp:
        assert summary["forms_1099da_emitted"] == exp["forms_count"]
    if "exempt_sales_count" in exp:
        assert summary["exempt_sales_count"] == exp["exempt_sales_count"]
    if "split_sales_count" in exp:
        assert summary["split_sales_count"] == exp["split_sales_count"]
    if "cliffs_triggered_count" in exp:
        assert summary["cliffs_triggered_count"] == exp["cliffs_triggered_count"]
    if "validation_errors_count" in exp:
        assert summary["validation_errors_count"] == exp["validation_errors_count"]
    if "buckets" in exp:
        assert {f["bucket"] for f in forms} == set(exp["buckets"])
    if "buckets_sequence" in exp:
        assert [f["bucket"] for f in forms] == exp["buckets_sequence"]
    if "proceeds_by_bucket" in exp:
        for bkt, val in exp["proceeds_by_bucket"].items():
            matched = [f for f in forms if f["bucket"] == bkt]
            assert len(matched) == 1 and matched[0]["box_1f_proceeds_usd"] == val
    if "basis_by_bucket" in exp:
        for bkt, val in exp["basis_by_bucket"].items():
            matched = [f for f in forms if f["bucket"] == bkt]
            assert len(matched) == 1 and matched[0]["box_1g_basis_usd"] == val
    if "box_1d_by_bucket" in exp:
        for bkt, val in exp["box_1d_by_bucket"].items():
            matched = [f for f in forms if f["bucket"] == bkt]
            assert len(matched) == 1 and matched[0]["box_1d_date_acquired"] == val
    if "units_0" in exp:
        assert forms[0]["box_1c_units"] == exp["units_0"]
    if "basis_0" in exp:
        assert forms[0]["box_1g_basis_usd"] == exp["basis_0"]
    if "proceeds_0" in exp:
        assert forms[0]["box_1f_proceeds_usd"] == exp["proceeds_0"]
    if "sum_proceeds" in exp:
        total_p = sum(Decimal(f["box_1f_proceeds_usd"]) for f in forms)
        assert f"{total_p:.2f}" == exp["sum_proceeds"]
    if "sum_basis" in exp:
        total_b = sum(Decimal(f["box_1g_basis_usd"]) for f in forms)
        assert f"{total_b:.2f}" == exp["sum_basis"]
    if "dtis" in exp:
        assert sorted(f["box_1a_dti"] for f in forms) == exp["dtis"]
    if "box_1a_dti_0" in exp:
        assert forms[0]["box_1a_dti"] == exp["box_1a_dti_0"]
    if "box_11b_0" in exp:
        assert forms[0]["box_11b_tx_count"] == exp["box_11b_0"]
    if "box_11c_values" in exp:
        assert [f["box_11c_primary_sale_proceeds_usd"] for f in forms] == exp["box_11c_values"]
    if "masked_tin_0" in exp:
        assert forms[0]["recipient_tin_masked"] == exp["masked_tin_0"]
    if "box_9_0" in exp:
        assert forms[0]["box_9_noncovered"] is exp["box_9_0"]
    if "box_2_0" in exp:
        assert forms[0]["box_2_basis_reported"] is exp["box_2_0"]
    if "finding_rules" in exp:
        found_ids = {fn["rule_id"] for fn in report["findings"]}
        for rid in exp["finding_rules"]:
            assert rid in found_ids
    if "forbidden_raw_tins" in exp:
        sarif = v.build_sarif_report(report=report)
        dumped_report = json.dumps(report)
        dumped_sarif = json.dumps(sarif)
        for raw_tin in exp["forbidden_raw_tins"]:
            assert raw_tin not in dumped_report
            assert raw_tin not in dumped_sarif


def test_cli_exit_codes_and_sarif_output(tmp_path: Path) -> None:
    clean_lots = tmp_path / "clean_lots.json"
    clean_sales = tmp_path / "clean_sales.json"
    clean_lots.write_text(
        json.dumps(
            [
                {
                    "lot_id": "L-CLEAN",
                    "customer_id": "CUST-CLEAN",
                    "asset_symbol": "BTC",
                    "dti": "4H95J0R2X",
                    "acquired_date": "2026-03-01",
                    "quantity": "0.5",
                    "total_cost_basis_usd": "30000.00",
                }
            ]
        ),
        encoding="utf-8",
    )
    clean_sales.write_text(
        json.dumps(
            [
                {
                    "sale_id": "S-CLEAN",
                    "customer_id": "CUST-CLEAN",
                    "recipient_tin": "234-56-7890",
                    "asset_symbol": "BTC",
                    "dti": "4H95J0R2X",
                    "sold_date": "2026-10-01",
                    "quantity": "0.5",
                    "gross_proceeds_usd": "35000.00",
                }
            ]
        ),
        encoding="utf-8",
    )

    clean_json_out = tmp_path / "clean_out.json"
    clean_sarif_out = tmp_path / "clean.sarif"
    rc_clean = v.main(
        [
            "--lots",
            str(clean_lots),
            "--sales",
            str(clean_sales),
            "--json-out",
            str(clean_json_out),
            "--sarif-out",
            str(clean_sarif_out),
            "--fail-on-cliff",
        ]
    )
    assert rc_clean == 0
    sarif_clean = json.loads(clean_sarif_out.read_text(encoding="utf-8"))
    assert sarif_clean["version"] == "2.1.0"
    assert sarif_clean["runs"][0]["results"] == []

    cliff_json_out = tmp_path / "cliff_out.json"
    cliff_sarif_out = tmp_path / "cliff.sarif"
    rc_cliff = v.main(
        [
            "--lots",
            str(ROOT / "sample_5_vectors" / "sample_lots_5.json"),
            "--sales",
            str(ROOT / "sample_5_vectors" / "sample_sales_5.json"),
            "--optional-stablecoin",
            "--optional-nft",
            "--json-out",
            str(cliff_json_out),
            "--sarif-out",
            str(cliff_sarif_out),
            "--fail-on-cliff",
        ]
    )
    assert rc_cliff == 2
    sarif_cliff = json.loads(cliff_sarif_out.read_text(encoding="utf-8"))
    assert sarif_cliff["version"] == "2.1.0"
    assert len(sarif_cliff["runs"][0]["results"]) >= 2


def test_hygiene_encoding_ast_and_packaging_boundary() -> None:
    gitignore_path = ROOT / ".gitignore"
    if gitignore_path.exists():
        ignore_text = gitignore_path.read_text(encoding="utf-8")
        assert "commercial_only/" in ignore_text
        assert "dist/" in ignore_text

    # UTF-8 LF without BOM and zero semicolons/em-dashes in prose/Markdown
    prose_files = [
        ROOT / "README.md",
        ROOT / "llms.txt",
        ROOT / "LICENSE",
    ]
    for p in prose_files:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM found in {p}"
        assert b"\r\n" not in raw, f"CRLF found in {p}"
        txt = raw.decode("utf-8")
        assert ";" not in txt, f"Semicolon found in {p}"
        assert "\u2014" not in txt, f"Em-dash found in {p}"

    # AST positional argument cap (<=4) and pure stdlib import gate on runtime files
    py_files = [
        ROOT / "validate_1099da.py",
        ROOT / "tests" / "test_validate_1099da.py",
    ]
    if (ROOT / "build_pack.py").exists():
        py_files.append(ROOT / "build_pack.py")
    for pyf in py_files:
        raw = pyf.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM found in {pyf}"
        assert b"\r\n" not in raw, f"CRLF found in {pyf}"
        tree = ast.parse(raw.decode("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                pos_count = len(node.args.posonlyargs) + len(node.args.args)
                assert pos_count <= 4, f"{pyf.name}:{node.name} has {pos_count} positional args (>4)"
            if pyf.name in {"validate_1099da.py", "build_pack.py"}:
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        assert top in sys.stdlib_module_names, f"Non-stdlib import {top} in {pyf.name}"
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    assert top in sys.stdlib_module_names, f"Non-stdlib import {top} in {pyf.name}"

    zip_path = ROOT / "dist" / "irs_1099_da_2026_crypto_iris_pack.zip"
    if zip_path.exists():
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
            assert "commercial_only/adversarial_40_vectors.json" in names
            assert "sample_5_vectors/sample_lots_5.json" in names
            assert "validate_1099da.py" in names
            adv_data = json.loads(zf.read("commercial_only/adversarial_40_vectors.json").decode("utf-8"))
            assert len(adv_data) == 40
