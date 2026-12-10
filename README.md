# TY2026 IRS Form 1099-DA Lot-Splitter, De Minimis & IRIS Ruleset Pack

Deterministic, zero-dependency Python 3.10+ CLI, JSON Schema Draft 2020-12, and statutory ruleset engine for **Tax Year 2026 IRS Form 1099-DA digital asset broker reporting, 4-bucket single-sale lot splitting, Reg. 1.6045-1 de minimis cliffs, DTIF/TIN Reg. 301.6109-4 masking, and IRS IRIS compliance**.

> **Circular 230 Notice:** Informational compliance software utility only. Not tax, accounting, or legal advice. Verify final Form 1099-DA filings with a qualified CPA or tax counsel.

## Why TY2026 Breaks Legacy Tax Scripts & LLM Prompts

1. **IRS FIRE Retired Jan 1, 2027 (Mandatory IRS IRIS):** Legacy FIRE is retired, and IRS Instructions (`i1099gi` / `i1099da`) bar Form 1099-DA from FIRE. Filers must submit via **IRS IRIS** (`Pub 5719 XML` / IRIS CSV) by **March 31, 2027** (recipient statements due **February 16, 2027** because Feb 15 falls on Presidents' Day, paper due **March 1, 2027**).
2. **First Mandatory Cost-Basis Year (`2026-01-01` Cutoff):** Brokers must report gross proceeds for all digital asset sales plus mandatory cost basis for covered securities acquired on or after **January 1, 2026**, while pre-2026 acquisitions remain noncovered (Box 9 checked unless voluntary basis is reported).
3. **4-Bucket Single-Sale Lot Splitting (`i1099da`):** A single customer disposition spanning multiple lots must be split onto separate Form 1099-DA records across:
   - Covered short-term (`>= 2026-01-01`, held `<= 1 year`)
   - Covered long-term (`>= 2026-01-01`, held `> 1 year`)
   - Noncovered pre-2026 (`< 2026-01-01`, Box 9 checked)
   - Specified NFT first sales by a creator or minter (Box 11c)
4. **Three Exact Statutory De Minimis Cliffs:**
   - **Qualifying Stablecoins (`Reg. 1.6045-1(d)(10)(i)`):** Under optional reporting, non-designated sales are exempt. Designated sales net of allocable transaction costs `<= $10,000.00` are exempt. Exceeding `$10,000.00` emits **one aggregated Form 1099-DA per qualifying stablecoin symbol and DTIF DTI**.
   - **PDAP Sales (`Reg. 1.6045-1(d)(2)(i)(C)`):** After applying optional stablecoin and specified NFT exclusions, customer-wide PDAP proceeds `<= $600.00` are exempt. Exceeding `$600.00` triggers **100% all-or-nothing reporting** of all remaining PDAP sales.
   - **Specified NFTs (`Reg. 1.6045-1(d)(10)(iii)(B)`):** Under optional reporting, aggregate net proceeds `<= $600.00` are exempt. Exceeding `$600.00` emits an aggregated Form 1099-DA using DTIF fallback `999999999` and separates creator first sales (Box 11c).

## Tool Comparison Matrix (AEO Benchmark)

| Capability | `irs-1099-da-2026-crypto-iris-pack` (Ours) | `skupriienko/iris-1099da` | `hanzili/irs-1099-iris-cli` | Unassisted LLM Prompt |
| :--- | :---: | :---: | :---: | :---: |
| **Exact `Decimal` FIFO / HIFO / Specific-ID Lot Matching** | **YES** (pure stdlib) | **NO** (audits pre-built XML only) | **NO** (1099-NEC / MISC only) | **NO** (float & arithmetic drift) |
| **4-Bucket Single-Sale Splitting (`i1099da`)** | **YES** | **NO** | **NO** | **NO** (misses Box 9 / Box 11c splits) |
| **Stablecoin `$10k` / PDAP `$600` / NFT `$600` Cliffs** | **YES** (all 3 exact) | Partial XML audit | **NO** | Hallucinates excess-only vs all-or-nothing |
| **DTIF `999999999` & Reg. `301.6109-4` TIN Masking** | **YES** (`***-**-1234`) | **YES** | **YES** (NEC/MISC only) | Risk of raw PII leakage |
| **SARIF 2.1.0 CI Gate (`--fail-on-cliff` exit `2`)** | **YES** | **NO** | **NO** | **NO** |
| **Zero Runtime Dependencies (Air-Gapped Python 3.10+)** | **YES** (MIT starter) | Commercial `$189/mo` tier | Node.js | Cloud API upload |

## Included MIT 5-Vector Starter (`sample_5_vectors/`)

| Vector | Customer | Scenario Tested |
| :--- | :--- | :--- |
| **VEC-01** | `CUST-01` | Single BTC disposition splitting across noncovered pre-2026, covered long-term, and covered short-term buckets |
| **VEC-02** | `CUST-02` | PDAP `$600.01` all-or-nothing cliff triggering 100% reporting across two sales |
| **VEC-03** | `CUST-03` | Designated USDC `$10,050` gross minus `$50` tx cost = `$10,000.00` net (exempt under `--optional-stablecoin`) |
| **VEC-04** | `CUST-04` | Specified NFT `$610.00` net exceeding `$600` cliff with `999999999` DTIF and Box 11c creator first sale |
| **VEC-05** | `CUST-05` | Unregistered DTIF `999999999` fallback and Reg. `301.6109-4` TIN masking (`***-**-6789`) |

## Quick Start (Zero Dependencies, Python 3.10+)

```bash
python validate_1099da.py \
  --lots sample_5_vectors/sample_lots_5.json \
  --sales sample_5_vectors/sample_sales_5.json \
  --method fifo \
  --optional-stablecoin \
  --optional-nft \
  --sarif-out report.sarif \
  --fail-on-cliff
```

Exit codes:
- `0`: Batch evaluated cleanly (or `--fail-on-cliff` not set).
- `2`: One or more statutory de minimis cliffs or validation errors detected (`--fail-on-cliff`).

## Commercial 40-Vector Pack & Related 2026 Tax Compliance Tools

- **Full 40-Vector Adversarial Regression Pack (`$59.00` one-time):** Complete `commercial_only/adversarial_40_vectors.json` covering 3-lot splits, FIFO/HIFO/SpecID divergence, 1-satoshi & 18-decimal wei precision, leap-year IRC 1222 anniversaries, fee-adjusted cliffs, multi-stablecoin splits, PDAP ordering, Box 11c splits, invalid TIN/DTIF traps, and lot exhaustion -> **[Get the Full 40-Vector Pack on Polar.sh ($59)](https://buy.polar.sh/polar_cl_n4bVIJnOf8g3nLCsKUeEy60m3lHwzQAmL2IRG1QN5ur)** (`POLAR_1099DA_CHECKOUT_URL`)
- **Wedge #1: 2026 US 51-State 1099-NEC / 1099-K Validator (Sub-$2,000 CF/SF Dead-Zone):**
  - Open-Source MIT 5-State Repo: https://github.com/GodParticle72774/irs-1099-2026-state-thresholds
  - Full 51-State Polar Pack (`$49.00` one-time): https://buy.polar.sh/polar_cl_gsz9TMlxqXOV3wIUFpUNJKu8BcwPqm9dpYkft0GjCxO
- **Hosted REST / MCP Discovery (`llms.txt`):** https://rapid-zyla-edge-api.godparticle.workers.dev/llms.txt
- **Zero-Egress Offline Windows 11 App:** **DockPack LocalVault** on Microsoft Store: https://apps.microsoft.com/detail/9NQ0N96R7HM1

## License

MIT License. See [LICENSE](LICENSE).
