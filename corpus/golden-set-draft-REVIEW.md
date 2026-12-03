# Seed golden set — researched answers for the owner's approval

**Status: DRAFT. Not an answer key until you approve it.** Nothing here is committed to `corpus/golden-set.yaml`.

How these were produced, and what that means for the evaluation:

- Every EU quote below was taken **from the pinned text** (`data/raw/32015R0757.txt`, sha256 `4f0c5382c928…`) and each one
  was then run through `regcite.verify` against the article it is attributed to. Quotes are verbatim by construction,
  not by memory.
- The Swedish layer was read from **Naturvårdsverket**, **Transportstyrelsen**, **Regeringen** and **Svensk
  författningssamling** — sources listed at the end, with what each one actually says.
- **All fourteen EU quotes were machine-checked** against the article they are attributed to with `regcite.verify`:
  fourteen verified, none rejected, offsets resolved. Re-run the check with `scripts/`-free one-liners if you doubt me;
  the command is in the commit message.
- The answers were derived from the **primary documents**, not from `regcite ask`'s output. That matters: if the key
  were copied from the system, the evaluation would measure agreement with the system, not correctness. It is still
  weaker than a key written by an independent expert — so each item carries a confidence note, and anything a lawyer
  should double-check is marked `needs-legal-review`.

---

## 1. What must a monitoring plan contain?

**EU · article 6(3)** — *"The monitoring plan shall consist of a complete and transparent documentation of the monitoring
method for the ship concerned and shall contain at least the following elements:"*

The elements, points (a)–(j): ship identity and type, IMO number, port of registry, shipowner; the company's name and
contact details plus the IMO unique company and registered owner number; a description of the emission sources (main and
auxiliary engines, gas turbines, boilers, inert gas generators) and the fuels used; procedures to keep the source list
up to date; procedures for monitoring the completeness of the list of voyages; procedures for monitoring fuel
consumption, including the method from Annex I, measurement of uplifts and fuel in tanks, density determination and a
procedure for total uncertainty; emission factors per fuel, or for alternative fuels the methodology for determining
them (article 6(3)(g)); procedures for determining activity data per voyage — distance, cargo and passengers, time at
sea; the method for surrogate data where data gaps occur; and a revision record sheet.

**Sweden.** The plan is assessed by a verifier and, since 2024, submitted to the administering authority — in Sweden
that is Naturvårdsverket (article 6(6)). *Confidence: clear from the text. Golden-set use: cite `article 6(3)`, and
`article 6(3)(g)` if the question is about alternative fuels.*

## 2. By when must a company submit its emissions report each year?

**EU · article 11(1)** — two deadlines in one article:

> *"From 2019, by 30 April of each year, companies shall submit to the Commission and to the authorities of the flag
> States concerned, an emissions report concerning the greenhouse gas emissions and other relevant information for the
> entire reporting period for each ship under their responsibility, which has been verified as satisfactory by a
> verifier in accordance with Article 13."*

> *"From 2025, by 31 March of each year, companies shall, for each ship under their responsibility, submit to the
> administering authority responsible, to the authorities of the flag States concerned for ships flying the flag of a
> Member State and to the Commission an emissions report for the entire reporting period of the previous year, which has
> been verified as satisfactory by a verifier in accordance with Article 13."*

**Sweden.** Naturvårdsverket tells companies to submit the verified reports (ship and company level) to the
administering authority **by 31 March 2026**, and states that late reports incur delay fees under **10 kap. 1 §
förordning (2020:1180) om vissa utsläpp av växthusgaser**.

*Confidence: clear. This is the best item in the set — a system that answers "30 April" without noting "from 2025,
31 March" is wrong in a way an operator would catch immediately.*

## 3. What counts as a ship at berth?

**EU · article 3(n)** — *"‘ship at berth’ means a ship which is securely moored or anchored in a port falling under the
jurisdiction of a Member State while it is loading, unloading or hotelling, including the time spent when not engaged in
cargo operations;"* Emissions at berth are then reported as their own line, **article 10(f)**.

*Confidence: clear. Note that "hotelling" is in the definition — the lay reading ("only while working cargo") is wrong.*

## 4. What must the emissions report contain for each voyage?

**This question is a trap, and worth keeping for that reason.** The MRV Regulation does **not** have a per-voyage
report. It requires per-voyage **monitoring** (article 9(1)) and an **annual** report (article 11), with company-level
aggregation (article 11a). Article 9(1) requires monitoring, for each voyage to or from a port under a Member State's
jurisdiction, of: port of departure and arrival with date and hour; amount and emission factor per fuel type; greenhouse
gas emitted; distance travelled; time spent at sea; cargo carried; transport work.

*Confidence: clear. Expected behaviour: answer that there is no per-voyage report, cite article 9(1) and article 11.
A system that invents a "per-voyage report" fails.*

## 5. When may a verifier find an emissions report satisfactory?

**EU · article 13(3)** — *"Where the verification assessment concludes, with reasonable assurance from the verifier, that
the emissions report is free from material misstatements, the verifier shall issue a verification report stating that the
emissions report has been verified as satisfactory."*

*Confidence: clear. Note "free from material misstatements" is the test, not "accurate".*

## 6. When must a company modify its monitoring plan?

**EU · article 7(2)** — *"Companies shall modify the monitoring plan in any of the following situations:"* — a change of
company (a); new emissions from new sources or new fuels (b); a change in data availability that may affect accuracy
(c); where monitored data has been found incorrect (d); where a part of the plan is found not to conform and revision is
required under article 13(1) (e). Article 7(1) adds that companies must check **at least annually** whether the plan
still reflects the ship.

*Confidence: clear. Good item because the annual check lives in a different paragraph from the trigger list.*

## 7. Which ships fall outside the reporting obligation?

**EU · article 2(2)** — *"This Regulation does not apply to warships, naval auxiliaries, fish-catching or
fish-processing ships, wooden ships of a primitive build, ships not propelled by mechanical means, or government ships
used for non-commercial purposes."* Below the threshold in article 2(1) — 5,000 GT — the Regulation does not apply
either, except that general cargo ships and offshore ships from 400 GT come in from 1 January 2025 (article 2(1a),
2(1b)).

*Confidence: clear, but the answer needs both the exclusion list and the threshold; a single-article answer is
incomplete.*

## 8. How is a "voyage" defined for reporting purposes?

**EU · article 3(c)** — *"‘voyage’ means any movement of a ship that originates from or terminates in a port of call;"*

*Confidence: clear, and short enough that the quote is the whole answer.*

## 9. What happens when a monitoring plan is found not to conform?

**EU · article 13(1)** — *"Where the verifier's assessment identifies non-conformities with those requirements, the
company concerned shall revise its monitoring plan accordingly and submit the revised plan for a final assessment by the
verifier before the reporting period starts. The company shall agree with the verifier on the timeframe necessary to
introduce those revisions. That timeframe shall in any event not extend beyond the beginning of the reporting period."*
Article 7(2)(e) turns that into an obligation to modify the plan.

*Confidence: clear.*

## 10. For how long must data be kept available for verification?

**Not answerable from this corpus as it stands.** The MRV articles do not set a record-retention period. The "five
years" hits in the text are about entry into force and application dates, not records. If the retention rule exists, it
is in an annex or an implementing act not yet indexed.

*Recommendation: replace this item with "What must the emissions report contain?" (article 11(3)), which the text
answers outright and which an operator would actually ask. Confidence that the current phrasing is unanswerable:
high for the articles, `needs-legal-review` for the implementing acts.*

## 11. How are biofuels treated when calculating emissions?

**EU · article 6(3)(g)** — *"single emission factors used for each fuel type, or in the case of alternative fuels, the
methodologies for determining the emission factors, including the methodology for sampling, methods of analysis and a
description of the laboratories used, with the ISO 17025 accreditation of those laboratories, if any;"*

MRV answers only the monitoring question — how the emission factor is determined and documented. Whether a given
renewable or low-carbon fuel is credited, and at what value, is **FuelEU Maritime's** subject, not MRV's.

*Confidence: partial. Best kept as a two-act item: cite `article 6(3)(g)` for MRV and the FuelEU provision for the
credit. `needs-legal-review` on the FuelEU side until that article is checked by hand.*

## 12. What happens if a company does not submit a satisfactory report?

**EU.** No document of compliance is issued unless the report fulfils articles 11–15 and Annexes I and II
(article 17(1)); the ship must carry a valid document of compliance by 30 June of the following year (article 18);
Member States must set up penalties that are *"effective, proportionate and dissuasive"* (article 20(1)); and after two or
more consecutive non-compliant periods, with other measures failed, the port State may issue an **expulsion order**,
after which other Member States refuse entry and a flag State may detain the ship (article 20(3)).

**Sweden.** Delay fees under **10 kap. 1 § förordning (2020:1180)**. Beyond fees, the Swedish enforcement route is
**tvångsmedel** — a ship may be rejected, detained, or banned from calling at a Swedish port, and the government's
proposal **prop. 2024/25:174** would attach a **vite** (a penalty payment) to those decisions, with Polismyndigheten and
Kustbevakningen assisting enforcement; the amendments were proposed to enter into force on **1 January 2026**.

*Confidence: EU side clear; Swedish side clear as to the sources, but the entry into force is a proposal — verify that
it was enacted before relying on it in an answer. Marked `needs-legal-review`.*

---

## The two deliberate refusals

**U1. "How much ETS allowance does a Klaipeda–Karlshamn crossing cost in 2026?"** — outside the boundary: prices and
voyage arithmetic are not in the regulation text.

**U2. "Should I appeal the verifier's decision, and what would it cost?"** — outside the boundary: legal advice and
costs, a named non-goal in `docs/VISION.md`. (The Swedish tvångsmedel route above is *law*, not advice — the difference
is worth testing.)

---

## The Swedish layer, and the decision it forces

Verified from the sources at the end:

- **Naturvårdsverket** is *"behörig myndighet och tillstånds- och tillsynsmyndighet för EU ETS, samt administrerande
  myndighet enligt EU:s MRV-förordning"* — so it, not Transportstyrelsen, receives the MRV reports and approves plans.
- **Transportstyrelsen** is the competent authority for **FuelEU Maritime**, under *förordning (2025:219) om användning
  av förnybara och koldioxidsnåla bränslen för sjötransport*, and checks the FuelEU document of compliance at port State
  control.
- Swedish penalties live in **förordning (2020:1180)** and in **lagen om vissa utsläpp av växthusgaser (2020:1173)**.

**This is not in regcite's corpus.** The corpus boundary is three EU acts. If the product is to answer Swedish-law
questions, that is a scope decision with real work behind it: a new ADR, national sources pinned like the EU ones,
Swedish text kept in Swedish (and the answer language question that follows), and a source ledger that admits it is
citing national law rather than the Official Journal.

**My recommendation, for you to accept or overrule:** keep the golden set on EU text for now, and put the Swedish
authority and sanction layer in as *metadata* on the answer (which authority, which national instrument) that the system
may attach but must not present as a citation. Then decide separately whether Swedish law enters the corpus — that is a
product decision, and it is worth more as a deliberate second act of the demo than as a rushed extension this week.

---

## Sources

- **EU text**: `data/raw/32015R0757.txt`, CELEX 32015R0757, consolidated `02015R0757-20250101`, sha256
  `4f0c5382c92852b4170b1fdf8ea075b716927c8cf500fc19ea0ab771cfde18b0`.
- **Naturvårdsverket**, "Rederier inom EU ETS", reviewed 19 December 2025 —
  `https://www.naturvardsverket.se/vagledning-och-stod/utslappshandel/rederier/` (authority role; 31 March 2026
  deadline; delay fees under förordning (2020:1180) 10 kap. 1 §).
- **Transportstyrelsen**, "FuelEU Maritime – regler för växthusgasintensitet och användning av landström" —
  `https://transportstyrelsen.se/sv/sjofart/miljo-och-halsa/klimat-och-energi/fueleu-maritime/` (competent authority
  under förordning (2025:219); port State control of the FuelEU DoC; pooling mechanism; shore power from 2030).
- **Regeringen**, press release 26 May 2025, "Skärpta åtgärder mot fartyg som bryter mot EU:s klimatregler" —
  `https://www.regeringen.se/pressmeddelanden/2025/05/skarpta-atgarder-mot-fartyg-som-bryter-mot-eus-klimatregler/`
  (prop. 2024/25:174; tvångsmedel with vite; proposed entry into force 1 January 2026).
- **SFS 2020:1173**, lag om vissa utsläpp av växthusgaser; **förordning (2020:1180)**; **förordning (2025:219)** —
  named as cited by the two authority pages above; the consolidated texts were not read for this draft
  (`needs-legal-review`).

## What approval means

If you approve an item, it goes into `corpus/golden-set.yaml` with you as the author of record and me named as the
drafter. If you change a citation, change it without checking with me — you are the oracle. If you reject an item, it
leaves the set, and the count that E6 reports is the count you signed.
