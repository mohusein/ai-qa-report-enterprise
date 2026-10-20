import json
import sqlite3
from unittest.mock import patch

import pytest
from api.transfer_workspace import search_transfer_calls


@pytest.fixture
def connection():
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.executescript('''
        CREATE TABLE CallEvaluations(evaluation_id INTEGER,call_uuid TEXT,call_group_id TEXT,
            agent_name TEXT,call_date TEXT,call_timestamp TEXT,overall_status TEXT,final_result TEXT,
            qa_score REAL,review_status TEXT,source_dialer TEXT,campaign_id TEXT);
        CREATE TABLE IngestedRecordings(ingestion_id INTEGER,call_group_id TEXT,raw_disposition TEXT,
            metadata_json TEXT,lead_id TEXT,agent_username TEXT,source_call_id TEXT,record_id TEXT);
    ''')
    for number, name, campaign, disposition in [(1,'Brewer, Kelly','debt','XFER'), (2,'Alex Smith','va_test','XFER'), (3,'Brewer, Kelly','vaXtest','XFER'), (4,'Brewer, Kelly','debt','NOANSWER')]:
        conn.execute('INSERT INTO CallEvaluations VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                     (number,f'call-{number}',f'group-{number}',name,'2026-10-20',f'2026-10-20T12:00:0{number}','PASS','PASS',90,'complete','blue',campaign))
        conn.execute('INSERT INTO IngestedRecordings VALUES(?,?,?,?,?,?,?,?)',
                     (number,f'group-{number}',disposition,json.dumps({'lead_id':str(100+number),'campaign_id':campaign,'notes':'101 Brewer debt unrelated text'}),None,'kebrewer' if number==1 else 'asmith',f'source-{number}',f'record-{number}'))
    # Extra recording must not duplicate a grouped call in the result/count.
    conn.execute("INSERT INTO IngestedRecordings SELECT 99,call_group_id,raw_disposition,metadata_json,lead_id,agent_username,source_call_id,record_id FROM IngestedRecordings WHERE ingestion_id=1")
    class ReadConnection:
        backend = 'sqlite'
        def execute(self,*args): return conn.execute(*args)
        def close(self): pass
    with patch('db.get_connection',return_value=ReadConnection()):
        yield conn
    conn.close()


def ids(**kwargs):
    return [item['evaluation_id'] for item in search_transfer_calls(**kwargs)['items']]


def test_lead_id_searches_only_lead_identity(connection):
    assert ids(lead_id='101') == [1]
    assert ids(lead_id='10') == []


def test_agent_accepts_name_or_username_case_insensitively(connection):
    assert set(ids(agent='brewer')) == {1,3}
    assert ids(agent='KEBREWER') == [1]


def test_campaign_search_is_field_specific_and_underscores_are_literal(connection):
    assert ids(campaign='DEBT') == [1]
    assert ids(campaign='va_test') == [2]
    assert ids(campaign='%') == []


@pytest.mark.parametrize('value',['call-1','group-1','1','source-1','record-1'])
def test_call_id_accepts_call_group_evaluation_source_and_recording_ids(connection,value):
    assert ids(call_id=value) == [1]


def test_combined_fields_intersect_and_exclude_non_transfers(connection):
    assert ids(agent='Brewer',campaign='debt') == [1]
    assert ids(lead_id='101',agent='Alex') == []
    assert ids(lead_id='104') == []


def test_clear_query_returns_all_unique_transfers_and_paginates(connection):
    result = search_transfer_calls(limit=1,offset=1)
    assert result['total'] == 3
    assert len(result['items']) == 1
    assert ids() == [3,2,1]


def test_sql_input_is_literal_and_cannot_expand_scope(connection):
    assert ids(agent="' OR 1=1 --") == []


def test_cards_use_transfer_report_membership_and_support_search(connection):
    with patch('api.transfer_workspace.load_transfer_summary',return_value={'pass_count':1,'fail_count':1,'confirmed_xfer':2}), patch('api.transfer_workspace._summary_groups',{'pass':{1},'fail':{2},'call_bound':{1,2}}):
        assert ids(view='pass') == [1]
        assert ids(view='fail') == [2]
        assert set(ids(view='call_bound')) == {1,2}
        assert ids(view='pass',agent='Alex') == []
        assert search_transfer_calls(view='fail')['items'][0]['transfer_final_decision']=='FAIL'


def test_cards_reject_membership_that_disagrees_with_counter(connection):
    from fastapi import HTTPException
    with patch('api.transfer_workspace.load_transfer_summary',return_value={'pass_count':2}), patch('api.transfer_workspace._summary_groups',{'pass':{1}}):
        with pytest.raises(HTTPException) as error:search_transfer_calls(view='pass')
        assert error.value.status_code == 502
