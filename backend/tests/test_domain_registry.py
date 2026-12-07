"""Unit tests for DomainPack contracts, RuleContext, and topological registry."""

from decimal import Decimal
from pathlib import Path
import duckdb
import pytest

from app.domains import (
    ControlTotal,
    CyclicDependencyError,
    DomainPack,
    DomainRegistry,
    DuplicatePackError,
    FieldSpec,
    Finding,
    MigrationDepth,
    MissingDependencyError,
    RegistryError,
    Rule,
    RuleContext,
    Severity,
    SourceSpec,
    TargetTable,
    Tier,
    all_packs,
    clear,
    ordered_packs,
    pack,
    register,
)


def _dummy_pack(name: str, depends_on: tuple[str, ...] = (), targets: tuple[TargetTable, ...] = ()) -> DomainPack:
    return DomainPack(
        name=name,
        display_name=name.title(),
        depends_on=depends_on,
        sources=(),
        targets=targets,
        rules=(),
        control_totals=(),
        signoff_roles=("controller", "admin"),
        depth=MigrationDepth.SNAPSHOT,
        vocab_path=Path(f"{name}/vocab.yaml"),
    )


@pytest.fixture
def isolated_global_registry():
    snapshot = all_packs()
    clear()
    try:
        yield
    finally:
        clear()
        for existing in snapshot:
            register(existing)


def test_registry_register_lookup_and_duplicate():
    reg = DomainRegistry()
    core = _dummy_pack("core")
    assert reg.register(core) is core
    assert reg.all_packs() == [core]
    assert reg.pack("core") is core

    with pytest.raises(KeyError):
        reg.pack("missing")

    with pytest.raises(DuplicatePackError):
        reg.register(_dummy_pack("core"))

    with pytest.raises(RegistryError):
        reg.register(_dummy_pack("   "))


def test_global_registry_helpers(isolated_global_registry):
    core = _dummy_pack("core")
    service = _dummy_pack("service", depends_on=("core",))
    register(service)
    register(core)

    assert [p.name for p in all_packs()] == ["service", "core"]
    assert pack("core") is core
    assert [p.name for p in ordered_packs()] == ["core", "service"]


def test_topological_ordering_multi_level_and_deterministic_ties():
    reg = DomainRegistry()
    # Register out of dependency order
    reg.register(_dummy_pack("deals", depends_on=("core", "inventory")))
    reg.register(_dummy_pack("service", depends_on=("core",)))
    reg.register(_dummy_pack("accounting", depends_on=()))
    reg.register(_dummy_pack("inventory", depends_on=("core",)))
    reg.register(_dummy_pack("core", depends_on=()))

    ordered = [p.name for p in reg.ordered_packs()]
    pos = {name: idx for idx, name in enumerate(ordered)}

    assert pos["core"] < pos["inventory"]
    assert pos["core"] < pos["service"]
    assert pos["core"] < pos["deals"]
    assert pos["inventory"] < pos["deals"]
    # Tie-breaking preserves registration order: accounting registered before core, service before inventory
    assert ordered == ["accounting", "core", "service", "inventory", "deals"]


def test_missing_dependency_raises():
    reg = DomainRegistry()
    reg.register(_dummy_pack("service", depends_on=("core",)))
    with pytest.raises(MissingDependencyError, match="core"):
        reg.ordered_packs()


@pytest.mark.parametrize(
    "edges",
    [
        {"a": ("a",)},
        {"a": ("b",), "b": ("a",)},
        {"a": ("b",), "b": ("c",), "c": ("a",)},
    ],
)
def test_cyclic_dependency_raises(edges):
    reg = DomainRegistry()
    for name, deps in edges.items():
        reg.register(_dummy_pack(name, depends_on=deps))
    with pytest.raises(CyclicDependencyError):
        reg.ordered_packs()


def test_domain_pack_ddl_executes_in_duckdb():
    table = TargetTable(
        name="inventory_units",
        primary_key="stock_number",
        description="Current stock units",
        fields=(
            FieldSpec("stock_number", "VARCHAR", "Stock number", required=True, kind="code"),
            FieldSpec("vin", "VARCHAR", "VIN", required=True, not_null=True, kind="code"),
            FieldSpec(
                "vehicle_cost",
                "DECIMAL(12, 2)",
                "Unit cost",
                is_money=True,
                kind="money",
                default_sql="0.00",
            ),
            FieldSpec("tier", "INT", "Routing tier", kind="int", default_sql="1", projected=False),
        ),
        export_columns=("stock_number", "vin", "vehicle_cost", "tier"),
        has_tier_column=True,
    )
    pack_obj = DomainPack(
        name="inventory",
        display_name="Inventory",
        depends_on=("core",),
        sources=(SourceSpec(raw_table="raw_inventory", target_table="inventory_units", record_key="stock_number"),),
        targets=(table,),
        rules=(),
        control_totals=(ControlTotal(metric="inventory_cost", source_field="vehicle_cost"),),
        signoff_roles=("controller", "admin", "specialist"),
        depth=MigrationDepth.SNAPSHOT,
        vocab_path=Path("vocab.yaml"),
        extra_ddl=("CREATE TABLE IF NOT EXISTS inventory_aux (id VARCHAR PRIMARY KEY);",),
    )

    conn = duckdb.connect(":memory:")
    try:
        conn.execute(pack_obj.ddl())
        conn.execute(
            "INSERT INTO inventory_units (stock_number, vin) VALUES (?, ?)",
            ["STK-1", "1HGCM82633A004352"],
        )
        row = conn.execute(
            "SELECT stock_number, vin, vehicle_cost, tier FROM inventory_units"
        ).fetchone()
        assert row == ("STK-1", "1HGCM82633A004352", Decimal("0.00"), 1)
        assert conn.execute("SELECT COUNT(*) FROM inventory_aux").fetchone()[0] == 0

        with pytest.raises(duckdb.ConstraintException):
            conn.execute(
                "INSERT INTO inventory_units (stock_number, vin) VALUES (?, ?)",
                ["STK-1", "1HGCM82633A004353"],
            )
        with pytest.raises(duckdb.ConstraintException):
            conn.execute(
                "INSERT INTO inventory_units (stock_number, vin) VALUES (?, ?)",
                ["STK-2", None],
            )
    finally:
        conn.close()

    assert table.projected_field_names() == ("stock_number", "vin", "vehicle_cost")
    assert set(table.field_map()) == {"stock_number", "vin", "vehicle_cost", "tier"}
    assert table.fields[2].to_star_dict()["is_money"] is True


def test_finding_rule_protocol_and_yaml_context(tmp_path):
    vocab_file = tmp_path / "vocab.yaml"
    vocab_file.write_text("id_headers:\n  - STK_NO\n", encoding="utf-8")
    statuses_file = tmp_path / "statuses.yaml"
    statuses_file.write_text("statuses:\n  INRC: IN_RECON\n", encoding="utf-8")
    empty_file = tmp_path / "empty.yaml"
    empty_file.write_text("", encoding="utf-8")
    bad_file = tmp_path / "bad.yaml"
    bad_file.write_text("- item1\n- item2\n", encoding="utf-8")

    pack_obj = DomainPack(
        name="inventory",
        display_name="Inventory",
        depends_on=(),
        sources=(),
        targets=(),
        rules=(),
        control_totals=(),
        signoff_roles=("controller",),
        depth=MigrationDepth.SNAPSHOT,
        vocab_path=vocab_file,
        config_paths=(("statuses", statuses_file),),
    )

    assert pack_obj.load_vocab() == {"id_headers": ["STK_NO"]}
    configs = pack_obj.load_configs()
    assert configs == {"statuses": {"statuses": {"INRC": "IN_RECON"}}}
    assert RuleContext.load_yaml(empty_file) == {}
    with pytest.raises(ValueError):
        RuleContext.load_yaml(bad_file)

    ctx = RuleContext(migration_id="mig-1", settings=None, pack_configs={"inventory": configs})
    assert ctx.get_config("inventory", "statuses") == {"statuses": {"INRC": "IN_RECON"}}
    assert ctx.get_config("missing", "key", "fallback") == "fallback"

    class SampleRule:
        rule_id = "INV_001"
        domain = "inventory"
        requires = ("inventory_units",)

        def run(self, conn, migration_id: str, ctx: RuleContext) -> list[Finding]:
            return [
                Finding(
                    rule_id=self.rule_id,
                    domain=self.domain,
                    tier=Tier.BLOCKED,
                    severity=Severity.CRITICAL,
                    touches_money=False,
                    entity_table="inventory_units",
                    record_ref="STK-1",
                    message="Duplicate stock number",
                )
            ]

    rule = SampleRule()
    assert isinstance(rule, Rule)
    finding = rule.run(None, "mig-1", ctx)[0]
    assert finding.delta_amount == Decimal("0.00")
    assert finding.related_domains == ()
    payload = finding.to_dict("mig-1")
    assert payload["migration_id"] == "mig-1"
    assert payload["tier"] == 3
    assert payload["severity"] == "CRITICAL"
    assert payload["domain"] == "inventory"
    assert payload["related_domains"] == []
