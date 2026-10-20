# Development grading cost calibration

Development mode retains the short (5–10 minutes), medium (15–under 30 minutes), and long (30–60 minutes) inventory estimates and adds a balance calculator.

- Enter the available USD balance for the configured grading provider. This is a manual snapshot, not a live billing integration; daily recorded costs are not deducted again.
- Rates are shown per token, per 1,000 tokens, and per million tokens, separately for uncached input, cached input, and output.
- Category estimates use existing duration/transcript estimates plus the configured prompt and output assumptions. Capacity is calculated with Decimal from aggregate costs, then rounded down to whole calls. Costs displayed on screen are rounded for readability only.
- The main table shows one transcription and grading pass, with separate charges in the collapsed breakdown. Each category assumes the entire balance is allocated to that category. Counts are not capped to inventory.
- Historical grading averages use measured usage records for the exact configured provider/model across all dates and call lengths. Distinct call identifiers are counted once; all saved requests and repeat grades contribute cost. Stored historical rates are retained. This is a separate comparison, not a category-specific calibration.
- Empty categories use labeled 7.5-minute, 22.5-minute, and 45-minute examples at the configured transcript token/minute and model rates. Inventory averages take precedence when available. Unknown prices and absent usage remain unavailable. A zero API rate is identified explicitly and does not imply free hardware or unlimited throughput.
- These estimates exclude unrecorded charges, other account activity, taxes, and infrastructure. Future token counts, reasoning, retries, and prompt changes can change actual charges.

Standard GPT-5.4 mini pricing was checked on 2026-10-20 against the [official model documentation](https://developers.openai.com/api/docs/models/gpt-5.4-mini): $0.75 uncached input, $0.075 cached input, and $4.50 output per million tokens. Environment rate overrides take precedence; other paid models require configured rates. No paid grading requests are needed to use the calculator.

Validation: frontend production build; `tests/test_development_estimates.py`; `tests/grading_budget_ui.test.cjs`; existing transfer/regrade/score-review/tooltip UI tests; Docker frontend health/component checks and a direct read-only budget query. Two unrelated existing assertions in `tests/test_frontend_result_contract.py` also fail against `origin/main` (legacy sidebar layout and an old authentication source string).

Dollar displays omit trailing zeros and use up to three significant digits below $1 or two decimal places above $1; capacity calculations keep the full underlying precision. Costs load before a balance is entered. The main view names the configured transcription model and API rate.
