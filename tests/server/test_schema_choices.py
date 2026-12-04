"""Text fields with a known set of values reach the editing forms as choices (drop-downs), from
the registries, so a value the game does not know can no longer be typed by accident."""
from tip.core.registry import MEMORIES, POWERS, SALIENCE, SEATS
from tip.server.schema_choices import ENDPOINT_ADAPTERS, STATION_KINDS, with_choices
from tip.server.ui_api import SCHEMAS


def _schema(kind: str) -> dict:
    return with_choices(SCHEMAS[kind].model_json_schema())


def test_setup_fields_offer_the_registered_values():
    s = _schema("setups")
    d = s["$defs"]
    assert s["properties"]["mode"]["enum"] == ["classic"]
    rules = d["RulesConfig"]["properties"]
    assert rules["power_deck"]["items"]["enum"] == POWERS.names()
    assert rules["salience"]["items"]["enum"] == SALIENCE.names()
    assert rules["wildcard_objectives"]["items"]["enum"] == ["eject_target"]
    # only a small sabotage may be a dead switch's
    assert rules["dead_switch_sabotage"]["enum"] == ["comms", "doors", "lights"]
    seat = d["SeatConfig"]["properties"]
    assert seat["adapter"]["enum"] == SEATS.names()
    assert seat["adapter"]["x-labels"]["human"]
    assert seat["adapter"]["x-labels"]["cli_subprocess"] == "AI through Claude Code"
    assert d["MemoryConfig"]["properties"]["strategy"]["enum"] == MEMORIES.names()
    assert d["PromptConfig"]["properties"]["template"]["enum"] == ["default"]


def test_endpoint_connection_type_is_a_choice_with_plain_names():
    adapter = _schema("endpoints")["properties"]["adapter"]
    assert adapter["enum"] == list(ENDPOINT_ADAPTERS)
    assert adapter["x-labels"]["cli_subprocess"] == "Claude Code on this computer"


def test_summary_writer_picks_a_saved_server_or_self():
    node = _schema("setups")["$defs"]["MemoryConfig"]["properties"]["summarizer"]
    assert node["x-store"] == "endpoints" and node["x-extra"] == ["self"]
    assert "enum" not in node  # any saved server name is fine


def test_map_fields_choose_from_the_map_itself():
    s = _schema("maps")
    assert s["properties"]["spawn_room"]["x-from"] == "rooms"
    assert s["$defs"]["TaskDef"]["properties"]["steps"]["items"]["x-from"] == "stations"
    assert s["$defs"]["StationDef"]["properties"]["kind"]["enum"] == list(STATION_KINDS)


def test_personality_wake_up_reasons_are_choices():
    p = _schema("personalities")["properties"]
    for field in ("salience_add", "salience_remove"):
        assert p[field]["items"]["enum"] == SALIENCE.names()


def test_free_text_fields_stay_free():
    ep = _schema("endpoints")["properties"]
    for field in ("base_url", "model", "api_key_env"):
        assert "enum" not in str(ep[field])
    assert "enum" not in _schema("seat")["properties"]["color"]


def test_the_models_are_not_changed():
    """Only the form schema gains choices; the model still accepts any string (plug-ins)."""
    raw = SCHEMAS["endpoints"].model_json_schema()
    with_choices(raw)
    assert "enum" not in raw["properties"]["adapter"]
