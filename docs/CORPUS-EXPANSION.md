# Corpus expansion: the maritime-wide profile

Done 2026-12-14. Brief: grow the maritime corpus from three acts to at least 25 EU maritime instruments taken from Cellar, verify every CELEX, list what was rejected, keep the three original digests, and measure before and after on the same golden set.

**Outcome.** 48 acts and 4,192 passages, against 3 acts and 1,132 passages. On the 14-question golden set, the 48 acts answer **worse**: 10 of 14 pass, against 13 of 14. So the 48 acts ship as a second profile, `maritime-wide`, and `maritime` (the three acts) stays the default and the live app. No gate was lowered. Every `maritime` number, baseline and digest is unchanged, and `maritime-wide` has its own first baselines (`corpus/eval-baseline-wide.json`, `corpus/agent-eval-baseline-wide.json`), which CI gates like the others.

```
uv run python scripts/fetch_corpus.py --corpus maritime-wide        # into data/maritime-wide/raw (ignored)
uv run regcite ask --corpus maritime-wide "What does Directive 2009/16/EC require of port State control?"
uv run regcite eval --corpus maritime-wide                          # gate on its own baseline
uv run python scripts/ablation.py --print --corpus maritime-wide    # the tables below
```

## Method

1. **Find.** Queries against the Cellar SPARQL endpoint (`https://publications.europa.eu/webapi/rdf/sparql`) for the brief's subjects, using the acts each principal act is based on, amends or is amended by (`cdm:resource_legal_based_on_resource_legal`, `cdm:resource_legal_amends_resource_legal`). No CELEX number was typed from memory. 59 candidates.
2. **Verify each CELEX in Cellar.** It must exist (`cdm:resource_legal_id_celex`), have an English title (`cdm:expression_title`) and be in force (`cdm:resource_legal_in-force`). Consolidations were listed through `cdm:act_consolidated_consolidates_resource_legal`, not guessed.
3. **Fetch.** The English XHTML of the latest consolidation (`Accept: application/xhtml+xml`, `Accept-Language: eng`). The original text was used only where Cellar answered 404 for the consolidation; a text that did not parse was rejected, never swapped for an older one.
4. **Pin.** The text was normalised with normaliser 1 (unchanged; no ADR needed) and its sha256 written into `corpus/maritime-wide.yaml` with the https `source_url` and `fetched_on: "2026-12-14"`. `scripts/fetch_corpus.py --corpus maritime-wide --check` re-fetches every act and compares digests: 48 OK, and CI runs that check on every push. How each digest was copied into the file was not recorded; the re-fetch is what holds them.
5. **Parse whole.** Each added act's article numbers were written down from the XHTML (`id="art_N"`, or the article headings for two acts with no ids) in `tests/added_acts.py`. `tests/test_acts.py` checks that nothing is missing or invented, that every byte is accounted for, and that every passage verifies under its own path, for all 48 acts.

The first three entries of `corpus/maritime-wide.yaml` are those of `corpus/manifest.yaml`, field for field; `tests/test_corpus.py` asserts it.

### Parser changes, and what they did not change

Two additions to `src/regcite/parse.py`, needed by the new acts:

- A lettered list under a numbered point, `(1) ... (a), (b)`, as in many definitions articles, is read when the letters run in sequence from (a). Anything else under a numbered point is still refused.
- An act's body also ends at its signature (`Done at Brussels, ...`) or at a consolidation's first footnote, for acts with no annex and no binding-effect sentence.

All 2,776 passages of the `maritime` and `reach` profiles chunk identically before and after, field for field, and the `maritime` eval gives the same 14 item results and the same metrics as its committed baseline. Re-checked on 2026-12-17 at `8392316`: the passages against the parser of `fb7bf8a`, the eval against its baseline ([run](runs/wide-2026-12-17.md)).

`directive` became a framing word, like `regulation`: "Article 6(1) of Directive 2003/87/EC" is scoped by its number. The `maritime` profile still reads a bare "Directive" as the ETS Directive. `maritime-wide` does not (it holds 15 Directives) and gives each principal act the names a reader uses for it.

## Added: 45 acts, 48 in all

The first three rows are the original acts, unchanged. "articles" and "passages" are those the parser produces and the tests pin; "original" means Cellar served no consolidation (404) or none exists.

| # | CELEX | act | version | articles | passages |
|---|---|---|---|---|---|
| 1 | 32003L0087 | EU ETS Directive 2003/87/EC | 02003L0087-20240301 | - | 606 |
| 2 | 32015R0757 | MRV Regulation (EU) 2015/757 | 02015R0757-20250101 | - | 219 |
| 3 | 32023R1805 | FuelEU Maritime Regulation (EU) 2023/1805 | original | - | 307 |
| 4 | 32016L0802 | Directive (EU) 2016/802 relating to a reduction in the sulphur content of certain liquid fuels | original | 21 | 140 |
| 5 | 32019L0883 | Directive (EU) 2019/883 on port reception facilities for the delivery of waste from ships, amending Directive 2010/65/EU ... | 02019L0883-20190607 | 26 | 159 |
| 6 | 32005L0035 | Directive 2005/35/EC on ship-source pollution and on the introduction of penalties for infringements | 02005L0035-20250105 | 19 | 95 |
| 7 | 32009L0016 | Directive 2009/16/EC on port State control | 02009L0016-20250105 | 43 | 252 |
| 8 | 32009L0021 | Directive 2009/21/EC on compliance with flag State requirements | 02009L0021-20250105 | 20 | 87 |
| 9 | 32002L0059 | Directive 2002/59/EC establishing a Community vessel traffic monitoring and information system and repealing Council ... | 02002L0059-20250518 | 40 | 193 |
| 10 | 32023R1804 | Regulation (EU) 2023/1804 on the deployment of alternative fuels infrastructure, and repealing Directive 2014/94/EU | 02023R1804-20260108 | 26 | 365 |
| 11 | 32009L0018 | Directive 2009/18/EC establishing the fundamental principles governing the investigation of accidents in the maritime ... | 02009L0018-20241226 | 29 | 166 |
| 12 | 32009L0015 | Directive 2009/15/EC on common rules and standards for ship inspection and survey organisations and for the relevant ... | 02009L0015-20190726 | 17 | 59 |
| 13 | 32003R0782 | Regulation (EC) No 782/2003 on the prohibition of organotin compounds on ships | 02003R0782-20090420 | 11 | 42 |
| 14 | 32013R1257 | Regulation (EU) No 1257/2013 on ship recycling and amending Regulation (EC) No 1013/2006 and Directive 2009/16/EC Text with ... | 02013R1257-20240520 | 32 | 279 |
| 15 | 32014L0090 | Directive 2014/90/EU on marine equipment and repealing Council Directive 96/98/EC | 02014L0090-20260802 | 42 | 241 |
| 16 | 32019R1239 | Regulation (EU) 2019/1239 establishing a European Maritime Single Window environment and repealing Directive 2010/65/EU | 02019R1239-20250815 | 26 | 134 |
| 17 | 32004R0725 | Regulation (EC) No 725/2004 on enhancing ship and port facility security | 02004R0725-20090420 | 15 | 84 |
| 18 | 32022L0993 | Directive (EU) 2022/993 on the minimum level of training of seafarers | original | 36 | 309 |
| 19 | 32016R2071 | Commission Delegated Regulation (EU) 2016/2071 amending Regulation (EU) 2015/757 of the European Parliament and of the Council as regards the ... | original | 2 | 2 |
| 20 | 32016R1928 | Commission Implementing Regulation (EU) 2016/1928 on determination of cargo carried for categories of ships other than passenger, ro-ro and ... | original | 4 | 31 |
| 21 | 32023R2849 | Commission Delegated Regulation (EU) 2023/2849 supplementing Regulation (EU) 2015/757 of the European Parliament and of the Council as regards ... | original | 3 | 35 |
| 22 | 32023R2776 | Commission Delegated Regulation (EU) 2023/2776 amending Regulation (EU) 2015/757 of the European Parliament and of the Council as regards the ... | original | 2 | 4 |
| 23 | 32023R2449 | Commission Implementing Regulation (EU) 2023/2449 laying down rules for the application of Regulation (EU) 2015/757 of the European Parliament and ... | original | 6 | 16 |
| 24 | 32024R3214 | Commission Delegated Regulation (EU) 2024/3214 amending Regulation (EU) 2015/757 of the European Parliament and of the Council as regards the ... | original | 2 | 4 |
| 25 | 32024R2031 | Commission Implementing Regulation (EU) 2024/2031 on the template for monitoring plans pursuant to Regulation (EU) 2023/1805 of the European ... | original | 2 | 4 |
| 26 | 32025R0192 | Commission Delegated Regulation (EU) 2025/192 on procedures for the accreditation of verifiers pursuant to Regulation (EU) 2023/1805 of the ... | original | 27 | 156 |
| 27 | 32025R1127 | Commission Implementing Regulation (EU) 2025/1127 laying down rules for the application of Regulation (EU) 2023/1805 of the European Parliament ... | 02025R1127-20261210 | 2 | 2 |
| 28 | 32011L0015 | Commission Directive 2011/15/EU amending Directive 2002/59/EC of the European Parliament and of the Council establishing a ... | original | 4 | 9 |
| 29 | 32014L0100 | Commission Directive 2014/100/EU amending Directive 2002/59/EC of the European Parliament and of the Council establishing a ... | original | 4 | 5 |
| 30 | 32025L0811 | Commission Delegated Directive (EU) 2025/811 amending Annex I to Directive 2002/59/EC of the European Parliament and of the Council as ... | original | 4 | 5 |
| 31 | 32010R0428 | Commission Regulation (EU) No 428/2010 implementing Article 14 of Directive 2009/16/EC of the European Parliament and of the Council as ... | original | 2 | 2 |
| 32 | 32010R0801 | Commission Regulation (EU) No 801/2010 implementing Article 10(3) of Directive 2009/16/EC of the European Parliament and of the Council ... | original | 3 | 6 |
| 33 | 32010R0802 | Commission Regulation (EU) No 802/2010 implementing Article 10(3) and Article 27 of Directive 2009/16/EC of the European Parliament and ... | 02010R0802-20130104 | 4 | 12 |
| 34 | 32012R1205 | Commission Implementing Regulation (EU) No 1205/2012 amending Regulation (EU) No 802/2010 as regards the company performance | original | 2 | 5 |
| 35 | 32018R0414 | Commission Delegated Regulation (EU) 2018/414 supplementing Directive 2014/90/EU of the European Parliament and of the Council as regards the ... | original | 2 | 2 |
| 36 | 32018R0608 | Commission Implementing Regulation (EU) 2018/608 laying down technical criteria for electronic tags for marine equipment | original | 4 | 9 |
| 37 | 32021L1206 | Commission Delegated Directive (EU) 2021/1206 amending Annex III to Directive 2014/90/EU of the European Parliament and of the Council on ... | original | 4 | 5 |
| 38 | 32024R1295 | Commission Delegated Regulation (EU) 2024/1295 on harmonised technical specifications and testing standards for fire hoses | original | 2 | 2 |
| 39 | 32026R1434 | Commission Implementing Regulation (EU) 2026/1434 laying down rules for the application of Directive 2014/90/EU of the European Parliament and of ... | original | 4 | 5 |
| 40 | 32022R0089 | Commission Implementing Regulation (EU) 2022/89 laying down rules for the application of Directive (EU) 2019/883 of the European Parliament and ... | original | 3 | 9 |
| 41 | 32022R0090 | Commission Implementing Regulation (EU) 2022/90 laying down rules for the application of Directive (EU) 2019/883 of the European Parliament and ... | original | 3 | 11 |
| 42 | 32022R0091 | Commission Implementing Regulation (EU) 2022/91 defining the criteria for determining that a ship produces reduced quantities of waste and ... | original | 2 | 3 |
| 43 | 32022R0092 | Commission Implementing Regulation (EU) 2022/92 laying down rules for the application of Directive (EU) 2019/883 of the European Parliament and ... | 02022R0092-20240414 | 5 | 15 |
| 44 | 32024R0917 | Commission Implementing Regulation (EU) 2024/917 amending Implementing Regulation (EU) 2022/92 as regards certain reporting requirements for ... | original | 2 | 2 |
| 45 | 32025R0645 | Commission Delegated Regulation (EU) 2025/645 supplementing Regulation (EU) 2023/1804 of the European Parliament and of the Council as regards ... | original | 2 | 17 |
| 46 | 32025R0655 | Commission Implementing Regulation (EU) 2025/655 laying down rules for the application of Regulation (EU) 2023/1804 of the European Parliament ... | original | 5 | 22 |
| 47 | 32025R0656 | Commission Delegated Regulation (EU) 2025/656 amending Regulation (EU) 2023/1804 of the European Parliament and of the Council as regards ... | original | 2 | 2 |
| 48 | 32025R0671 | Commission Delegated Regulation (EU) 2025/671 amending Regulation (EU) 2023/1804 of the European Parliament and of the Council as regards ... | original | 2 | 53 |
**Totals.** 48 acts, 4,192 passages: 1,132 from the original three, 3,060 added. The top three by passages are the ETS Directive 2003/87/EC (606), AFIR (EU) 2023/1804 (365) and Directive (EU) 2022/993 on seafarers' training (309). Both stop limits were far off. 4,192 passages is about a tenth of the 40,000 limit. The image does not index this profile, so its indexing time in the container was not measured.

## Rejected: 14 candidates

All 14 resolved in Cellar; none was a bad CELEX. Each was refused for one of the two reasons below.

**Not in force** (Cellar `resource_legal_in-force` = 0):

| CELEX | act | note |
|---|---|---|
| 32014L0094 | Directive 2014/94/EU on alternative fuels infrastructure | repealed by AFIR (EU) 2023/1804, which is added |
| 32002R1406 | Regulation (EC) No 1406/2002 establishing a European Maritime Safety Agency | |
| 32012L0033 | Directive 2012/33/EU amending Directive 1999/32/EC (sulphur) | the parser also refused it: a label occurs twice |
| 32000L0059 | Directive 2000/59/EC on port reception facilities | replaced by Directive (EU) 2019/883, which is added; the parser also found no articles |
| 32016R1927 | Implementing Regulation (EU) 2016/1927 on MRV templates | |
| 32016R2072 | Delegated Regulation (EU) 2016/2072 on MRV verification | its consolidation also answered 404 |

**In force, but the parser cannot read the whole text** (rejected rather than pinned in part):

| CELEX | act | what the parser refused |
|---|---|---|
| 32009R0391 | Regulation (EC) No 391/2009 on ship inspection and survey organisations | repeated article numbers |
| 32017L2110 | Directive (EU) 2017/2110 on inspections of ro-ro passenger ships | article 14(7): a quotation that never closes |
| 32009L0045 | Directive 2009/45/EC on safety rules for passenger ships | article 4(1): a quotation that never closes |
| 32023L0959 | Directive (EU) 2023/959 amending the ETS Directive | article 1(1): (b) under a numeric point |
| 32023R0957 | Regulation (EU) 2023/957 amending the MRV Regulation | article 1(5)(a): (c) under a numeric point |
| 32023R2917 | Delegated Regulation (EU) 2023/2917 on MRV verification | consolidation 404; original: (i) under a numeric point |
| 32024R2027 | Implementing Regulation (EU) 2024/2027 on FuelEU verification | consolidation 404; original: (i) under a numeric point |
| 32026R0394 | Implementing Regulation (EU) 2026/394 under FuelEU | article 3(1)(4): (b) under a numeric point |

The two amending acts of 2023 are already part of the consolidated ETS Directive and MRV Regulation the corpus pins, so their text is there in force.

## Before and after

Both profiles measured on 2026-12-17 on the same laptop, minutes apart, at the clean commit `8392316`, with `uv run regcite eval [--corpus maritime-wide]` and `uv run python scripts/ablation.py --print [--include-annexes] [--corpus maritime-wide]`: the record is [runs/wide-2026-12-17.md](runs/wide-2026-12-17.md). The golden set (14 questions, 12 answerable) and the annex set (3) are unchanged, and every figure but latency equals the committed baselines and the first measurement of 2026-12-14 (on `fb7bf8a` with the profile not yet committed, the tree that became `617befb`). The `maritime` annex row is [ABLATION.md](ABLATION.md)'s, at `28b5d15`.

### Eval, the shipped path (hybrid + answer + verifier)

| metric | maritime, 3 acts, 1,132 passages | maritime-wide, 48 acts, 4,192 passages |
|---|---|---|
| items passed | 13/14 | 10/14 |
| citation coverage | 0.923 (12/13) | 0.615 (8/13) |
| items citing all required | 0.917 (11/12) | 0.667 (8/12) |
| refusal accuracy | 0.929 (13/14) | 0.929 (13/14) |
| verification rate | 1.000 (90/90) | 1.000 (76/76) |
| recall@10 | 0.681 | 0.639 |
| MRR | 0.603 | 0.569 |

### Ablation: retrieval

| configuration | recall@5 | recall@10 | all required in top 10 | MRR | latency median / p95 ms |
|---|---|---|---|---|---|
| 1. dense only, maritime | 0.514 | 0.639 | 9/12 | 0.513 | 22.9 / 58.4 |
| 1. dense only, wide | 0.514 | 0.597 | 8/12 | 0.467 | 29.5 / 44.6 |
| 2. bm25 only, maritime | 0.667 | 0.667 | 9/12 | 0.643 | 29.5 / 46.8 |
| 2. bm25 only, wide | 0.611 | 0.639 | 8/12 | 0.448 | 95.8 / 159.6 |
| 3. hybrid (RRF), maritime | 0.681 | 0.681 | 9/12 | 0.641 | 39.6 / 76.2 |
| 3. hybrid (RRF), wide | 0.639 | 0.639 | 8/12 | 0.606 | 121.5 / 260.7 |
| 4. hybrid + rerank, maritime | 0.639 | 0.750 | 10/12 | 0.679 | 1599.2 / 3658.7 |
| 4. hybrid + rerank, wide | 0.611 | 0.722 | 9/12 | 0.606 | 1578.4 / 4196.3 |

### Ablation: the full path

| path | profile | pass | citation coverage | all required | refusal accuracy | verification | latency median / p95 ms |
|---|---|---|---|---|---|---|---|
| bm25 + answer + verifier | maritime | 12/14 | 0.846 | 0.833 | 0.929 | 91/91 | 54.2 / 82.8 |
| bm25 + answer + verifier | wide | 12/14 | 0.846 | 0.833 | 0.929 | 95/95 | 172.3 / 388.5 |
| hybrid + answer + verifier (shipped) | maritime | 13/14 | 0.923 | 0.917 | 0.929 | 90/90 | 87.9 / 145.8 |
| hybrid + answer + verifier (shipped) | wide | 10/14 | 0.615 | 0.667 | 0.929 | 76/76 | 234.1 / 448.7 |
| hybrid + rerank + verifier | maritime | 12/14 | 0.846 | 0.833 | 0.929 | 91/91 | 1158.2 / 2833.0 |
| hybrid + rerank + verifier | wide | 11/14 | 0.769 | 0.750 | 0.929 | 80/80 | 1601.6 / 2705.0 |

### Annexes on (`--include-annexes`)

| profile | the 14, annexes off / on | annex set (3) | annex citation accuracy | verification, shipped path |
|---|---|---|---|---|
| maritime | 13/14 / 13/14 | 3/3 | 0.750 (3/4) | 94/94 |
| maritime-wide | 10/14 / 10/14 | 3/3 | 0.750 (3/4) | 80/80 |

With annexes on, no question of the 14 changed result in either profile. Across the 48 acts the annex report keeps 48 tables (665 rows); in `maritime` it is 3 tables (53 rows), unchanged (`docs/ANNEXES.md` remains that profile's report).

### The latency cost

On the shipped path, the median goes from 88 ms to 234 ms (2.7×) and the p95 from 146 ms to 449 ms (3.1×), with 3.7× the passages. The search step alone (hybrid RRF) goes from 40 to 122 ms median and from 76 to 261 ms p95. BM25 alone slows the most, 30 to 96 ms median: it scores every passage. The reranked paths are dominated by the cross-encoder, which scores a fixed number of candidates, so their latency grows least in proportion. These are single-laptop timings, one run each, and they move between runs. The ratio means more than the absolute figures.

## Why recall dropped

The drop is in retrieval, and mostly in its dense half. BM25 alone keeps 12/14 on the full path, but its MRR falls from 0.643 to 0.448. The golden set asks about the MRV Regulation and FuelEU. The 45 added acts include nine MRV and FuelEU implementing and delegated acts, and the EMSWe Regulation, which use the same vocabulary: monitoring plans, verifiers, emissions reports, port calls. With 3,060 more passages competing for the same top places, the required MRV articles rank lower. Only one failure cites an added act outright; in the other two, the answer is built from other passages of the original acts once the required one has fallen out of reach:

- **mrv-07** cites Regulation (EU) 2019/1239 (EMSWe) article 8(3) in place of MRV article 2(2).
- **mrv-09** misses MRV article 13(1) and cites MRV 7(2)(e) and FuelEU 9(2)(e) and 11(1).
- **mrv-12** cites MRV article 11(1) in place of article 20(1) and 20(3).
- **mrv-11** fails in both profiles, refused for insufficient evidence.

Refusal accuracy is unchanged, and so is the verification rate: every displayed quote still verifies against its pinned text. The wide profile does not invent text; it finds the right article less often. It also answers questions the three acts had to refuse: port State control, ship recycling and the hydrogen provisions of AFIR are answered from their own acts (`tests/test_acts.py`). The 14-question set does not measure that gain. It was written for the three acts.

## What would make the wide profile the default

These are not done here, and each would need its own measured change:

- a golden set that also asks about the added acts;
- scoping a question to the act it names before retrieval, so an MRV question searches MRV and its implementing acts;
- the rejected parse cases above.

Until `maritime-wide` beats `maritime` on a golden set that covers it, the live app stays on `maritime` (1,132 passages, `docs/DEPLOYED.md`), and no deploy was made for this change.
