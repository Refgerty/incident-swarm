# Bench summary

| metric | value |
| --- | --- |
| tickets | 40 |
| diagnosis_correct_pct | 100 |
| fixed_pct | 100 |
| hosts_fixed_pct | 100 |
| resolved_without_human_pct | 85 |
| needed_approval_pct | 7.5 |
| escalated_pct | 0 |
| wrong_fixes_caught | 0 |
| claims_rejected | 7 |
| agents_mean | 7 |
| agents_max | 85 |
| llm_calls_mean | 21.7 |
| tokens_mean | 30583 |
| prompt_tokens_mean | 29183 |
| completion_tokens_mean | 1400 |
| seconds_median | 4.25 |
| cost_usd_total | 0.208703 |
| cost_usd_per_ticket | 0.005218 |
| human_decisions | 3 |
| human_decisions_without_ladder | 40 |
| tickets_left_for_people | 3 |
| hosts_left_for_people | 0 |
| resolved_but_not_fixed | 0 |
| llm_errors | 0 |
| autonomy_curve | 90, 90, 80, 80 |
| llm | deepseek |
| seed | 7 |
| hosts | 1000 |
| error_rate | 0.1 |
| parallelism | 32 |
| sim_latency_s | 0 |
| autonomy | first |
| price_in_per_mtok | 0.15 |
| price_out_per_mtok | 0.6 |

## Autonomy curve

Tickets resolved with no human decision, per block of 10 tickets: 90% -> 90% -> 80% -> 80%

## Autonomy ladder

| action | level | streak | promotions | demotions |
| --- | --- | --- | --- | --- |
| drain_host | auto | 0 | 0 | 0 |
| grow_volume | auto | 0 | 0 | 0 |
| reclaim_images | auto | 0 | 0 | 0 |
| reimage_host | approval | 0 | 0 | 0 |
| renew_cert | auto | 0 | 0 | 0 |
| reset_wireguard_peer | auto | 0 | 0 | 0 |
| restart_host_agent | auto | 0 | 0 | 0 |
| restart_service | auto | 0 | 0 | 0 |
| restore_customer_volume | approval | 0 | 0 | 0 |
| resync_state | auto | 0 | 0 | 0 |
| rollback_config | auto | 0 | 0 | 0 |
| set_mtu | auto | 0 | 0 | 0 |
| truncate_deleted_file | auto | 0 | 0 | 0 |
