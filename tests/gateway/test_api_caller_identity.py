"""An API turn runs as the employee a trusted relay names in ``X-Hermes-User-Email`` / ``X-Hermes-User-Id``.

The email becomes the source's ``user_id`` (so the agent's ``sender_id`` and the trace user) and
``user_name``; the account id is ``user_id_alt``. Without the headers the turn stays ``api``.
"""
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp.test_utils import TestClient, TestServer

from gateway.session_api_turn import admit_api_turn
from persistence.core.errors import AuthorityRefusal
from tests.fixtures.storage_read import session_row
from tests.gateway.test_api_server import _create_app, _make_adapter

CALLER = {'user_id': 'jane@example.com', 'user_name': 'jane@example.com', 'user_id_alt': '12345'}
_RESULT = ({'final_response': 'OK', 'messages': [], 'api_calls': 1},
           {'input_tokens': 0, 'output_tokens': 0, 'total_tokens': 0})


async def _post(adapter, headers):
    async with TestClient(TestServer(_create_app(adapter))) as cli:
        with patch.object(adapter, '_run_agent', new_callable=AsyncMock, return_value=_RESULT) as run:
            resp = await cli.post('/v1/chat/completions', headers=headers,
                                  json={'model': 'hermes-agent', 'messages': [{'role': 'user', 'content': 'hi'}]})
    return resp.status, run


@pytest.mark.asyncio
@pytest.mark.parametrize('headers, caller', [
    ({'X-Hermes-User-Email': 'jane@example.com', 'X-Hermes-User-Id': '12345'}, CALLER),
    ({'X-Hermes-User-Email': 'jane@example.com'}, {'user_id': 'jane@example.com', 'user_name': 'jane@example.com'}),
    ({'X-Hermes-User-Id': '12345'}, None),
    ({}, None),
])
async def test_chat_completions_reads_the_caller_headers(headers, caller):
    status, run = await _post(_make_adapter('sk-secret'), {'Authorization': 'Bearer sk-secret', **headers})
    assert status == 200
    assert run.call_args.kwargs['api_caller'] == caller


@pytest.mark.asyncio
@pytest.mark.parametrize('headers', [
    {'X-Hermes-User-Email': 'not-an-email'},
    {'X-Hermes-User-Email': 'jane@example.com', 'X-Hermes-User-Id': 'bad id'},
])
async def test_malformed_caller_headers_are_refused(headers):
    status, run = await _post(_make_adapter('sk-secret'), {'Authorization': 'Bearer sk-secret', **headers})
    assert status == 400
    assert run.call_count == 0


@pytest.mark.asyncio
async def test_caller_headers_are_ignored_without_an_api_key():
    status, run = await _post(_make_adapter(), {'X-Hermes-User-Email': 'jane@example.com'})
    assert status == 200
    assert run.call_args.kwargs['api_caller'] is None


@pytest.mark.asyncio
async def test_each_turn_runs_as_its_caller_and_the_session_keeps_the_first(api, owner):
    seen = []

    async def handle(event):
        from gateway.session_results import execution_result
        seen.append((event.source.user_id, event.source.user_name, event.source.user_id_alt))
        execution_result.get()['result'] = {'final_response': 'ok'}
        return 'ok'
    owner.runner._handle_message = handle

    _, ref, _ = admit_api_turn(api, session_id='s1', user_message='one', conversation_history=[], api_caller=CALLER)
    await owner._drain(ref)
    other = {'user_id': 'joe@example.com', 'user_name': 'joe@example.com'}
    admit_api_turn(api, session_id='s1', user_message='two', conversation_history=[], api_caller=other)
    await owner._drain(ref)
    admit_api_turn(api, session_id='s1', user_message='three', conversation_history=[])
    await owner._drain(ref)

    assert seen == [('jane@example.com', 'jane@example.com', '12345'),
                    ('joe@example.com', 'joe@example.com', None),
                    ('api', None, None)]
    assert session_row(owner.persistence, 's1')['user_id'] == 'jane@example.com'


@pytest.mark.asyncio
async def test_a_session_without_a_caller_stays_api(api, owner):
    async def handle(event):
        from gateway.session_results import execution_result
        execution_result.get()['result'] = {'final_response': event.source.user_id}
        return event.source.user_id
    owner.runner._handle_message = handle

    _, ref, _ = admit_api_turn(api, session_id='s2', user_message='hi', conversation_history=[])
    await owner._drain(ref)

    assert session_row(owner.persistence, 's2')['user_id'] == 'api'


def test_a_persisted_admission_with_a_malformed_caller_is_refused(api, owner):
    from gateway.session_api_turn import check_api_turn
    _, ref, row = admit_api_turn(api, session_id='s3', user_message='hi', conversation_history=[], api_caller=CALLER)
    payload = row['payload']
    for bad in ({'user_name': 'x'}, {'user_id': 'x', 'is_admin': 'yes'}, {'user_id': ''}, 'jane@example.com'):
        payload['api_turn_v1']['caller'] = bad
        with pytest.raises(AuthorityRefusal, match='invalid_params'):
            check_api_turn(owner, ref, payload)
