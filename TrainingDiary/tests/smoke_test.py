"""Run after docker compose up. Creates and removes its own temporary records."""
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode
from uuid import uuid4

BACKEND = 'http://localhost:18080'
REPORTS = 'http://localhost:18081'
DAY = '2099-12-08'


def call(method, path, data=None, status=200, base=BACKEND):
    body = None if data is None else json.dumps(data).encode('utf-8')
    req = Request(base + path, data=body, method=method,
                  headers={'Content-Type': 'application/json'})
    try:
        response = urlopen(req, timeout=15)
    except HTTPError as exc:
        response = exc
    with response:
        actual = response.getcode()
        raw = response.read()
        assert actual == status, (method, path, actual, status, raw)
        return json.loads(raw) if raw else None


def main():
    ids = []
    key = 'Тест-' + uuid4().hex
    query = '?' + urlencode({'start_date': DAY, 'end_date': DAY})
    report = lambda: call('GET', '/reports' + query, base=REPORTS)
    before = report()
    try:
        assert call('GET', '/health')['status'] == 'ok'
        w = {'date': DAY, 'name': key, 'duration': 90,
             'exercises': [{'name': key+' Жим', 'sets': 5, 'reps': 6}]}
        a = call('POST', '/workouts', w, 201)
        ids.append(a['id']); path = '/workouts/' + a['id']
        assert call('GET', path)['duration'] == 90
        b = call('POST', '/workouts', {**w,'name':key+' 2','duration':30,'exercises':[]}, 201)
        ids.append(b['id'])
        assert report()['count'] == before['count']+2
        assert report()['total_duration'] == before['total_duration']+120
        search_query = query + '&' + urlencode({'exercise': key.upper()})
        filtered_report = lambda: call('GET', '/reports' + search_query, base=REPORTS)
        results = call('GET', '/workouts' + search_query)
        assert [x['id'] for x in results] == [a['id']]
        assert filtered_report()['count'] == 1
        assert filtered_report()['total_duration'] == 90
        empty = call('GET', '/reports' + query + '&' + urlencode({'exercise': key+' absent'}), base=REPORTS)
        assert empty['count'] == 0 and empty['total_duration'] == 0
        w['duration'] = 100
        assert call('PUT', path, w)['duration'] == 100
        assert filtered_report()['total_duration'] == 100
        ex = {'name':'Приседания','sets':3,'reps':10}
        assert len(call('POST', path+'/exercises', ex, 201)['exercises']) == 2
        assert call('PUT', path+'/exercises/1', {**ex,'reps':12})['exercises'][1]['reps'] == 12
        assert len(call('DELETE', path+'/exercises/1')['exercises']) == 1
        call('DELETE', path+'/exercises/10', status=404)
        call('PUT', path+'/exercises/-1', ex, status=422)
        call('POST', '/workouts', {**w,'duration':0}, 422)
        call('POST', '/workouts', {**w,'date':'2099-02-31'}, 422)
        call('POST', path+'/exercises', {**ex,'sets':0}, 422)
        call('GET','/workouts/not-an-id',status=400)
        call('GET','/workouts?start_date=2099-12-09&end_date=2099-12-08',status=400)
        call('GET','/reports?start_date=2099-12-09&end_date=2099-12-08',status=400,base=REPORTS)
        call('GET','/reports?' + urlencode({'exercise':'x'*121}),status=422,base=REPORTS)
        assert report()['total_duration'] == before['total_duration']+130
        call('DELETE', path,status=204); ids.remove(a['id'])
        call('GET', path,status=404)
        assert report()['count'] == before['count']+1
        assert filtered_report()['count'] == 0
        assert filtered_report()['total_duration'] == 0
    finally:
        for id_ in ids:
            call('DELETE', '/workouts/'+id_,status=204)
    assert report() == before
    print('OK: CRUD, exercises, search, date filter, validation and reports.')


if __name__ == '__main__':
    main()
