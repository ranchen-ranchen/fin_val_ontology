from __future__ import annotations

import yaml

from finval.research.documents import DocumentStore
from finval.research.memory import SovereignMemory
from finval.research.roles import load_roles
from finval.research.seed import build_seed_cmbs, load_seed, seed_cmbs

COMPANY = "002594"


def test_real_seed_loads_and_builds_cmbs():
    data = load_seed(company=COMPANY)
    assert len(data["cmbs"]) == 19
    keys = [item["key"] for item in data["cmbs"]]
    assert len(keys) == len(set(keys))
    cmbs = build_seed_cmbs(data)
    assert len(cmbs) == 19
    object_ids = [cmb["object_id"] for cmb in cmbs]
    assert len(object_ids) == len(set(object_ids))
    assert {cmb["producer_role_id"] for cmb in cmbs} == {
        "role:financial-conservative:v1",
        "role:strategic-expansionist:v1",
        "role:governance-skeptic:v1",
        "role:macro-cycle-analyst:v1",
    }
    with_driver = [
        cmb for cmb in cmbs if cmb["claim"].get("driver_key")
    ]
    assert with_driver
    vertical = next(
        cmb for cmb in cmbs if cmb["topic"] == "vertical integration"
    )
    assert vertical["claim"]["corroboration_required"] is True
    assert len(vertical["evidence_sources"]) == 4
    assert {row["source_id"] for row in vertical["evidence_sources"]} == {
        "filing:fy2025_annual",
        "doc:people-daily-vertical",
        "doc:jjckb-tech",
        "doc:fortunechina-byd",
    }
    rnd = next(cmb for cmb in cmbs if cmb["topic"] == "r&d investment")
    assert rnd["claim"]["corroboration_required"] is True
    assert {row["source_id"] for row in rnd["evidence_sources"]} == {
        "filing:fy2025_annual",
        "doc:jjckb-tech",
    }
    electronics = next(
        cmb for cmb in cmbs if cmb["topic"] == "early electronics vertical integration"
    )
    assert electronics["claim"]["corroboration_required"] is True
    assert {row["source_id"] for row in electronics["evidence_sources"]} == {
        "doc:prospectus-2011-a",
        "doc:jingjiribao-wang",
    }
    auto_entry = next(
        cmb for cmb in cmbs if cmb["topic"] == "early automobile entry"
    )
    assert len(auto_entry["evidence_sources"]) == 1
    assert auto_entry["evidence_sources"][0]["source_id"] == (
        "doc:prospectus-2011-a"
    )
    f3dm = next(cmb for cmb in cmbs if cmb["topic"] == "early hybrid launch")
    assert len(f3dm["evidence_sources"]) == 1
    assert f3dm["evidence_sources"][0]["source_id"] == "doc:prospectus-2011-a"
    blade = next(cmb for cmb in cmbs if cmb["topic"] == "blade battery launch")
    assert blade["claim"]["corroboration_required"] is True
    assert {row["source_id"] for row in blade["evidence_sources"]} == {
        "doc:fy2020-annual",
        "doc:people-daily-blade-2020",
    }
    dmi = next(cmb for cmb in cmbs if cmb["topic"] == "DM-i launch")
    assert dmi["claim"]["corroboration_required"] is True
    assert {row["source_id"] for row in dmi["evidence_sources"]} == {
        "doc:fy2021-annual",
        "doc:cnr-dmi-2021",
    }
    macro = [
        cmb for cmb in cmbs if cmb["producer_role_id"] == "role:macro-cycle-analyst:v1"
    ]
    assert len(macro) == 4
    price_war = next(cmb for cmb in macro if cmb["topic"] == "industry price war")
    assert price_war["claim"]["corroboration_required"] is True
    assert {row["source_id"] for row in price_war["evidence_sources"]} == {
        "filing:fy2025_annual",
        "doc:fortunechina-byd",
    }
    overseas = next(cmb for cmb in macro if cmb["topic"] == "overseas cycle hedge")
    assert overseas["claim"]["corroboration_required"] is True
    assert {row["source_id"] for row in overseas["evidence_sources"]} == {
        "filing:fy2025_annual",
        "doc:jjckb-tech",
    }


def test_seed_records_into_memory(tmp_path):
    store = DocumentStore(COMPANY, root=tmp_path)
    source = tmp_path / "src" / "seed.txt"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(
        "Vertical integration lowers battery cost.", encoding="utf-8"
    )
    store.add_path(
        source,
        doc_id="seed-doc",
        source_type="interview",
        independence_class="company_primary",
    )
    seed_path = tmp_path / "seed.yaml"
    seed_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "company": COMPANY,
                "known_at": "2026-12-10T00:00:00Z",
                "valid_from": "2011-01-01",
                "cmbs": [
                    {
                        "key": "seed-one",
                        "role": "financial_conservative",
                        "topic": "vertical integration",
                        "claim_type": "strategic",
                        "claim": "vertical integration lowers battery cost",
                        "driver_key": "driver_auto_gross_margin",
                        "source_id": "doc:seed-doc",
                        "locator": {"paragraph": 1},
                        "quote": "Vertical integration lowers battery cost.",
                        "confidence": "medium",
                        "confidence_basis": "seed test",
                        "counterfactual_conditions": [
                            {
                                "metric": "gross_margin",
                                "threshold": 15,
                                "window": "4Q",
                            }
                        ],
                        "importance_score": 0.7,
                    }
                ],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    data = load_seed(seed_path)
    memory = SovereignMemory(
        COMPANY,
        root=tmp_path,
        roles=load_roles(COMPANY),
        source_registry=store.to_source_registry(),
    )
    results = seed_cmbs(memory, data)
    assert results[0]["status"] == "recorded"
    assert len(memory.current_cmbs()) == 1
