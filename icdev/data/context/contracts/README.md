# Vendored contracts

`icdev.migration_bom.v1.schema.json` is VENDORED from ICDEV[TBM] (`contracts/icdev.migration_bom.v1.schema.json`,
generated there from `icdev_tbm/migration/contract.py`). Do not edit it here: copy the new file from TBM when the
contract changes, and keep the packaged twin `icdev/data/context/contracts/` byte-identical
(`tests/test_migration_money.py` checks the `$id`, the strategies and the twin).

`tools/migration_canvas/migration_bom.py` validates every BOM it exports against it.

`icdev.value_case.v1.schema.json` is VENDORED from ICDEV[TBM] the same way (`contracts/icdev.value_case.v1.schema.json`,
generated from `ValueCase` in `icdev_tbm/migration/contract.py`). `tools/modernization/value_case.py` validates every
AI-Ify / Process-Ify value case it exports against it; ICDEV[TBM]'s `icdev_tbm.value_estimate/1` answers come back
through `tools/modernization/tbm_value.py` (`ICDEV_TBM_VALUE_ESTIMATES`). `tests/test_tbm_value_case.py` checks the
`$id` and the twin.
