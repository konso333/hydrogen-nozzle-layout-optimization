"""Local engineering configurations keep original geometry and never start a solver."""
import copy
import json
from pathlib import Path
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from nozzle_platform.geometry_library import GeometryLibrary
from nozzle_platform.projects import ProjectStore
import nozzle_platform.projects as project_module
from nozzle_platform.presets import PresetStore
from nozzle_platform.design import DesignStore
from tests.test_presets import apply_fixture, models as new_models
from tests.test_platform import server, call


@pytest.fixture
def setup(tmp_path):
    presets,designs,models,profile,scheme,_=apply_fixture(tmp_path,origin=[0.,0.,0.],basis='same-area')
    library=GeometryLibrary(tmp_path/'geometry',designs)
    projects=ProjectStore(tmp_path/'projects',library)
    request=copy.deepcopy(presets.read(profile['preset_id'])['request'])
    request['design']=copy.deepcopy(scheme['request'])
    request['selected_scheme_id']=scheme['scheme_id']
    request['domain']['template_confirmed']=True
    return projects,designs,models,scheme,dict(name='完整工程',scheme_id=scheme['scheme_id'],request=request)


@pytest.mark.parametrize('confirmed',[True,False])
def test_save_load_restart_preserves_geometry_and_full_settings(setup,confirmed):
    store,designs,models,scheme,payload=setup
    payload['request']['domain']['template_confirmed']=confirmed
    original=copy.deepcopy(payload);calls=len(models.calls)
    saved=store.save(payload);key=saved['project']['project_id']
    assert payload==original and len(models.calls)==calls
    assert store.save(payload)['already_saved']
    before=store.read(key)
    fresh_models=new_models(models.root)
    fresh_designs=DesignStore(designs.root,fresh_models)
    fresh=ProjectStore(store.root,GeometryLibrary(store.geometry.root,fresh_designs))
    restored=fresh.load(key)
    assert restored['scheme']==scheme and restored['request']['design']==scheme['request']
    assert restored['request']['selected_scheme_id']==scheme['scheme_id']
    assert restored['request']['domain']['template_confirmed'] is False
    expected=copy.deepcopy(payload['request']);expected['domain']['template_confirmed']=False
    assert restored['request']==expected
    assert fresh.read(key)==before and len(models.calls)==calls and len(fresh_models.calls)==1
    assert restored['solver_started'] is False and not restored['project']['scientific_eligible']
    assert fresh_designs.get(scheme['scheme_id'])==scheme
    assert 'selected_scheme_id' not in before[1]['request']


@pytest.mark.parametrize('basis',['single','same-area','same-heat'])
def test_comparison_rules_retained_and_invalid_domain_can_be_saved_for_correction(setup,basis):
    store,_,_,scheme,payload=setup
    payload['request']['comparison']=dict(basis=basis,cases=[] if basis=='single' else [dict(N=2,family='honeycomb')],fuel_lhv_MJ_kg=120.)
    if basis=='same-heat':payload['request']['comparison']['fuel_heat_input_kW']=.2
    payload['request']['domain']['chamber_radius_mm']=1
    key=store.save(payload)['project']['project_id']
    data=store.load(key)
    assert data['request']['comparison']==payload['request']['comparison']
    assert data['request']['domain']['chamber_radius_mm']==1
    assert data['scheme']==scheme and data['request']['domain']['template_confirmed'] is False


@pytest.mark.parametrize('fault',['unknown','name','stale_design','stale_selector','too_many'])
def test_bad_save_rejected_without_partial_project(setup,fault):
    store,designs,models,scheme,payload=setup
    if fault=='unknown':payload['run_now']=True
    elif fault=='name':payload['name']=''
    elif fault=='stale_design':payload['request']['design']['N']=10
    elif fault=='stale_selector':payload['request']['selected_scheme_id']='0'*64
    else:
        other=designs.create(dict(scheme['request'],N=26,radius_mm=120));assert other['feasible']
        payload['scheme_id']=other['scheme_id'];payload['request']['design']=other['request'];payload['request']['selected_scheme_id']=other['scheme_id']
    calls=len(models.calls)
    with pytest.raises(ValueError):store.save(payload)
    assert not store.catalog()['projects'] and len(models.calls)==calls


@pytest.mark.parametrize('where',['project.json','record.json','publish'])
def test_interruption_does_not_publish_partial_project_and_retry_reuses_geometry(setup,monkeypatch,where):
    store,_,_,_,payload=setup
    original_bytes=Path.write_bytes;original_text=Path.write_text
    def write_bytes(path,raw):
        if path.name==where:raise OSError('simulated project write failure')
        return original_bytes(path,raw)
    def write_text(path,content,**kwargs):
        if path.name==where:raise OSError('simulated project write failure')
        return original_text(path,content,**kwargs)
    # Geometry is a separate valid record and may remain after a project write fails.
    geometry=store.geometry.save(dict(scheme_id=payload['scheme_id'],name=payload['name']))
    with monkeypatch.context() as patch:
        patch.setattr(Path,'write_bytes',write_bytes);patch.setattr(Path,'write_text',write_text)
        if where=='publish':patch.setattr(project_module.os,'rename',lambda *args: (_ for _ in ()).throw(OSError('simulated publish failure')))
        with pytest.raises(OSError,match='simulated'):store.save(payload)
    assert store.catalog()['total_records']==0 and not list(store.root.glob('.saving_*'))
    result=store.save(payload)
    assert result['project']['geometry_entry_id']==geometry['entry']['entry_id']
    assert store.save(payload)['already_saved']


def test_two_instances_publish_one_complete_project(setup,monkeypatch):
    store,_,_,_,payload=setup
    store.geometry.save(dict(scheme_id=payload['scheme_id'],name=payload['name']))
    other=ProjectStore(store.root,store.geometry)
    barrier=threading.Barrier(2);rename=project_module.os.rename
    def together(source,destination):
        barrier.wait(timeout=10)
        return rename(source,destination)
    monkeypatch.setattr(project_module.os,'rename',together)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results=list(executor.map(lambda target:target.save(payload),[store,other]))
    assert len(store.catalog()['projects'])==1
    assert sorted(row['already_saved'] for row in results)==[False,True]


@pytest.mark.parametrize('target',['project.json','record.json','geometry','source'])
def test_corrupt_project_or_dependency_is_unavailable_and_never_loads(setup,target):
    store,_,models,scheme,payload=setup
    saved=store.save(payload);key=saved['project']['project_id']
    if target in ('project.json','record.json'):(store.folder(key)/target).write_text('{}',encoding='utf-8')
    elif target=='geometry':(store.geometry.folder(saved['project']['geometry_entry_id'])/'coordinates.csv').write_bytes(b'broken')
    else:(models.root/(scheme['model']['source_id']+'.step')).write_bytes(b'broken')
    calls=len(models.calls)
    assert not store.catalog()['projects'][0]['available']
    with pytest.raises(ValueError):store.load(key)
    assert len(models.calls)==calls


def test_modified_settings_create_new_project_and_keep_original(setup):
    store,_,_,_,payload=setup
    first=store.save(payload);before=store.read(first['project']['project_id'])
    payload['request']['flow']['iterations']=20
    second=store.save(payload)
    assert first['project']['project_id']!=second['project']['project_id']
    assert store.read(first['project']['project_id'])==before and store.catalog()['total_records']==2


@pytest.mark.parametrize('key',[None,'../models','x'*64,'0'*64])
def test_missing_or_invalid_project_id_rejected(setup,key):
    store,*_=setup
    with pytest.raises(ValueError):store.load(key)


def test_http_local_origin_idle_state_and_no_simulation(server,setup):
    store,_,models,_,payload=setup
    server.projects=store
    headers={'Content-Type':'application/json','Origin':f'http://127.0.0.1:{server.server_port}'}
    def post(path,data,header=headers):
        status,raw,_=call(server,'POST',path,json.dumps(data).encode(),header)
        return status,json.loads(raw)
    calls=len(models.calls)
    assert post('/api/project-save',payload,{})[0]==403
    code,data=post('/api/project-save',payload);assert code==200
    key=data['project']['project_id']
    assert call(server,'GET','/api/projects')[0]==200 and call(server,'GET','/projects.js')[0]==200
    assert post('/api/project-load',dict(project_id=key))[0]==200
    assert len(models.calls)==calls and not server.pipelines.folders
    for field in ['active','reservation']:
        setattr(server.workflows,field,'synthetic-task')
        assert post('/api/project-save',payload)[0]==400
        assert post('/api/project-load',dict(project_id=key))[0]==400
        setattr(server.workflows,field,None)
