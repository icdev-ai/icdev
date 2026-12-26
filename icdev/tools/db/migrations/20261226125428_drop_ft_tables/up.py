# CUI // SP-CTI
"""Migration 20261226125428 -- ICDEV[FT]'s tables leave the icdev database (xit-rm-05).

The final R4/P4 step of docs/programmes/icdev-domain-split.md: ICDEV[FT] runs
from its own ``icdev_ft`` database, and what it left in this one goes.

* FATHOMDESK -- 137 legacy ``ad_*`` tables, owner ``ft`` in
  tools/db/schema/tables.yaml, the set tools/db/export_ft_data.py enumerates.
  Measured 2026-12-26 on the reference database: 365 rows, every table's count
  equal in icdev_ft (the P3 "manifest diff == 0").
* FT MIGRATIONS -- 38 ``fin_*``/``kb_*``/``ad_*`` tables that ICDEV[FT]'s own
  migrations created here while it still shared this database, and the
  27 ``schema_migrations`` rows they wrote (args/migration_ledger.yaml
  ``foreign.ft``, removed in the same change). ICDEV[FT]'s runner now migrates
  icdev_ft, so deleting the rows cannot make it re-apply anything here.
  86 of their rows were not in icdev_ft; they were archived under data/backups
  before this ran on the reference database.

Measured before writing it: no table outside this list has a foreign key into
it and no view reads it, so the tables are dropped by name and never with
CASCADE -- an unexpected dependent fails the migration rather than being dropped
with it. Fifteen foreign keys run BETWEEN tables in the list (fin_instruments ->
fin_currencies, ...), so on PostgreSQL they go in ONE ``DROP TABLE`` statement,
which resolves dependencies inside its own list; one statement per table
refused at the first referenced parent (xit-rm-06). SQLite has no multi-table
DROP and keeps the per-table loop.
``kg_*``, ``rag_chunks`` and ``dic_chunk_links`` are created by both parents and
are core: they are not here. Not reversible: the rows live on in icdev_ft, the
archive, and the backup taken before apply.
"""
from __future__ import annotations

_TAG = "[20261226125428_drop_ft_tables]"

FATHOMDESK_TABLES = (
    'ad_alert_delivery_channels', 'ad_alert_rules', 'ad_alerts_log',
    'ad_alpha_decomposition', 'ad_analysis_runs', 'ad_analyst_actions',
    'ad_analyst_ratings', 'ad_analyst_reports', 'ad_breadth_snapshots',
    'ad_buffett_snapshots', 'ad_buyback_announcements', 'ad_cascade_watchlists',
    'ad_challenge_attempts', 'ad_cis_recommendations', 'ad_cluster_states',
    'ad_coach_alerts', 'ad_confluence_config', 'ad_confluence_scores',
    'ad_counterfactual_fills', 'ad_credential_audit', 'ad_cta_scores',
    'ad_daily_briefs', 'ad_debate_records', 'ad_decision_audit',
    'ad_decision_snapshots', 'ad_durable_compounders_cache', 'ad_dynamic_weights',
    'ad_earnings_analysis', 'ad_earnings_calendar', 'ad_earnings_history',
    'ad_economic_events', 'ad_exit_outcomes', 'ad_expert_consensus',
    'ad_expert_opinions', 'ad_expert_recommendations', 'ad_factor_loadings',
    'ad_factor_returns', 'ad_fear_greed_snapshots', 'ad_fill_quality_models',
    'ad_fundamental_metrics', 'ad_graph_cache', 'ad_insider_transactions',
    'ad_kill_switch', 'ad_league_members', 'ad_leagues', 'ad_learned_pillar_weights',
    'ad_macro_context', 'ad_macro_indicators', 'ad_macro_regimes',
    'ad_macro_sector_impact', 'ad_market_snapshot', 'ad_mfa_attempts',
    'ad_monetary_catalyst_states', 'ad_news_catalysts', 'ad_news_clusters',
    'ad_news_impact_traces', 'ad_news_items', 'ad_news_scenario_links',
    'ad_option_auto_trades', 'ad_option_chain_snapshots', 'ad_options_coach_events',
    'ad_oracle_genesis_runs', 'ad_oracle_option_decisions',
    'ad_oracle_option_positions', 'ad_oracle_trade_events', 'ad_order_meta',
    'ad_orders', 'ad_password_reset_tokens', 'ad_perspective_scores',
    'ad_pf_daily_snapshots', 'ad_pma_recommendations', 'ad_portfolio_snapshots',
    'ad_portfolios', 'ad_position_exits', 'ad_position_history', 'ad_positions',
    'ad_pulse_articles', 'ad_quality_scores', 'ad_regime_hmm_models',
    'ad_regime_premiums', 'ad_risk_assessments', 'ad_risk_profiles',
    'ad_sandbox_daily_snapshots', 'ad_sandbox_option_positions', 'ad_sandbox_orders',
    'ad_sandbox_pending_orders', 'ad_sandbox_portfolios', 'ad_sandbox_positions',
    'ad_scenario_impacts', 'ad_scenario_runs', 'ad_scenario_signal_adjustments',
    'ad_share_tokens', 'ad_signal_validation', 'ad_signals', 'ad_strategy_config',
    'ad_strategy_holdings', 'ad_strategy_runs', 'ad_strategy_sector_allocation',
    'ad_strategy_signals', 'ad_stripe_customers', 'ad_stripe_events',
    'ad_stripe_invoices', 'ad_stripe_subscriptions', 'ad_supply_chain_correlations',
    'ad_systemic_radar_alerts', 'ad_systemic_radar_indicators',
    'ad_systemic_radar_snapshots', 'ad_target_allocations', 'ad_tax_lots',
    'ad_tax_realizations', 'ad_tax_wash_sale_flags', 'ad_tenant_invitations',
    'ad_tenant_memberships', 'ad_tenants', 'ad_ticker_performance', 'ad_trade_audit',
    'ad_trade_decisions', 'ad_trading_convergence_events',
    'ad_trading_decision_approvals', 'ad_trading_predictions', 'ad_transaction_costs',
    'ad_trap_events', 'ad_user_achievements', 'ad_user_api_tokens',
    'ad_user_backup_codes', 'ad_user_credentials', 'ad_user_lesson_progress',
    'ad_user_mfa', 'ad_user_profiles', 'ad_user_progression', 'ad_user_quiz_attempts',
    'ad_user_sessions', 'ad_user_vault', 'ad_user_webauthn_credentials', 'ad_users',
    'ad_watchlists', 'ad_xp_events',
)

FT_MIGRATION_TABLES = (
    'ad_auto_trade_decisions', 'ad_auto_trades', 'fin_contracts', 'fin_currencies',
    'fin_decision_uses', 'fin_decisions', 'fin_exit_rules', 'fin_funding_rates',
    'fin_instruments', 'fin_kill_switch_events', 'fin_live_authorizations',
    'fin_margin_models', 'fin_option_contracts', 'fin_paper_sessions', 'fin_positions',
    'fin_reconcile_runs', 'fin_regime_observations', 'fin_roll_rules', 'fin_secrets',
    'fin_sessions', 'fin_strategy_draft_turns', 'fin_strategy_drafts',
    'fin_strategy_ratings', 'fin_system_citations', 'fin_system_transitions',
    'fin_systems', 'fin_tax_lots', 'fin_tax_realizations', 'fin_tax_wash_flags',
    'fin_trade_decisions', 'fin_venues', 'kb_claim_evidence', 'kb_claims',
    'kb_fetch_log', 'kb_paper_versions', 'kb_papers', 'kb_provenance', 'kb_sources',
)

FT_MIGRATION_VERSIONS = (
    '20260821101500', '20260821113715', '20260821114453', '20260821120059',
    '20260821121651', '20260821125007', '20260821131326', '20260821133213',
    '20260821200344', '20260822113854', '20260822120400', '20260822125652',
    '20260822130605', '20260822141135', '20260822142052', '20260822155843',
    '20260822155844', '20260822155845', '20260822235638', '20260822235921',
    '20260823152552', '20260823210703', '20260826000500', '20260828120000',
    '20260828121500', '20260828123000', '20260828140000',
)


def up(conn) -> dict:
    from tools.db.storage import is_pg

    dropped = list(FATHOMDESK_TABLES + FT_MIGRATION_TABLES)
    if is_pg(conn):
        conn.execute("DROP TABLE IF EXISTS " + ", ".join(f'"{t}"' for t in dropped))
    else:
        for table in dropped:
            conn.execute(f'DROP TABLE IF EXISTS "{table}"')
    mark = "%s" if is_pg(conn) else "?"
    marks = ", ".join(mark for _ in FT_MIGRATION_VERSIONS)
    conn.execute(f"DELETE FROM schema_migrations WHERE version IN ({marks})", FT_MIGRATION_VERSIONS)
    conn.commit()
    print(f"{_TAG} dropped {len(dropped)} table(s) if present; "
          f"forgot {len(FT_MIGRATION_VERSIONS)} ICDEV[FT] migration record(s)")
    return {"status": "applied", "dropped": len(dropped)}
