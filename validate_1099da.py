"""Deterministic TY2026 IRS Form 1099-DA Lot-Splitter, De Minimis & IRIS Validator.

Pure Python 3.10+ standard-library compliance engine (zero third-party runtime dependencies).
Informational compliance software utility only (Circular 230 notice: not tax or legal advice).
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import re
import sys
from typing import Any

ENGINE_VERSION = "2026.1.0"
DTIF_PATTERN = re.compile(r"^[A-Z0-9]{9}$")
INVALID_EIN_PREFIXES = frozenset(
    {"00", "07", "08", "09", "17", "18", "19", "28", "29", "49", "69", "70", "78", "79", "89"}
)
BUCKET_ORDER = (
    "covered_short_term",
    "covered_long_term",
    "noncovered_pre_2026",
    "nft_creator_first_sale",
)


def _to_dec(value: Any) -> Decimal:
    """Convert numeric or string value to exact Decimal without float precision loss."""
    if isinstance(value, Decimal):
        return value
    if value is None or value == "":
        return Decimal("0")
    return Decimal(str(value))


def _q2(value: Decimal) -> Decimal:
    """Quantize a Decimal USD amount to exact cents."""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fmt_usd(value: Decimal) -> str:
    """Format a Decimal USD amount to two decimal places."""
    return f"{_q2(value):.2f}"


def _fmt_units(value: Decimal) -> str:
    """Format a Decimal unit quantity without scientific notation or trailing zeros."""
    normalized = value.normalize()
    if normalized == 0:
        return "0"
    rendered = format(normalized, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


def _parse_date(date_str: str) -> date:
    """Parse an ISO YYYY-MM-DD date string."""
    return date.fromisoformat(date_str.strip())


def _add_one_year(acq_date: date) -> date:
    """Compute the exact 1-year IRC Section 1222 anniversary date."""
    target_year = acq_date.year + 1
    if acq_date.month == 2 and acq_date.day == 29:
        is_leap = target_year % 4 == 0 and (target_year % 100 != 0 or target_year % 400 == 0)
        return date(target_year, 2, 29 if is_leap else 28)
    return date(target_year, acq_date.month, acq_date.day)


def is_long_term_holding(*, acquired_date: date, sold_date: date) -> bool:
    """Return True when held strictly more than 1 calendar year under IRC Section 1222."""
    return sold_date > _add_one_year(acquired_date)


def load_rules(rules_path: Path) -> dict[str, Any]:
    """Load and structurally validate a TY2026 1099-DA statutory ruleset JSON file."""
    data = json.loads(rules_path.read_text(encoding="utf-8"))
    required_keys = (
        "schema_version",
        "tax_year",
        "covered_basis_cutoff",
        "de_minimis_cliffs",
        "identifiers",
        "efile_mandate",
        "deadlines_ty2026",
    )
    for key in required_keys:
        if key not in data:
            raise ValueError(f"Missing required ruleset key: {key}")
    if int(data["tax_year"]) != 2026:
        raise ValueError(f"Expected tax_year 2026, got {data['tax_year']}")
    return data


def validate_dti(dti: str, *, allow_fallback: bool = True) -> dict[str, Any]:
    """Validate a 9-character DTIF Digital Token Identifier or 999999999 fallback."""
    cleaned = str(dti or "").strip().upper()
    if cleaned == "999999999":
        return {
            "valid": allow_fallback,
            "is_fallback": True,
            "normalized": "999999999",
            "reason": "Unregistered DTIF fallback 999999999 used per IRS Form 1099-DA Box 1a instructions.",
        }
    if not DTIF_PATTERN.match(cleaned):
        return {
            "valid": False,
            "is_fallback": False,
            "normalized": cleaned,
            "reason": "DTI must be exactly 9 uppercase alphanumeric characters or 999999999 fallback.",
        }
    return {
        "valid": True,
        "is_fallback": False,
        "normalized": cleaned,
        "reason": "Valid 9-character DTIF format.",
    }


def _detect_tin_kind(raw_tin: str, tin_type: str) -> str:
    """Infer SSN/ITIN/ATIN vs EIN style from explicit hint or hyphenation."""
    hint = (tin_type or "AUTO").strip().upper()
    if hint in {"SSN", "ITIN", "ATIN"}:
        return "SSN"
    if hint == "EIN":
        return "EIN"
    stripped = raw_tin.strip()
    if re.match(r"^\d{2}-\d{7}$", stripped):
        return "EIN"
    return "SSN"


def mask_tin(tin: str, *, tin_type: str = "AUTO") -> str:
    """Truncate a recipient TIN under 26 CFR 301.6109-4 (e.g. ***-**-1234 or **-***1234)."""
    digits = re.sub(r"\D", "", str(tin or ""))
    if len(digits) != 9:
        return "INVALID-TIN"
    kind = _detect_tin_kind(str(tin or ""), tin_type)
    if kind == "EIN":
        return f"**-***{digits[-4:]}"
    return f"***-**-{digits[-4:]}"


def validate_tin(tin: str, *, tin_type: str = "AUTO") -> dict[str, Any]:
    """Validate US TIN syntax and prohibited prefixes without exposing raw digits."""
    raw = str(tin or "").strip()
    digits = re.sub(r"\D", "", raw)
    masked = mask_tin(raw, tin_type=tin_type)
    kind = _detect_tin_kind(raw, tin_type)

    if len(digits) != 9 or not re.match(r"^[\d-]+$", raw):
        return {
            "valid": False,
            "tin_kind": kind,
            "masked": masked,
            "reason": "TIN must contain exactly 9 digits.",
        }

    if kind == "EIN":
        prefix = digits[:2]
        if prefix in INVALID_EIN_PREFIXES or digits[2:] == "0000000":
            return {
                "valid": False,
                "tin_kind": "EIN",
                "masked": masked,
                "reason": f"Invalid EIN prefix '{prefix}' or zero serial.",
            }
        return {
            "valid": True,
            "tin_kind": "EIN",
            "masked": masked,
            "reason": "Valid EIN syntax.",
        }

    area = digits[:3]
    group = digits[3:5]
    serial = digits[5:]
    area_num = int(area)
    if area == "000" or area == "666" or 900 <= area_num <= 999:
        return {
            "valid": False,
            "tin_kind": kind,
            "masked": masked,
            "reason": f"Prohibited SSN area prefix '{area}' under IRS TIN rules.",
        }
    if group == "00" or serial == "0000":
        return {
            "valid": False,
            "tin_kind": kind,
            "masked": masked,
            "reason": "Invalid SSN group (00) or serial (0000).",
        }
    return {
        "valid": True,
        "tin_kind": kind,
        "masked": masked,
        "reason": "Valid SSN/ITIN/ATIN syntax.",
    }


def validate_dti_and_tin(*, dti: str, tin: str, tin_type: str = "AUTO") -> dict[str, Any]:
    """Run combined DTIF and TIN Reg. 301.6109-4 validation."""
    dti_res = validate_dti(dti)
    tin_res = validate_tin(tin, tin_type=tin_type)
    return {
        "dti": dti_res,
        "tin": tin_res,
        "all_valid": bool(dti_res["valid"] and tin_res["valid"]),
    }


def _allocate_cents(*, total_amount: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Allocate a Decimal USD amount across weighted slices with exact cent reconciliation."""
    if not weights:
        return []
    total_weight = sum(weights)
    target = _q2(total_amount)
    if total_weight <= 0:
        out = [Decimal("0.00") for _ in weights]
        out[-1] = target
        return out
    allocations: list[Decimal] = []
    running = Decimal("0.00")
    for w in weights[:-1]:
        part = _q2(target * w / total_weight)
        allocations.append(part)
        running += part
    allocations.append(target - running)
    return allocations


def evaluate_de_minimis(
    *,
    sales: list[dict[str, Any]],
    rules: dict[str, Any],
    optional_stablecoin: bool = False,
    optional_nft: bool = False,
) -> dict[str, Any]:
    """Apply statutory IRS 1099-DA de minimis cliffs in exact Reg. 1.6045-1 order."""
    cliffs = rules["de_minimis_cliffs"]
    stablecoin_cliff = _to_dec(cliffs["qualifying_stablecoin"]["threshold_usd"])
    pdap_cliff = _to_dec(cliffs["pdap"]["threshold_usd"])
    nft_cliff = _to_dec(cliffs["specified_nft"]["threshold_usd"])

    customer_sales: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sale in sales:
        customer_sales[str(sale["customer_id"])].append(sale)

    exempt_sale_ids: dict[str, str] = {}
    aggregated_stablecoin_groups: list[dict[str, Any]] = []
    aggregated_nft_groups: list[dict[str, Any]] = []
    standard_sales: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    cliffs_triggered = 0

    for cust_id, cust_list in customer_sales.items():
        remaining: list[dict[str, Any]] = []

        # Step 1: Optional qualifying stablecoin reporting method (Reg. 1.6045-1(d)(10)(i))
        if optional_stablecoin:
            designated_stables: list[dict[str, Any]] = []
            for s in cust_list:
                stype = str(s.get("sale_type", "standard"))
                if stype == "qualifying_stablecoin_nondesignated":
                    exempt_sale_ids[str(s["sale_id"])] = "exempt_nondesignated_stablecoin_optional_method"
                elif stype == "qualifying_stablecoin_designated":
                    designated_stables.append(s)
                else:
                    remaining.append(s)

            if designated_stables:
                net_total = sum(
                    _to_dec(s["gross_proceeds_usd"]) - _to_dec(s.get("transaction_cost_usd", 0))
                    for s in designated_stables
                )
                if net_total <= stablecoin_cliff:
                    for s in designated_stables:
                        exempt_sale_ids[str(s["sale_id"])] = "exempt_stablecoin_under_10000"
                else:
                    cliffs_triggered += 1
                    findings.append(
                        {
                            "rule_id": "DA-CLIFF-STABLECOIN-10K",
                            "severity": "warning",
                            "category": "de_minimis_cliff",
                            "customer_id": cust_id,
                            "sale_id": None,
                            "message": (
                                f"Qualifying stablecoin net designated proceeds ${_fmt_usd(net_total)} "
                                f"exceed ${_fmt_usd(stablecoin_cliff)} cliff under Reg. 1.6045-1(d)(10)(i). "
                                "Emitting one aggregated Form 1099-DA per stablecoin symbol and DTI."
                            ),
                        }
                    )
                    by_token: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
                    for s in designated_stables:
                        by_token[(str(s["asset_symbol"]).upper(), str(s["dti"]).strip().upper())].append(s)
                    for (sym, dti), grp in sorted(by_token.items()):
                        aggregated_stablecoin_groups.append(
                            {
                                "customer_id": cust_id,
                                "asset_symbol": sym,
                                "dti": dti,
                                "sales": grp,
                                "optional_reason": "qualifying_stablecoin",
                            }
                        )
        else:
            remaining = list(cust_list)

        # Step 2: Optional specified NFT reporting method (Reg. 1.6045-1(d)(10)(iii)(B))
        after_nft: list[dict[str, Any]] = []
        if optional_nft:
            nft_sales: list[dict[str, Any]] = []
            for s in remaining:
                if str(s.get("sale_type", "standard")) == "specified_nft":
                    nft_sales.append(s)
                else:
                    after_nft.append(s)

            if nft_sales:
                nft_net = sum(
                    _to_dec(s["gross_proceeds_usd"]) - _to_dec(s.get("transaction_cost_usd", 0))
                    for s in nft_sales
                )
                if nft_net <= nft_cliff:
                    for s in nft_sales:
                        exempt_sale_ids[str(s["sale_id"])] = "exempt_nft_under_600"
                else:
                    cliffs_triggered += 1
                    findings.append(
                        {
                            "rule_id": "DA-CLIFF-NFT-600",
                            "severity": "warning",
                            "category": "de_minimis_cliff",
                            "customer_id": cust_id,
                            "sale_id": None,
                            "message": (
                                f"Specified NFT net proceeds ${_fmt_usd(nft_net)} exceed "
                                f"${_fmt_usd(nft_cliff)} cliff under Reg. 1.6045-1(d)(10)(iii)(B). "
                                "Reporting aggregated Form 1099-DA with DTI 999999999 and Box 11c creator split."
                            ),
                        }
                    )
                    creator_sales = [s for s in nft_sales if bool(s.get("is_creator_first_sale", False))]
                    secondary_sales = [s for s in nft_sales if not bool(s.get("is_creator_first_sale", False))]
                    if creator_sales:
                        aggregated_nft_groups.append(
                            {
                                "customer_id": cust_id,
                                "is_creator_first_sale": True,
                                "sales": creator_sales,
                                "optional_reason": "specified_nft",
                            }
                        )
                    if secondary_sales:
                        aggregated_nft_groups.append(
                            {
                                "customer_id": cust_id,
                                "is_creator_first_sale": False,
                                "sales": secondary_sales,
                                "optional_reason": "specified_nft",
                            }
                        )
        else:
            after_nft = remaining

        # Step 3: PDAP $600 all-or-nothing cliff on remaining PDAP sales (Reg. 1.6045-1(d)(2)(i)(C))
        pdap_sales = [s for s in after_nft if str(s.get("sale_type", "standard")) == "pdap"]
        non_pdap_sales = [s for s in after_nft if str(s.get("sale_type", "standard")) != "pdap"]

        if pdap_sales:
            pdap_net = sum(
                _to_dec(s["gross_proceeds_usd"]) - _to_dec(s.get("transaction_cost_usd", 0))
                for s in pdap_sales
            )
            if pdap_net <= pdap_cliff:
                for s in pdap_sales:
                    exempt_sale_ids[str(s["sale_id"])] = "exempt_pdap_under_600"
            else:
                cliffs_triggered += 1
                findings.append(
                    {
                        "rule_id": "DA-CLIFF-PDAP-600",
                        "severity": "warning",
                        "category": "de_minimis_cliff",
                        "customer_id": cust_id,
                        "sale_id": None,
                        "message": (
                            f"Customer PDAP proceeds ${_fmt_usd(pdap_net)} exceed ${_fmt_usd(pdap_cliff)} "
                            "all-or-nothing cliff. 100% of remaining PDAP sales must be reported."
                        ),
                    }
                )
                standard_sales.extend(pdap_sales)

        standard_sales.extend(non_pdap_sales)

    return {
        "exempt_sale_ids": exempt_sale_ids,
        "aggregated_stablecoin_groups": aggregated_stablecoin_groups,
        "aggregated_nft_groups": aggregated_nft_groups,
        "standard_sales": standard_sales,
        "findings": findings,
        "cliffs_triggered": cliffs_triggered,
    }


def _build_lot_state(lots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Create mutable exact-Decimal inventory state from raw lot definitions."""
    state: list[dict[str, Any]] = []
    for lot in lots:
        qty = _to_dec(lot["quantity"])
        basis = _to_dec(lot["total_cost_basis_usd"]) + _to_dec(lot.get("acquisition_fee_usd", 0))
        unit_basis = (basis / qty) if qty > 0 else Decimal("0")
        state.append(
            {
                "lot_id": str(lot["lot_id"]),
                "customer_id": str(lot["customer_id"]),
                "asset_symbol": str(lot["asset_symbol"]).upper(),
                "asset_name": str(lot.get("asset_name") or lot["asset_symbol"]),
                "dti": str(lot["dti"]).strip().upper(),
                "acquired_date": _parse_date(str(lot["acquired_date"])),
                "tacked_holding_start_date": (
                    _parse_date(str(lot["tacked_holding_start_date"]))
                    if lot.get("tacked_holding_start_date")
                    else None
                ),
                "initial_qty": qty,
                "remaining_qty": qty,
                "total_basis": basis,
                "remaining_basis": basis,
                "unit_basis": unit_basis,
                "asset_class": str(lot.get("asset_class", "standard")),
                "voluntary_basis_reporting": bool(lot.get("voluntary_basis_reporting", False)),
                "is_creator_first_sale": bool(lot.get("is_creator_first_sale", False)),
            }
        )
    return state


def _select_candidate_lots(
    *,
    inventory: list[dict[str, Any]],
    sale: dict[str, Any],
    method: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Order available lots for a sale under fifo, hifo, or specid."""
    cust_id = str(sale["customer_id"])
    sym = str(sale["asset_symbol"]).upper()
    matching = [
        lot
        for lot in inventory
        if lot["customer_id"] == cust_id and lot["asset_symbol"] == sym and lot["remaining_qty"] > 0
    ]

    errors: list[str] = []
    if method == "fifo":
        matching.sort(key=lambda x: (x["acquired_date"], x["lot_id"]))
        return matching, errors
    if method == "hifo":
        matching.sort(key=lambda x: (-x["unit_basis"], x["acquired_date"], x["lot_id"]))
        return matching, errors
    if method == "specid":
        wanted_ids = [str(lid) for lid in (sale.get("specific_lot_ids") or [])]
        by_id = {lot["lot_id"]: lot for lot in matching}
        selected: list[dict[str, Any]] = []
        for lid in wanted_ids:
            if lid not in by_id:
                errors.append(f"Specified lot '{lid}' not found or exhausted for customer '{cust_id}' and asset '{sym}'.")
            else:
                selected.append(by_id[lid])
        return selected, errors
    raise ValueError(f"Unsupported lot matching method: {method}")


def _classify_slice_bucket(
    *,
    lot: dict[str, Any],
    sale: dict[str, Any],
    covered_cutoff: date,
) -> str:
    """Assign one of the four statutory IRS Form 1099-DA buckets to a consumed lot slice."""
    if bool(sale.get("is_creator_first_sale", False)) or bool(lot.get("is_creator_first_sale", False)):
        return "nft_creator_first_sale"
    if lot["acquired_date"] < covered_cutoff:
        return "noncovered_pre_2026"
    hold_start = lot["tacked_holding_start_date"] or lot["acquired_date"]
    sold_dt = _parse_date(str(sale["sold_date"]))
    if is_long_term_holding(acquired_date=hold_start, sold_date=sold_dt):
        return "covered_long_term"
    return "covered_short_term"


def _emit_aggregated_form(
    *,
    group: dict[str, Any],
    form_index: int,
    rules: dict[str, Any],
    findings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Emit an optional-method aggregated Form 1099-DA for stablecoins or specified NFTs."""
    sales = group["sales"]
    first = sales[0]
    cust_id = str(group["customer_id"])
    tin_type = str(first.get("tin_type", "AUTO"))
    reason = str(group["optional_reason"])
    dti_input = "999999999" if reason == "specified_nft" else str(group["dti"])
    id_check = validate_dti_and_tin(dti=dti_input, tin=str(first["recipient_tin"]), tin_type=tin_type)

    if not id_check["tin"]["valid"]:
        findings.append(
            {
                "rule_id": "DA-TIN-INVALID",
                "severity": "error",
                "category": "identifier_validation",
                "customer_id": cust_id,
                "sale_id": str(first["sale_id"]),
                "message": id_check["tin"]["reason"],
            }
        )
    if not id_check["dti"]["valid"]:
        findings.append(
            {
                "rule_id": "DA-DTIF-INVALID",
                "severity": "error",
                "category": "identifier_validation",
                "customer_id": cust_id,
                "sale_id": str(first["sale_id"]),
                "message": id_check["dti"]["reason"],
            }
        )

    total_units = sum(_to_dec(s["quantity"]) for s in sales)
    total_net_proceeds = sum(
        _to_dec(s["gross_proceeds_usd"]) - _to_dec(s.get("transaction_cost_usd", 0))
        for s in sales
    )
    latest_sold = max(_parse_date(str(s["sold_date"])) for s in sales).isoformat()
    is_creator = bool(group.get("is_creator_first_sale", False))
    asset_name = (
        "Specified NFTs (Optional Method)"
        if reason == "specified_nft"
        else str(first.get("asset_name") or group["asset_symbol"])
    )

    return {
        "form_id": f"1099DA-{form_index:04d}",
        "source_sale_ids": [str(s["sale_id"]) for s in sales],
        "customer_id": cust_id,
        "recipient_tin_masked": id_check["tin"]["masked"],
        "bucket": "optional_aggregated",
        "box_1a_dti": id_check["dti"]["normalized"],
        "box_1b_asset_name": asset_name,
        "box_1c_units": _fmt_units(total_units),
        "box_1d_date_acquired": None,
        "box_1e_date_sold": latest_sold,
        "box_1f_proceeds_usd": _fmt_usd(total_net_proceeds),
        "box_1g_basis_usd": None,
        "box_2_basis_reported": False,
        "box_3b_qof": False,
        "box_6_gain_loss_term": None,
        "box_6_gain_loss_usd": None,
        "box_7_only_cash": all(bool(s.get("only_cash_proceeds", True)) for s in sales),
        "box_9_noncovered": False,
        "box_11a_optional_reason": reason,
        "box_11b_tx_count": len(sales),
        "box_11c_primary_sale_proceeds_usd": _fmt_usd(total_net_proceeds) if is_creator else None,
        "de_minimis_status": f"cliff_exceeded_{reason}_aggregated",
        "lot_allocations": [],
    }


def match_lots_and_split(
    *,
    lots: list[dict[str, Any]],
    sales: list[dict[str, Any]],
    method: str = "fifo",
    rules: dict[str, Any],
    optional_stablecoin: bool = False,
    optional_nft: bool = False,
) -> dict[str, Any]:
    """Run de minimis cliff evaluation, exact Decimal lot matching, 4-bucket splitting, and TIN/DTIF checks."""
    chosen_method = method.strip().lower()
    if chosen_method not in {"fifo", "hifo", "specid"}:
        raise ValueError(f"Method must be fifo, hifo, or specid, got {method}")

    covered_cutoff = _parse_date(str(rules["covered_basis_cutoff"]))
    de_min = evaluate_de_minimis(
        sales=sales,
        rules=rules,
        optional_stablecoin=optional_stablecoin,
        optional_nft=optional_nft,
    )

    inventory = _build_lot_state(lots)
    findings: list[dict[str, Any]] = list(de_min["findings"])
    forms: list[dict[str, Any]] = []
    exempt_records = [
        {"sale_id": sid, "customer_id": str(s["customer_id"]), "reason": de_min["exempt_sale_ids"][sid]}
        for s in sales
        for sid in [str(s["sale_id"])]
        if sid in de_min["exempt_sale_ids"]
    ]

    form_counter = 0
    split_sales_count = 0

    for grp in de_min["aggregated_stablecoin_groups"]:
        form_counter += 1
        forms.append(_emit_aggregated_form(group=grp, form_index=form_counter, rules=rules, findings=findings))

    for grp in de_min["aggregated_nft_groups"]:
        form_counter += 1
        forms.append(_emit_aggregated_form(group=grp, form_index=form_counter, rules=rules, findings=findings))

    ordered_standard = sorted(
        de_min["standard_sales"],
        key=lambda s: (_parse_date(str(s["sold_date"])), str(s["sale_id"])),
    )

    for sale in ordered_standard:
        sale_id = str(sale["sale_id"])
        cust_id = str(sale["customer_id"])
        tin_type = str(sale.get("tin_type", "AUTO"))
        dti_str = str(sale["dti"]).strip().upper()
        id_check = validate_dti_and_tin(dti=dti_str, tin=str(sale["recipient_tin"]), tin_type=tin_type)

        if not id_check["tin"]["valid"]:
            findings.append(
                {
                    "rule_id": "DA-TIN-INVALID",
                    "severity": "error",
                    "category": "identifier_validation",
                    "customer_id": cust_id,
                    "sale_id": sale_id,
                    "message": id_check["tin"]["reason"],
                }
            )
        if not id_check["dti"]["valid"]:
            findings.append(
                {
                    "rule_id": "DA-DTIF-INVALID",
                    "severity": "error",
                    "category": "identifier_validation",
                    "customer_id": cust_id,
                    "sale_id": sale_id,
                    "message": id_check["dti"]["reason"],
                }
            )
        elif id_check["dti"]["is_fallback"]:
            findings.append(
                {
                    "rule_id": "DA-DTIF-UNREGISTERED-FALLBACK",
                    "severity": "note",
                    "category": "identifier_advisory",
                    "customer_id": cust_id,
                    "sale_id": sale_id,
                    "message": id_check["dti"]["reason"],
                }
            )

        sale_qty = _to_dec(sale["quantity"])
        net_proceeds = _to_dec(sale["gross_proceeds_usd"]) - _to_dec(sale.get("transaction_cost_usd", 0))
        candidates, sel_errors = _select_candidate_lots(inventory=inventory, sale=sale, method=chosen_method)
        for err in sel_errors:
            findings.append(
                {
                    "rule_id": "DA-SPECID-MISSING",
                    "severity": "error",
                    "category": "lot_matching",
                    "customer_id": cust_id,
                    "sale_id": sale_id,
                    "message": err,
                }
            )

        qty_left = sale_qty
        slices: list[dict[str, Any]] = []
        for lot in candidates:
            if qty_left <= 0:
                break
            take = min(qty_left, lot["remaining_qty"])
            if take <= 0:
                continue
            if take == lot["remaining_qty"]:
                slice_basis = lot["remaining_basis"]
                lot["remaining_qty"] = Decimal("0")
                lot["remaining_basis"] = Decimal("0")
            else:
                slice_basis = _q2(lot["total_basis"] * take / lot["initial_qty"])
                lot["remaining_qty"] -= take
                lot["remaining_basis"] -= slice_basis
            qty_left -= take
            bucket = _classify_slice_bucket(lot=lot, sale=sale, covered_cutoff=covered_cutoff)
            slices.append(
                {
                    "lot": lot,
                    "qty": take,
                    "basis_usd": slice_basis,
                    "bucket": bucket,
                }
            )

        if qty_left > 0:
            findings.append(
                {
                    "rule_id": "DA-LOT-EXHAUSTION",
                    "severity": "error",
                    "category": "lot_matching",
                    "customer_id": cust_id,
                    "sale_id": sale_id,
                    "message": (
                        f"Insufficient tax-lot inventory for {sale_id}: short by {_fmt_units(qty_left)} "
                        f"{str(sale['asset_symbol']).upper()}."
                    ),
                }
            )

        if not slices:
            continue

        allocated_proceeds = _allocate_cents(
            total_amount=net_proceeds,
            weights=[sl["qty"] for sl in slices],
        )
        for sl, proc in zip(slices, allocated_proceeds):
            sl["proceeds_usd"] = proc

        by_bucket: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for sl in slices:
            by_bucket[sl["bucket"]].append(sl)

        if len(by_bucket) > 1:
            split_sales_count += 1
            findings.append(
                {
                    "rule_id": "DA-MULTI-BUCKET-SPLIT",
                    "severity": "note",
                    "category": "lot_splitting",
                    "customer_id": cust_id,
                    "sale_id": sale_id,
                    "message": (
                        f"Single disposition {sale_id} split across {len(by_bucket)} statutory buckets: "
                        + ", ".join(b for b in BUCKET_ORDER if b in by_bucket)
                        + "."
                    ),
                }
            )

        for bucket in BUCKET_ORDER:
            if bucket not in by_bucket:
                continue
            b_slices = by_bucket[bucket]
            form_counter += 1
            b_qty = sum(sl["qty"] for sl in b_slices)
            b_proceeds = sum(sl["proceeds_usd"] for sl in b_slices)
            acq_dates = {sl["lot"]["acquired_date"].isoformat() for sl in b_slices}
            box_1d = next(iter(acq_dates)) if len(acq_dates) == 1 else "VARIOUS"

            if bucket == "noncovered_pre_2026":
                voluntary = all(sl["lot"]["voluntary_basis_reporting"] for sl in b_slices)
                box_9 = True
                box_2 = voluntary
                b_basis = sum(sl["basis_usd"] for sl in b_slices) if voluntary else None
                term = None
                gain_loss = (b_proceeds - b_basis) if b_basis is not None else None
            else:
                box_9 = False
                box_2 = True
                b_basis = sum(sl["basis_usd"] for sl in b_slices)
                term = "long_term" if bucket == "covered_long_term" else "short_term"
                gain_loss = b_proceeds - b_basis

            is_creator = bucket == "nft_creator_first_sale"
            de_min_status = (
                "cliff_exceeded_pdap_all_or_nothing"
                if str(sale.get("sale_type", "standard")) == "pdap"
                else "standard_reportable"
            )

            forms.append(
                {
                    "form_id": f"1099DA-{form_counter:04d}",
                    "source_sale_ids": [sale_id],
                    "customer_id": cust_id,
                    "recipient_tin_masked": id_check["tin"]["masked"],
                    "bucket": bucket,
                    "box_1a_dti": id_check["dti"]["normalized"],
                    "box_1b_asset_name": str(sale.get("asset_name") or sale["asset_symbol"]),
                    "box_1c_units": _fmt_units(b_qty),
                    "box_1d_date_acquired": box_1d,
                    "box_1e_date_sold": str(sale["sold_date"]),
                    "box_1f_proceeds_usd": _fmt_usd(b_proceeds),
                    "box_1g_basis_usd": _fmt_usd(b_basis) if b_basis is not None else None,
                    "box_2_basis_reported": box_2,
                    "box_3b_qof": bool(sale.get("qof_proceeds", False)),
                    "box_6_gain_loss_term": term,
                    "box_6_gain_loss_usd": _fmt_usd(gain_loss) if gain_loss is not None else None,
                    "box_7_only_cash": bool(sale.get("only_cash_proceeds", True)),
                    "box_9_noncovered": box_9,
                    "box_11a_optional_reason": None,
                    "box_11b_tx_count": None,
                    "box_11c_primary_sale_proceeds_usd": _fmt_usd(b_proceeds) if is_creator else None,
                    "de_minimis_status": de_min_status,
                    "lot_allocations": [
                        {
                            "lot_id": sl["lot"]["lot_id"],
                            "acquired_date": sl["lot"]["acquired_date"].isoformat(),
                            "quantity": _fmt_units(sl["qty"]),
                            "basis_usd": _fmt_usd(sl["basis_usd"]),
                            "proceeds_usd": _fmt_usd(sl["proceeds_usd"]),
                        }
                        for sl in b_slices
                    ],
                }
            )

    bucket_counts = {
        "covered_short_term": sum(1 for f in forms if f["bucket"] == "covered_short_term"),
        "covered_long_term": sum(1 for f in forms if f["bucket"] == "covered_long_term"),
        "noncovered_pre_2026": sum(1 for f in forms if f["bucket"] == "noncovered_pre_2026"),
        "nft_creator_first_sale": sum(1 for f in forms if f["bucket"] == "nft_creator_first_sale"),
        "optional_aggregated": sum(1 for f in forms if f["bucket"] == "optional_aggregated"),
    }
    validation_errors = sum(1 for f in findings if f["severity"] == "error")
    cliffs_triggered = int(de_min["cliffs_triggered"])
    efile_threshold = int(rules["efile_mandate"]["aggregate_electronic_filing_threshold"])

    return {
        "schema_version": str(rules["schema_version"]),
        "tax_year": int(rules["tax_year"]),
        "method": chosen_method,
        "disclaimer": str(rules.get("circular_230_disclaimer", "")),
        "summary": {
            "total_sales_evaluated": len(sales),
            "forms_1099da_emitted": len(forms),
            "exempt_sales_count": len(exempt_records),
            "split_sales_count": split_sales_count,
            "cliffs_triggered_count": cliffs_triggered,
            "validation_errors_count": validation_errors,
            "cliff_or_validation_findings": cliffs_triggered + validation_errors,
            "irs_iris_mandatory_efile": bool(rules["efile_mandate"]["iris_mandatory"]),
            "aggregate_10_return_threshold_met": len(forms) >= efile_threshold,
            "irs_fire_retired": bool(rules["efile_mandate"]["fire_retired"]),
            "bucket_counts": bucket_counts,
        },
        "forms_1099da": forms,
        "exempt_sales": exempt_records,
        "findings": findings,
    }


def build_sarif_report(*, report: dict[str, Any], input_uri: str = "sales.json") -> dict[str, Any]:
    """Convert a 1099-DA validation report into a SARIF 2.1.0 CI gate payload."""
    rules_meta: dict[str, dict[str, Any]] = {}
    sarif_results: list[dict[str, Any]] = []

    for finding in report.get("findings", []):
        rid = str(finding["rule_id"])
        if rid not in rules_meta:
            rules_meta[rid] = {
                "id": rid,
                "name": rid,
                "shortDescription": {"text": f"IRS Form 1099-DA compliance rule {rid}"},
            }
        sarif_results.append(
            {
                "ruleId": rid,
                "level": str(finding["severity"]),
                "message": {"text": str(finding["message"])},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": input_uri},
                        }
                    }
                ],
                "properties": {
                    "category": finding.get("category"),
                    "customer_id": finding.get("customer_id"),
                    "sale_id": finding.get("sale_id"),
                },
            }
        )

    return {
        "$schema": "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/Schemata/sarif-schema-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "irs-1099-da-2026-crypto-iris-pack",
                        "version": ENGINE_VERSION,
                        "informationUri": "https://github.com/GodParticle72774/irs-1099-da-2026-crypto-iris-pack",
                        "rules": list(rules_meta.values()),
                    }
                },
                "results": sarif_results,
            }
        ],
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for offline TY2026 Form 1099-DA lot splitting and IRIS validation."""
    parser = argparse.ArgumentParser(
        description="TY2026 IRS Form 1099-DA Lot-Splitter, De Minimis & IRIS Validator"
    )
    parser.add_argument("--lots", required=True, help="Path to tax lots JSON file")
    parser.add_argument("--sales", required=True, help="Path to customer sales JSON file")
    parser.add_argument(
        "--rules",
        default=str(Path(__file__).resolve().parent / "rules_1099da_2026.json"),
        help="Path to rules_1099da_2026.json",
    )
    parser.add_argument(
        "--method",
        default="fifo",
        choices=["fifo", "hifo", "specid"],
        help="Cost-basis lot relief method (default: fifo)",
    )
    parser.add_argument(
        "--optional-stablecoin",
        action="store_true",
        help="Enable optional reporting method for qualifying stablecoins ($10,000 net cliff)",
    )
    parser.add_argument(
        "--optional-nft",
        action="store_true",
        help="Enable optional reporting method for specified NFTs ($600 net cliff)",
    )
    parser.add_argument("--json-out", help="Optional file path to write JSON validation report")
    parser.add_argument("--sarif-out", help="Optional file path to write SARIF 2.1.0 CI report")
    parser.add_argument(
        "--fail-on-cliff",
        action="store_true",
        help="Exit with code 2 when any de minimis cliff or validation error is detected",
    )

    args = parser.parse_args(argv)
    rules = load_rules(Path(args.rules))
    lots = json.loads(Path(args.lots).read_text(encoding="utf-8"))
    sales = json.loads(Path(args.sales).read_text(encoding="utf-8"))

    report = match_lots_and_split(
        lots=lots,
        sales=sales,
        method=args.method,
        rules=rules,
        optional_stablecoin=args.optional_stablecoin,
        optional_nft=args.optional_nft,
    )

    rendered = json.dumps(report, indent=2) + "\n"
    if args.json_out:
        Path(args.json_out).write_text(rendered, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(rendered)

    if args.sarif_out:
        sarif = build_sarif_report(report=report, input_uri=Path(args.sales).name)
        Path(args.sarif_out).write_text(
            json.dumps(sarif, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    if args.fail_on_cliff and report["summary"]["cliff_or_validation_findings"] > 0:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
