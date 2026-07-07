"""FR-C7 feedback loop — manual corrections → exemplars + candidate Tier-1 rules.

A single read-only query surface (:mod:`.miner`) over ``classifications WHERE
tier='manual'``. It never mutates the catalog or any config file: mined exemplars
feed the ``llm/prompt`` exemplar slot (hashing into ``prompt_version``), and mined
candidate rules are PROPOSALS a human approves into ``categories.toml`` — never
auto-promoted (§8.6.1).
"""
