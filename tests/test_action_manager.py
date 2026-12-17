import pytest
from unittest.mock import MagicMock, patch

from sv_mcp.formatters.action import format_actions
from sv_mcp.models.result import BaseResult
from sv_mcp.models.vs.web_action import WebAction
from sv_mcp.tools.vs.action_manager import ActionManager

pytestmark = pytest.mark.asyncio

CONDITIONS = [{"matcher": {"key": "${request.query.id}", "matcherName": "equals", "matchingValue": "42"}}]
STATE_UPDATE = {
    "model": "orders",
    "filters": [],
    "parameters": [{"key": "id", "value": "${jsonPath request.body '$.id'}"}],
    "objectAction": "STORE_OBJECT",
}
WEB_ACTION = {"urlValue": "https://hooks.example.com/notify", "urlMethod": "POST", "bodyContent": None}


@pytest.fixture
def manager():
    return ActionManager(token=MagicMock(), ctx=MagicMock())


async def test_read_builds_action_endpoint(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.read(workspace_id=1, transaction_id=2, action_id=3)
    assert mock_req.call_args.args[1] == "GET"
    assert mock_req.call_args.args[2] == "/workspaces/1/transactions/2/actions/3"
    assert mock_req.call_args.kwargs["result_formatter"] is format_actions


async def test_list_builds_actions_endpoint(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.list(workspace_id=1, transaction_id=2)
    assert mock_req.call_args.args[1] == "GET"
    assert mock_req.call_args.args[2] == "/workspaces/1/transactions/2/actions"
    assert mock_req.call_args.kwargs["result_formatter"] is format_actions


async def test_list_omits_sort_when_not_provided(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.list(workspace_id=1, transaction_id=2)
    params = mock_req.call_args.kwargs.get("params") or {}
    assert "sort" not in params


async def test_list_passes_sort_when_provided(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.list(workspace_id=1, transaction_id=2, sort="name")
    assert mock_req.call_args.kwargs["params"]["sort"] == "name"


async def test_create_http_call_omits_conditions_when_not_provided(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.create_http_call("call", 1, 2, WEB_ACTION)
    assert "conditions" not in mock_req.call_args.kwargs["json"]


async def test_create_http_call_passes_conditions_when_provided(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.create_http_call("call", 1, 2, WEB_ACTION, conditions=CONDITIONS)
    assert mock_req.call_args.kwargs["json"]["conditions"] == CONDITIONS


async def test_create_web_hook_omits_conditions_when_not_provided(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.create_web_hook("hook", 1, 2, WEB_ACTION)
    assert "conditions" not in mock_req.call_args.kwargs["json"]


async def test_create_web_hook_passes_conditions_when_provided(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.create_web_hook("hook", 1, 2, WEB_ACTION, conditions=CONDITIONS)
    assert mock_req.call_args.kwargs["json"]["conditions"] == CONDITIONS


async def test_create_state_update_builds_request(manager):
    definition = {**STATE_UPDATE, "unknownKey": {"n": 1}}
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.create_state_update("store order", 1, 2, definition)
    assert mock_req.call_args.args[1] == "POST"
    assert mock_req.call_args.args[2] == "/workspaces/1/transactions/2/actions"
    assert mock_req.call_args.kwargs["result_formatter"] is format_actions
    assert mock_req.call_args.kwargs["json"] == {
        "name": "store order",
        "actionType": "STATE_UPDATE",
        "definition": definition,
    }


async def test_create_state_update_passes_conditions_when_provided(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.create_state_update("store order", 1, 2, STATE_UPDATE, conditions=CONDITIONS)
    assert mock_req.call_args.kwargs["json"]["conditions"] == CONDITIONS


@pytest.mark.parametrize("definition", [
    {**STATE_UPDATE, "objectAction": "ADD_OBJECT"},
    {key: value for key, value in STATE_UPDATE.items() if key != "objectAction"},
    "not a dict",
])
async def test_create_state_update_rejects_invalid_object_action_without_calling_api(manager, definition):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        result = await manager.create_state_update("store order", 1, 2, definition)
    mock_req.assert_not_called()
    assert result.error
    if isinstance(definition, dict):
        assert "STORE_OBJECT" in result.error and "INCREMENT_VALUE" in result.error


UPDATE_OBJECT = {
    "model": "orders",
    "filters": [
        {"key": "id", "operation": "EQUALS", "values": ["${request.query.id}"]},
        {"key": "status", "operation": "IN_LIST", "values": ["new", "paid"]},
    ],
    "parameters": [{"key": "status", "value": "shipped"}],
    "objectAction": "UPDATE_OBJECT",
}


async def test_create_state_update_accepts_valid_filters(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        result = await manager.create_state_update("ship order", 1, 2, UPDATE_OBJECT)
    assert result.error is None
    assert mock_req.call_args.kwargs["json"]["definition"] == UPDATE_OBJECT


@pytest.mark.parametrize("filters, message", [
    ("id=1", "filters must be a list"),
    ([{"operation": "EQUALS", "values": ["1"]}], "filters[0] must be an object with a string \"key\""),
    ([{"key": "id", "operator": "EQUALS", "values": ["1"]}], "Invalid filters[0].operation None"),
    ([{"key": "id", "operation": "NOT_EQUAL", "values": ["1"]}], "Invalid filters[0].operation 'NOT_EQUAL'"),
    ([{"key": "id", "operation": "EQUALS", "values": "1"}], "filters[0].values must be a non-empty list of strings"),
    ([{"key": "id", "operation": "EQUALS", "values": []}], "filters[0].values must be a non-empty list of strings"),
    ([{"key": "id", "operation": "EQUALS", "values": [1]}], "filters[0].values must be a non-empty list of strings"),
])
async def test_create_state_update_rejects_invalid_filters_without_calling_api(manager, filters, message):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        result = await manager.create_state_update("ship order", 1, 2, {**UPDATE_OBJECT, "filters": filters})
    mock_req.assert_not_called()
    assert message in result.error


async def test_update_rejects_invalid_object_action_without_calling_api(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        result = await manager.update(1, 2, 3, definition={**STATE_UPDATE, "objectAction": "BOGUS"})
    mock_req.assert_not_called()
    assert "Invalid objectAction 'BOGUS'" in result.error


STORED_WEBHOOK = {
    "id": 3,
    "name": "notify team",
    "actionType": "WEBHOOK",
    "definition": {"urlValue": "https://hooks.example.com/old", "urlMethod": "POST"},
    "conditions": [{"matcher": {"key": "${m_team_push}", "matcherName": "equals", "matchingValue": "yes"}}],
}


def _api(stored=None, read_error=None):
    """Fake vs_api_request: GET returns the stored action raw, PATCH echoes success."""
    async def fake(token, method, endpoint, **kwargs):
        if method == "GET":
            return BaseResult(error=read_error) if read_error else BaseResult(result=[stored], total=1)
        return BaseResult(result=[])
    return fake


def _patch_call(mock_req):
    patches = [c for c in mock_req.call_args_list if c.args[1] == "PATCH"]
    assert len(patches) == 1
    return patches[0]


async def test_update_rejects_empty_update_without_calling_api(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        result = await manager.update(workspace_id=1, transaction_id=2, action_id=3)
    mock_req.assert_not_called()
    assert "Nothing to update" in result.error


async def test_update_with_only_definition_keeps_stored_conditions(manager):
    # Issue #10: the PATCH clears a field left out of the body, so the stored conditions must be resent.
    definition = {"urlValue": "https://hooks.example.com/new", "urlMethod": "POST"}
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request", side_effect=_api(STORED_WEBHOOK)) as mock_req:
        await manager.update(1, 2, 3, definition=definition)
    read = mock_req.call_args_list[0]
    assert read.args[1:3] == ("GET", "/workspaces/1/transactions/2/actions/3")
    sent = _patch_call(mock_req)
    assert sent.args[2] == "/workspaces/1/transactions/2/actions/3"
    assert sent.kwargs["result_formatter"] is format_actions
    assert sent.kwargs["json"] == {
        "id": 3,
        "name": "notify team",
        "definition": definition,
        "conditions": STORED_WEBHOOK["conditions"],
    }


async def test_update_with_only_conditions_keeps_stored_name_and_definition(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request", side_effect=_api(STORED_WEBHOOK)) as mock_req:
        await manager.update(1, 2, 3, conditions=CONDITIONS)
    assert _patch_call(mock_req).kwargs["json"] == {
        "id": 3,
        "name": "notify team",
        "definition": STORED_WEBHOOK["definition"],
        "conditions": CONDITIONS,
    }


async def test_update_sends_provided_fields_without_reading(manager):
    definition = {"anyKey": "any value"}
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.update(1, 2, 3, action_name="renamed", definition=definition, conditions=CONDITIONS)
    assert mock_req.call_count == 1
    assert mock_req.call_args.args[1] == "PATCH"
    assert mock_req.call_args.kwargs["json"] == {
        "id": 3,
        "name": "renamed",
        "definition": definition,
        "conditions": CONDITIONS,
    }


async def test_update_sends_empty_conditions_to_clear_them(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request", side_effect=_api(STORED_WEBHOOK)) as mock_req:
        await manager.update(1, 2, 3, conditions=[])
    assert _patch_call(mock_req).kwargs["json"]["conditions"] == []


async def test_update_does_not_patch_when_read_fails(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request",
               side_effect=_api(read_error="Action not found")) as mock_req:
        result = await manager.update(1, 2, 3, action_name="renamed")
    assert [c.args[1] for c in mock_req.call_args_list] == ["GET"]
    assert "was not changed" in result.error
    assert "Action not found" in result.error


async def test_update_dumps_web_action_definition(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request", side_effect=_api(STORED_WEBHOOK)) as mock_req:
        await manager.update(1, 2, 3, definition=WebAction(**WEB_ACTION))
    sent = _patch_call(mock_req).kwargs["json"]["definition"]
    assert isinstance(sent, dict)
    assert sent["urlValue"] == "https://hooks.example.com/notify"
    assert sent["urlMethod"] == "POST"


async def test_delete_returns_info_on_success(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=["Action deleted"], total=1)
        result = await manager.delete(workspace_id=1, transaction_id=2, action_id=3)
    assert mock_req.call_args.args[1] == "DELETE"
    assert mock_req.call_args.args[2] == "/workspaces/1/transactions/2/actions/3"
    assert "result_formatter" not in mock_req.call_args.kwargs
    assert result.error is None
    assert result.info == ["Action 3 deleted"]


async def test_delete_passes_error_through(manager):
    error = BaseResult(error="Not found")
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = error
        result = await manager.delete(workspace_id=1, transaction_id=2, action_id=3)
    assert result is error


async def test_reorder_assigns_priorities_in_order(manager):
    with patch("sv_mcp.tools.vs.action_manager.vs_api_request") as mock_req:
        mock_req.return_value = BaseResult(result=[])
        await manager.reorder(workspace_id=1, transaction_id=2, action_ids=[30, 10, 20])
    assert mock_req.call_args.args[1] == "POST"
    assert mock_req.call_args.args[2] == "/workspaces/1/transactions/2/actions/sort"
    assert mock_req.call_args.kwargs["result_formatter"] is format_actions
    assert mock_req.call_args.kwargs["json"] == [
        {"id": 30, "priority": 1},
        {"id": 10, "priority": 2},
        {"id": 20, "priority": 3},
    ]
