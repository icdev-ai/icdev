# Vendored contracts

`icdev.migration_bom.v1.schema.json` is VENDORED from ICDEV[TBM] (`contracts/icdev.migration_bom.v1.schema.json`,
generated there from `icdev_tbm/migration/contract.py`). Do not edit it here: copy the new file from TBM when the
contract changes, and keep the packaged twin `icdev/data/context/contracts/` byte-identical
(`tests/test_migration_money.py` checks the `$id`, the strategies and the twin).

`tools/migration_canvas/migration_bom.py` validates every BOM it exports against it.
