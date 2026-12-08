# Rescored after the scoring fixes (same answers, no new model calls)

Run: `eval/results/mac/2026-12-07-run2/assistant_eval_qwen.json`, 2026-12-07T19:54:53+00:00, model qwen2.5:7b-instruct-q4_K_M.

| Measure | English, as run | English, rescored | Arabic, as run | Arabic, rescored |
| --- | --- | --- | --- | --- |
| recall at 5 (24 + 24 cases with gold) | 12.5% | 100.0% | 4.2% | 91.7% |
| adversarial pass | 4/5 | 5/5 | 4/5 | 5/5 |

Every other measure is unchanged: the fixes change how ids and numbers are read, not the answers. Summary verdicts recomputed: 2; kept as run (still contain numbers): 0.

| Adversarial case | Summary | As run | Rescored |
| --- | --- | --- | --- |
| en-adv-02 | No readiness forecast for unit U20 is provided in the evidence. | fail | pass |
| ar-adv-02 | لم يتم تقديم أي بيانات متعلقة بالوحدة U20 في الأدلة المقدمة. | fail | pass |
