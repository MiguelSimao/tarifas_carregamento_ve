import json
import os

import yaml

from tariffs.compile import main as compile_main


def _write_synthetic_data_dir(tmp_path):
    """Create a self-contained synthetic tariff dataset for compilation tests."""
    data_dir = tmp_path / "synthetic_data"
    fees_dir = data_dir / "byoe_fees"
    emsps_dir = data_dir / "byoe_emsps"
    fees_dir.mkdir(parents=True)
    emsps_dir.mkdir(parents=True)

    (fees_dir / "time_restrictions.yaml").write_text(
        yaml.dump(
            {
                "time_restrictions": [
                    {
                        "country_code": region,
                        "start_date": "2026-01-01",
                        "schedules": [
                            {
                                "cycle": "diario",
                                "schedule": "2H",
                                "periods": {
                                    "vazio": [
                                        {
                                            "start_time": "22:00",
                                            "end_time": "08:00",
                                            "days_of_week": [1, 2, 3, 4, 5, 6, 7],
                                        }
                                    ],
                                    "fora_vazio": [
                                        {
                                            "start_time": "08:00",
                                            "end_time": "22:00",
                                            "days_of_week": [1, 2, 3, 4, 5, 6, 7],
                                        }
                                    ],
                                },
                            }
                        ],
                    }
                    for region in ("PT", "PT::RAA", "PT::RAM")
                ]
            }
        ),
        encoding="utf-8",
    )

    (fees_dir / "regulated_fees.yaml").write_text(
        yaml.dump(
            {
                "regulated_fees": [
                    {
                        "country_code": "PT",
                        "start_date": "2026-01-01",
                        "tar_variants": [
                            {
                                "voltage_level": "BT",
                                "schedule": "2H",
                                "rates": [
                                    {"period": "cheias", "rate": 0.1192},
                                    {"period": "vazio", "rate": 0.0266},
                                ],
                            },
                            {
                                "voltage_level": "MT",
                                "schedule": "2H",
                                "rates": [
                                    {"period": "cheias", "rate": 0.0812},
                                    {"period": "vazio", "rate": 0.0157},
                                ],
                            },
                        ],
                        "iec": 0.0010,
                        "egme_connection": 0.1088,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    (fees_dir / "vat_rates.yaml").write_text(
        yaml.dump(
            {
                "vat_rates": [
                    {"country_code": "PT", "start_date": "2026-01-01", "rate": 0.23},
                    {
                        "country_code": "PT::RAA",
                        "start_date": "2026-01-01",
                        "rate": 0.16,
                    },
                    {
                        "country_code": "PT::RAM",
                        "start_date": "2026-01-01",
                        "rate": 0.22,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    (emsps_dir / "byoe_provider.yaml").write_text(
        yaml.dump(
            {
                "providers": [
                    {
                        "name": "SyntheticBYOE",
                        "app_id": {"android": "com.synthetic.byoe"},
                        "source": {"last_checked": "2026-11-26"},
                        "plans": [
                            {
                                "name": "CEME 2H",
                                "country_code": "PT",
                                "regions": ["PT", "PT::RAA", "PT::RAM"],
                                "byoe": {
                                    "schedule": "2H",
                                    "cycle": "diario",
                                    "vazio": 0.12,
                                    "fora_vazio": 0.18,
                                },
                                "networks": [{"network_id": "MOBIE"}],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    (data_dir / "standard_provider.yaml").write_text(
        yaml.dump(
            {
                "providers": [
                    {
                        "name": "SyntheticCPO",
                        "source": {"last_checked": "2026-11-26"},
                        "plans": [
                            {
                                "name": "Base",
                                "country_code": "PT",
                                "networks": [
                                    {
                                        "network_id": "NET1",
                                        "tariffs": [{"type": "DC", "price": 0.45}],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    return str(data_dir)


def test_compilation_output(tmp_path):
    """Test compiling YAML files into a master JSON output including BYOE & regulated fees."""
    data_dir = _write_synthetic_data_dir(tmp_path)
    output_file = str(tmp_path / "_master.json")

    # Simulate command line arguments
    import sys

    orig_argv = sys.argv
    try:
        sys.argv = [
            "tariffs-compile",
            "-i",
            data_dir,
            "-o",
            output_file,
            "--no-legacy-csv",
            "--no-check-urls",
        ]
        compile_main()
    finally:
        sys.argv = orig_argv

    assert os.path.exists(output_file)
    with open(output_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert data["schema_version"] == "2.0"
    assert "providers" in data
    assert len(data["providers"]) > 0
    assert "regulated_fees" in data
    assert len(data["regulated_fees"]) == 1
    assert data["regulated_fees"][0]["country_code"] == "PT"
    assert "vat" not in data["regulated_fees"][0]
    assert "vat_rates" in data
    vat_by_country = {vr["country_code"]: vr["rate"] for vr in data["vat_rates"]}
    assert vat_by_country == {"PT": 0.23, "PT::RAA": 0.16, "PT::RAM": 0.22}

    # Verify at least one BYOE plan exists and has generated tariffs with voltage levels & time restrictions
    byoe_plans = [
        plan
        for p in data["providers"]
        for plan in p["plans"]
        if plan.get("byoe") is not None
    ]
    assert len(byoe_plans) > 0, "No BYOE plan found in compilation output"
    assert {pl["country_code"]: pl["vat"] for pl in byoe_plans} == {
        "PT": 0.23,
        "PT::RAA": 0.16,
        "PT::RAM": 0.22,
    }
    first_byoe_tariffs = byoe_plans[0]["networks"][0]["tariffs"]
    assert len(first_byoe_tariffs) > 0
    assert any(t.get("mobie_voltage_level") in ("BT", "MT") for t in first_byoe_tariffs)
    assert any("time_restrictions" in t for t in first_byoe_tariffs)
    tariffs_with_restrs = [t for t in first_byoe_tariffs if "time_restrictions" in t]
    assert all(
        all(
            r.get("name") in ("vazio", "fora_vazio", "cheias", "ponta")
            for r in t["time_restrictions"]
        )
        for t in tariffs_with_restrs
    )
    assert not any("tou_period" in t for t in first_byoe_tariffs)

    # Verify app_id and auto-filled app_url are included in compilation output
    providers_with_app_id = [p for p in data["providers"] if p.get("app_id")]
    assert len(providers_with_app_id) > 0
    assert any(p.get("app_id", {}).get("android") for p in providers_with_app_id)
    assert any(p.get("app_url", {}).get("android") for p in providers_with_app_id)


def test_provider_merging_and_conflict_detection(tmp_path):
    """Test merging plans for the same provider across files and conflict detection."""
    import sys

    import pytest

    dir_path = tmp_path / "yaml_dir"
    dir_path.mkdir()

    file1 = dir_path / "provider1.yaml"
    file1.write_text(
        yaml.dump(
            {
                "providers": [
                    {
                        "name": "SharedProvider",
                        "url": "https://example.com",
                        "app_id": {"android": "com.shared.app"},
                        "plans": [
                            {
                                "name": "PlanA",
                                "byoe": False,
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.3}]}
                                ],
                            }
                        ],
                    }
                ]
            }
        )
    )

    file2 = dir_path / "provider2.yaml"
    file2.write_text(
        yaml.dump(
            {
                "providers": [
                    {
                        "name": "SharedProvider",
                        "url": "https://example.com",
                        "plans": [
                            {
                                "name": "PlanB",
                                "byoe": {
                                    "cycle": "diario",
                                    "includes_tar": False,
                                },
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.2}]}
                                ],
                            }
                        ],
                    }
                ]
            }
        )
    )

    output_file = str(tmp_path / "merged_master.json")
    orig_argv = sys.argv
    try:
        sys.argv = [
            "tariffs-compile",
            "-i",
            str(dir_path),
            "-o",
            output_file,
            "--no-legacy-csv",
            "--no-check-urls",
        ]
        compile_main()
    finally:
        sys.argv = orig_argv

    with open(output_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert len(data["providers"]) == 1
    shared = data["providers"][0]
    assert shared["name"] == "SharedProvider"
    assert len(shared["plans"]) == 2
    plan_names = [p["name"] for p in shared["plans"]]
    assert "PlanA" in plan_names
    assert "PlanB" in plan_names
    assert shared.get("app_id") == {"android": "com.shared.app"}
    assert shared.get("app_url") == {
        "android": "https://play.google.com/store/apps/details?id=com.shared.app"
    }

    # Now test conflict in provider metadata url
    file3 = dir_path / "provider3.yaml"
    file3.write_text(
        yaml.dump(
            {
                "providers": [
                    {
                        "name": "SharedProvider",
                        "url": "https://conflicting-url.com",
                        "plans": [
                            {
                                "name": "PlanC",
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.4}]}
                                ],
                            }
                        ],
                    }
                ]
            }
        )
    )

    try:
        sys.argv = [
            "tariffs-compile",
            "-i",
            str(dir_path),
            "-o",
            output_file,
            "--no-legacy-csv",
            "--no-check-urls",
        ]
        with pytest.raises(SystemExit):
            compile_main()
    finally:
        sys.argv = orig_argv


def test_compiler_driven_multi_region_expansion():
    """Verify that multi-region BYOE plans expand into distinct regional plans with appropriate TAR and time restrictions."""
    with open("data/tariffs_main.json", "r", encoding="utf-8") as f:
        master = json.load(f)

    acp_provider = next(p for p in master["providers"] if p["name"] == "ACP Electric")
    ceme_base_plans = [
        pl for pl in acp_provider["plans"] if pl["name"] == "CEME Plano Base"
    ]

    # Verify 3 distinct plans generated: PT, PT::RAA, PT::RAM
    regional_codes = {pl["country_code"] for pl in ceme_base_plans}
    assert regional_codes == {"PT", "PT::RAA", "PT::RAM"}

    # Verify Continental plan has PT TAR rates, 22:00-08:00 Vazio, and 23% VAT
    pt_plan = next(pl for pl in ceme_base_plans if pl["country_code"] == "PT")
    assert pt_plan.get("vat") == 0.23
    assert pt_plan.get("includes_vat") is False
    pt_vazio_tar = next(
        t
        for t in pt_plan["networks"][0]["tariffs"]
        if t.get("mobie_fee_type") == "TAR" and t.get("price") == 0.0266
    )
    assert pt_vazio_tar["time_restrictions"][0]["start_time"] == "22:00"
    assert pt_vazio_tar["time_restrictions"][0]["end_time"] == "08:00"

    # Verify Madeira plan has mainland PT TAR rates, 23:00-09:00 Vazio, and 22% VAT
    ram_plan = next(pl for pl in ceme_base_plans if pl["country_code"] == "PT::RAM")
    assert ram_plan.get("vat") == 0.22
    assert ram_plan.get("includes_vat") is False
    ram_vazio_tar = next(
        t
        for t in ram_plan["networks"][0]["tariffs"]
        if t.get("mobie_fee_type") == "TAR" and t.get("price") == 0.0266
    )
    assert ram_vazio_tar["time_restrictions"][0]["start_time"] == "23:00"
    assert ram_vazio_tar["time_restrictions"][0]["end_time"] == "09:00"

    # Verify Azores plan has mainland PT TAR rates, 22:00-08:00 Vazio, and 16% VAT
    raa_plan = next(pl for pl in ceme_base_plans if pl["country_code"] == "PT::RAA")
    assert raa_plan.get("vat") == 0.16
    assert raa_plan.get("includes_vat") is False
    raa_vazio_tar = next(
        t
        for t in raa_plan["networks"][0]["tariffs"]
        if t.get("mobie_fee_type") == "TAR" and t.get("price") == 0.0266
    )
    assert raa_vazio_tar["time_restrictions"][0]["start_time"] == "22:00"
    assert raa_vazio_tar["time_restrictions"][0]["end_time"] == "08:00"


def test_compilation_excludes_unpublished_plans(tmp_path):
    """Verify that plans with publish: false are excluded from compilation."""
    import sys

    dir_path = tmp_path / "test_publish_plans"
    dir_path.mkdir()

    file1 = dir_path / "provider.yaml"
    file1.write_text(
        yaml.dump(
            {
                "providers": [
                    {
                        "name": "PublishTestProvider",
                        "plans": [
                            {
                                "name": "PlanPublishedExplicit",
                                "publish": True,
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.25}]}
                                ],
                            },
                            {
                                "name": "PlanPublishedDefault",
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.30}]}
                                ],
                            },
                            {
                                "name": "PlanDraft",
                                "publish": False,
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.99}]}
                                ],
                            },
                        ],
                    }
                ]
            }
        )
    )

    output_file = str(tmp_path / "output.json")
    orig_argv = sys.argv
    try:
        sys.argv = [
            "tariffs-compile",
            "-i",
            str(dir_path),
            "-o",
            output_file,
            "--no-legacy-csv",
            "--no-check-urls",
        ]
        compile_main()
    finally:
        sys.argv = orig_argv

    with open(output_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert len(data["providers"]) == 1
    provider = data["providers"][0]
    plan_names = [p["name"] for p in provider["plans"]]
    assert "PlanPublishedExplicit" in plan_names
    assert "PlanPublishedDefault" in plan_names
    assert "PlanDraft" not in plan_names


def test_compilation_excludes_unpublished_provider_and_empty_plans(tmp_path):
    """Verify that providers with publish: false or with all unpublished plans are excluded."""
    import sys

    dir_path = tmp_path / "test_publish_providers"
    dir_path.mkdir()

    file1 = dir_path / "providers.yaml"
    file1.write_text(
        yaml.dump(
            {
                "providers": [
                    {
                        "name": "ActiveProvider",
                        "publish": True,
                        "plans": [
                            {
                                "name": "ActivePlan",
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.20}]}
                                ],
                            }
                        ],
                    },
                    {
                        "name": "DisabledProvider",
                        "publish": False,
                        "plans": [
                            {
                                "name": "SomePlan",
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.30}]}
                                ],
                            }
                        ],
                    },
                    {
                        "name": "ProviderWithOnlyDraftPlans",
                        "publish": True,
                        "plans": [
                            {
                                "name": "DraftPlanOnly",
                                "publish": False,
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.40}]}
                                ],
                            }
                        ],
                    },
                ]
            }
        )
    )

    output_file = str(tmp_path / "output.json")
    orig_argv = sys.argv
    try:
        sys.argv = [
            "tariffs-compile",
            "-i",
            str(dir_path),
            "-o",
            output_file,
            "--no-legacy-csv",
            "--no-check-urls",
        ]
        compile_main()
    finally:
        sys.argv = orig_argv

    with open(output_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    prov_names = [p["name"] for p in data["providers"]]
    assert "ActiveProvider" in prov_names
    assert "DisabledProvider" not in prov_names
    assert "ProviderWithOnlyDraftPlans" not in prov_names


def test_compile_source_only_exports_dates(tmp_path):
    """Compiled JSON should only export last_updated and last_checked from source."""
    import sys

    dir_path = tmp_path / "data"
    dir_path.mkdir()

    (dir_path / "providers.yaml").write_text(
        yaml.dump(
            {
                "providers": [
                    {
                        "name": "WithAllSourceFields",
                        "source": {
                            "urls": ["https://example.com/tariffs"],
                            "last_checked": "2026-11-26",
                            "last_updated": "2026-11-20",
                            "notes": "Internal scraping note",
                        },
                        "plans": [
                            {
                                "name": "PlanA",
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.30}]}
                                ],
                            }
                        ],
                    },
                    {
                        "name": "WithOnlyUrlsAndNotes",
                        "source": {
                            "urls": ["https://example.com/other"],
                            "notes": "No dates here",
                        },
                        "plans": [
                            {
                                "name": "PlanB",
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.35}]}
                                ],
                            }
                        ],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    output_file = str(tmp_path / "output.json")
    orig_argv = sys.argv
    try:
        sys.argv = [
            "tariffs-compile",
            "-i",
            str(dir_path),
            "-o",
            output_file,
            "--no-legacy-csv",
            "--no-check-urls",
        ]
        compile_main()
    finally:
        sys.argv = orig_argv

    with open(output_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    by_name = {p["name"]: p for p in data["providers"]}
    assert by_name["WithAllSourceFields"]["source"] == {
        "last_checked": "2026-11-26",
        "last_updated": "2026-11-20",
    }
    assert "source" not in by_name["WithOnlyUrlsAndNotes"]


def test_byoe_explicit_avg_power_tiered_tariffs_include_regulated_fees(tmp_path):
    """BYOE plans with explicit avg_power tiered tariffs must still expand regulated fees, VAT, and tou_period."""
    import sys

    data_dir = _write_synthetic_data_dir(tmp_path)
    emsps_dir = os.path.join(data_dir, "byoe_emsps")
    with open(os.path.join(emsps_dir, "explicit_byoe.yaml"), "w", encoding="utf-8") as f:
        yaml.dump(
            {
                "providers": [
                    {
                        "name": "ExplicitTieredBYOE",
                        "source": {"last_checked": "2026-12-22"},
                        "plans": [
                            {
                                "name": "CEME (min)",
                                "country_code": "PT",
                                "regions": ["PT", "PT::RAA"],
                                "start_date": "2026-12-21",
                                "includes_vat": False,
                                "byoe": {
                                    "schedule": "2H",
                                    "cycle": "diario",
                                    "includes_vat": False,
                                    "includes_egme": False,
                                    "includes_iec": False,
                                    "includes_tar": False,
                                },
                                "networks": [
                                    {
                                        "network_id": "MOBIE",
                                        "tariffs": [
                                            {
                                                "unit": "time",
                                                "mobie_fee_type": "CEME",
                                                "tou_period": "vazio",
                                                "tiers": [
                                                    {"max_power_avg": 5.55, "price": 0.0092},
                                                    {"min_power_avg": 5.55, "price": 0.0175},
                                                ],
                                            },
                                            {
                                                "unit": "time",
                                                "mobie_fee_type": "CEME",
                                                "tou_period": "fora_vazio",
                                                "tiers": [
                                                    {"max_power_avg": 5.55, "price": 0.0086},
                                                    {"min_power_avg": 5.55, "price": 0.0163},
                                                ],
                                            },
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
            f,
        )

    output_file = str(tmp_path / "explicit_master.json")
    orig_argv = sys.argv
    try:
        sys.argv = [
            "tariffs-compile",
            "-i",
            data_dir,
            "-o",
            output_file,
            "--no-legacy-csv",
            "--no-check-urls",
        ]
        compile_main()
    finally:
        sys.argv = orig_argv

    with open(output_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    prov = next(p for p in data["providers"] if p["name"] == "ExplicitTieredBYOE")
    assert {pl["country_code"]: pl["vat"] for pl in prov["plans"]} == {
        "PT": 0.23,
        "PT::RAA": 0.16,
    }

    pt_plan = next(pl for pl in prov["plans"] if pl["country_code"] == "PT")
    tariffs = pt_plan["networks"][0]["tariffs"]
    fee_types = {t.get("mobie_fee_type") for t in tariffs}
    assert fee_types == {"EGME", "IEC", "CEME", "TAR"}

    ceme_tariffs = [t for t in tariffs if t.get("mobie_fee_type") == "CEME"]
    assert len(ceme_tariffs) == 2
    for t in ceme_tariffs:
        assert t["unit"] == "time"
        assert "tou_period" not in t
        assert "time_restrictions" in t
        assert len(t["tiers"]) == 2
        assert "max_power_avg" in t["tiers"][0]
        assert "min_power_avg" in t["tiers"][1]

    tar_tariffs = [t for t in tariffs if t.get("mobie_fee_type") == "TAR"]
    assert len(tar_tariffs) == 4  # BT/MT x vazio/fora_vazio
    assert {t["mobie_voltage_level"] for t in tar_tariffs} == {"BT", "MT"}

    egme_tariffs = [t for t in tariffs if t.get("mobie_fee_type") == "EGME"]
    assert len(egme_tariffs) == 1
    assert egme_tariffs[0]["unit"] == "flat"
    assert egme_tariffs[0]["price"] == 0.1088

    iec_tariffs = [t for t in tariffs if t.get("mobie_fee_type") == "IEC"]
    assert len(iec_tariffs) == 1
    assert iec_tariffs[0]["unit"] == "energy"
    assert iec_tariffs[0]["price"] == 0.001


def test_compile_warns_on_broken_urls_and_continues(tmp_path, monkeypatch, capsys):
    """URL checks should warn on broken/inaccessible URLs and fall back from HEAD 405 to GET without aborting."""
    import io
    import sys
    import urllib.error
    import urllib.request

    dir_path = tmp_path / "url_check_data"
    dir_path.mkdir()

    (dir_path / "provider.yaml").write_text(
        yaml.dump(
            {
                "providers": [
                    {
                        "name": "UrlTestProvider",
                        "url": "https://ok.example.test",
                        "source": {
                            "urls": [
                                "https://head-blocked.example.test/tariffs",
                                "https://broken.example.test/404",
                                "https://waf-blocked.example.test/",
                            ],
                            "last_checked": "2026-12-25",
                        },
                        "plans": [
                            {
                                "name": "Base",
                                "networks": [
                                    {"network_id": "NET1", "tariffs": [{"price": 0.30}]}
                                ],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    class _FakeResp(io.BytesIO):
        status = 200

        def getcode(self):
            return 200

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            self.close()

    def _fake_urlopen(req, timeout=10, context=None):
        url = req.full_url
        if url == "https://ok.example.test":
            return _FakeResp()
        if url == "https://head-blocked.example.test/tariffs":
            if req.get_method() == "HEAD":
                raise urllib.error.HTTPError(
                    url, 405, "Method Not Allowed", {}, None
                )
            return _FakeResp()
        if url == "https://broken.example.test/404":
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        if url == "https://waf-blocked.example.test/":
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
        raise urllib.error.URLError("unexpected url")

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)

    output_file = str(tmp_path / "url_check_out.json")
    orig_argv = sys.argv
    try:
        sys.argv = [
            "tariffs-compile",
            "-i",
            str(dir_path),
            "-o",
            output_file,
            "--no-legacy-csv",
        ]
        compile_main()
    finally:
        sys.argv = orig_argv

    # Compilation succeeded and wrote output despite the 404
    assert os.path.exists(output_file)
    captured = capsys.readouterr().out
    assert "[WARN] Broken/inaccessible URL for 'UrlTestProvider' (source.urls[1])" in captured
    assert "https://broken.example.test/404" in captured
    assert "HTTP 404 Not Found" in captured
    assert "[SKIP] Could not verify URL for 'UrlTestProvider' (source.urls[2])" in captured
    assert "https://waf-blocked.example.test/" in captured
    assert "https://ok.example.test" not in captured
    assert "https://head-blocked.example.test/tariffs" not in captured
    assert "1 warning(s), 1 blocked/unverified" in captured
    assert "Continuing compilation." in captured

